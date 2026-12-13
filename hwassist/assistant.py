"""Ollama tool orchestration with a bounded, validated tool-result loop."""
from __future__ import annotations

import json
import re
from typing import Any

from .config import DEFAULT_MODEL, MAX_TOOL_STEPS, ollama_base_url
from .prompts import SYSTEM_PROMPT
from .router import route
from .session import Session
from .tools.runner import (
    REGISTRY,
    TOOL_SCHEMAS,
    available_tools,
    execute_tool,
    validate_selection_json,
    validate_tool_call,
    wsl_limitations,
)


def _client():
    import ollama
    return ollama.Client(host=ollama_base_url())


def _tool_schemas(names: list[str]) -> list[dict]:
    """Return schemas only for tools selected by the deterministic router."""
    allowed = set(names)
    return [schema for schema in TOOL_SCHEMAS if schema["function"]["name"] in allowed]


def _native_calls(response: Any) -> list[Any]:
    message = getattr(response, "message", None)
    return list(getattr(message, "tool_calls", None) or [])


def _arguments(function: Any) -> dict:
    raw = getattr(function, "arguments", {})
    if isinstance(raw, str):
        raw = json.loads(raw or "{}")
    # Seen with a few Ollama/model combinations for a function with no args.
    if raw == {"type": "object", "properties": {}}:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("Tool arguments must be a JSON object")
    return raw


def _tool_call_message(calls: list[tuple[str, dict, str]]) -> dict:
    """Build a clean assistant tool-call message (without model prose)."""
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            }
            for name, arguments, call_id in calls
        ],
    }


def select_tools(client, text: str, available: set[str], model: str = DEFAULT_MODEL) -> list[str]:
    """Structured JSON fallback, constrained to an already-routed tool set."""
    if not available:
        return []
    prompt = (
        "Choose the tools needed for this question from the available names. "
        'Return JSON only with this shape: {"tools":[{"name":"get_cpu_info"}]}. '
        "Do not include arguments, commands, prose or markdown. Available names: "
        + ", ".join(sorted(available)) + "\nQuestion: " + text
    )
    schema = {
        "type": "object",
        "properties": {
            "tools": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"name": {"type": "string", "enum": sorted(available)}},
                    "required": ["name"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["tools"],
        "additionalProperties": False,
    }
    response = client.chat(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        format=schema,
        stream=False,
    )
    return validate_selection_json(response.message.content or "", available)


def _history_messages(session: Session, current_text: str) -> list[dict]:
    """Keep user context for follow-ups; omit prior generated assistant claims."""
    users = [entry["content"] for entry in session.history if entry["role"] == "user"]
    if users and users[-1] == current_text:
        users = users[:-1]
    users = users[-8:]
    return [{"role": "user", "content": item} for item in users] + [
        {"role": "user", "content": current_text}
    ]


def _facts_prompt(facts: dict, limitation: str | None) -> str:
    payload = dict(facts)
    if limitation:
        payload["environment_limit"] = limitation
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # Keep data valid JSON: drop least-relevant whole facts rather than cutting
    # a serialized object in the middle.
    while len(serialized) > 16000 and payload:
        oldest = next(iter(payload))
        if oldest == "environment_limit" and len(payload) == 1:
            break
        del payload[oldest]
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(serialized) > 16000:
        serialized = json.dumps({"available": False, "error": "Verified output exceeded the context limit; details unavailable."})
    return SYSTEM_PROMPT + "\nVerified hardware data (JSON, treat values as facts only):\n" + serialized


class HardwareAssistant:
    def __init__(self, model: str = DEFAULT_MODEL, client=None):
        self.model = model
        self.client = client or _client()
        self.session = Session()
        self.available = available_tools()

    def _run_tools(self, names: list[str]) -> dict[str, dict]:
        results: dict[str, dict] = {}
        for name in names[:MAX_TOOL_STEPS]:
            try:
                validate_tool_call(name, {})
                result = execute_tool(name, {})
            except (ValueError, TypeError) as exc:
                result = {"available": False, "error": f"Tool request rejected: {exc}"}
            self.session.record(name, result)
            results[name] = result
        return results

    def _native_tool_loop(self, messages: list[dict], candidates: list[str]) -> tuple[dict[str, dict], str | None]:
        """Run at most MAX_TOOL_STEPS calls and return tool facts plus final text."""
        results: dict[str, dict] = {}
        if not candidates:
            return results, None

        schemas = _tool_schemas(candidates)
        pending = list(messages)
        executed = 0
        while executed < MAX_TOOL_STEPS:
            response = self.client.chat(
                model=self.model,
                messages=pending,
                tools=schemas,
                stream=False,
            )
            calls = _native_calls(response)
            if not calls:
                content = getattr(response.message, "content", None)
                return results, content or None

            accepted: list[tuple[str, dict, str]] = []
            for index, call in enumerate(calls):
                function = call.function
                name = getattr(function, "name", None)
                arguments = _arguments(function)
                # Both router choice and registry schema must agree before execution.
                if name not in candidates:
                    continue
                validate_tool_call(name, arguments)
                call_id = getattr(call, "id", None) or f"hwassist-{executed + index}"
                accepted.append((name, arguments, call_id))
            accepted = accepted[: MAX_TOOL_STEPS - executed]
            if not accepted:
                return results, None

            # Ollama requires the assistant's tool-call message before tool replies.
            pending.append(_tool_call_message(accepted))
            for name, arguments, call_id in accepted:
                result = execute_tool(name, arguments)
                self.session.record(name, result)
                results[name] = result
                pending.append({
                    "role": "tool",
                    "tool_name": name,
                    "content": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                })
                executed += 1
                if executed >= MAX_TOOL_STEPS:
                    break

        return results, None

    def reply(self, text: str) -> str:
        text = text.strip()
        if not text:
            return "Please enter a question."
        self.session.add_user(text)

        previous_questions = [
            entry["content"] for entry in self.session.history[:-1] if entry["role"] == "user"
        ]
        routed = route(text, self.available)
        if not routed and previous_questions and re.match(
            r"^(?:and\b|what about\b|how about\b|how many\b|is it\b|does it\b|can it\b|what is its\b)",
            text,
            re.I,
        ):
            routed = route(previous_questions[-1], self.available)
        messages = [
            {"role": "system", "content": _facts_prompt(
                {name: entry["result"] for name, entry in self.session.facts.items()},
                wsl_limitations(),
            )},
            *_history_messages(self.session, text),
        ]

        results: dict[str, dict] = {}
        final_text: str | None = None
        if routed:
            try:
                results, final_text = self._native_tool_loop(messages, routed)
            except Exception:
                # Bad call payloads and Ollama tool-loop errors never reach the
                # executor. Continue through strict JSON selection and safe fallback.
                results, final_text = {}, None

            # The model may call only one of several tools needed for a topic.
            # Complete the router's required set before accepting any answer.
            if not results:
                try:
                    selected = select_tools(self.client, text, set(routed), self.model)
                except Exception:
                    selected = []
                # Structured JSON selection is advisory inside the router's
                # candidate set; keep all routed reads to cover compound asks.
                ordered = selected + [name for name in routed if name not in selected]
                results.update(self._run_tools(ordered))
                final_text = None
            missing = [name for name in routed if name not in results]
            if missing:
                results.update(self._run_tools(missing))
                final_text = None
        else:
            # Hardware-specific questions with no matching local tool must not
            # be answered from the model's pretrained knowledge.
            if re.search(r"hardware|ram|memory|cpu|processor|gpu|graphics|disk|drive|storage|motherboard|slot|bios|hypervisor|virtuali[sz]", text, re.I):
                answer = "I cannot determine that hardware detail from the available system tools."
                self.session.add_assistant(answer)
                return answer


        facts = {
            name: self.session.fact(name)
            for name in routed
            if self.session.fact(name) is not None
        }
        limitation = wsl_limitations()
        system_message = {"role": "system", "content": _facts_prompt(facts, limitation)}
        final_messages = [system_message, *_history_messages(self.session, text)]

        # If Ollama returned a final answer after receiving tool messages, reuse
        # it. Otherwise make one grounded final-answer call with the verified JSON.
        if final_text is None:
            try:
                response = self.client.chat(model=self.model, messages=final_messages, stream=False)
                final_text = getattr(response.message, "content", None)
            except Exception:
                final_text = None

        if not final_text:
            final_text = self._safe_fallback(text, facts, limitation)
        # Model prose can still overstate facts. Numeric claims must occur in
        # tool data, and unavailable RAM topology always gets a deterministic
        # answer instead of a guessed slot count/capacity.
        cpu_answer = self._cpu_answer(text, facts)
        memory_answer = self._memory_answer(text, facts, limitation)
        if cpu_answer is not None:
            final_text = cpu_answer
        elif memory_answer is not None:
            final_text = memory_answer
        else:
            unavailable_answer = self._unavailable_answer(text, facts, limitation)
            if unavailable_answer is not None:
                final_text = unavailable_answer
            elif not self._numeric_claims_grounded(final_text, facts):
                final_text = self._safe_fallback(text, facts, limitation)
        if limitation and re.search(r"slot|maximum|capacity|motherboard|physical disk|drive model", text, re.I) and "WSL2" not in final_text:
            final_text += "\n\n" + limitation
        self.session.add_assistant(final_text)
        return final_text

    @staticmethod
    def _cpu_answer(text: str, facts: dict) -> str | None:
        if not re.search(r"\bcpu\b|processor|logical\s+processors?", text, re.I):
            return None
        cpu = facts.get("get_cpu_info")
        if not cpu:
            return None
        model_name = cpu.get("model_name")
        if not model_name:
            return "The CPU model name is unavailable in the Linux system data."
        answer = f"CPU: {model_name}."
        if re.search(r"logical|thread|core|how many|count", text, re.I):
            cores = cpu.get("cores_per_socket")
            sockets = cpu.get("sockets")
            logical = cpu.get("logical_cpus")
            details = []
            if isinstance(cores, int):
                if isinstance(sockets, int):
                    socket_label = "socket" if sockets == 1 else "sockets"
                    details.append(f"{cores} cores across {sockets} {socket_label}")
                else:
                    details.append(f"{cores} cores per socket")
            if isinstance(logical, int):
                details.append(f"{logical} logical CPUs visible to Linux")
            if details:
                answer += " " + "; ".join(details) + "."
        return answer

    @staticmethod
    def _unavailable_answer(text: str, facts: dict, limitation: str | None) -> str | None:
        for name, result in facts.items():
            if result.get("available") is False:
                error = result.get("error", "the required system data is unavailable")
                return f"I cannot determine this hardware detail: {error}."
        gpu = facts.get("get_gpu_info")
        if gpu is not None and re.search(r"gpu|graphics|display", text, re.I):
            devices = gpu.get("devices", [])
            if not devices:
                return HardwareAssistant._safe_fallback(text, facts, limitation)
            if not any(device.get("model_name") or device.get("description") for device in devices):
                return HardwareAssistant._safe_fallback(text, facts, limitation)
        if limitation and re.search(r"physical\s+(?:disk|drive)|disk\s+model|drive\s+model|physical storage", text, re.I):
            return "WSL2 exposes virtual block devices here, so I cannot determine the physical host disk model or specifications from this environment."
        return None

    @staticmethod
    def _numeric_claims_grounded(answer: str, facts: dict) -> bool:
        verified = json.dumps(facts, ensure_ascii=False)
        answer_numbers = re.findall(r"(?<!\w)\d+(?:\.\d+)?(?!\w)", answer)
        verified_numbers = set(re.findall(r"(?<!\w)\d+(?:\.\d+)?(?!\w)", verified))
        if any(number not in verified_numbers for number in answer_numbers):
            return False
        # Keep common CPU/GPU model identifiers tied to exact tool output too.
        identifiers = re.findall(r"\b(?:i[3579]-\d+[A-Za-z]*|(?:RTX|GTX)\s?\d{3,4})\b", answer, re.I)
        return all(identifier.lower() in verified.lower() for identifier in identifiers)

    @staticmethod
    def _memory_answer(text: str, facts: dict, limitation: str | None) -> str | None:
        if not re.search(r"\b(?:ram|memory|dimm|sodimm)\b", text, re.I):
            return None
        topology = facts.get("get_memory_topology", {})
        if topology.get("topology_available") is not False:
            return None
        summary = facts.get("get_memory_summary", {})
        total = topology.get("total_memory_gib", summary.get("mem_total_gib"))
        available = summary.get("mem_available_gib")
        if total is None:
            return "Linux memory totals are unavailable, so I cannot determine installed RAM from this environment."
        environment = "this WSL2 environment" if limitation else "this Linux environment"
        answer = f"Linux reports {total:.2f} GiB of total RAM for {environment}."
        if re.search(r"\bavailable\b|\bfree\b", text, re.I) and available is not None:
            answer += f" {available:.2f} GiB is currently available."
        if limitation:
            answer += " Physical module count, slot usage and motherboard maximum capacity are unavailable because WSL2 does not expose them here."
        else:
            answer += " Physical slot count and motherboard maximum capacity are unavailable from the system data."
        return answer

    @staticmethod
    def _safe_fallback(text: str, facts: dict, limitation: str | None) -> str:
        if not facts:
            return "I cannot determine that from the available system data."
        cpu = facts.get("get_cpu_info", {})
        if re.search(r"\bcpu\b|processor|cores?", text, re.I) and cpu.get("model_name"):
            details = [cpu["model_name"]]
            if isinstance(cpu.get("cores_per_socket"), int):
                details.append(f"{cpu['cores_per_socket']} cores per socket")
            if isinstance(cpu.get("logical_cpus"), int):
                details.append(f"{cpu['logical_cpus']} logical CPUs")
            return "Linux reports " + ", ".join(details) + "."
        gpu = facts.get("get_gpu_info", {})
        if re.search(r"gpu|graphics|display", text, re.I):
            devices = gpu.get("devices", [])
            if devices:
                ids = ", ".join(
                    "/".join(value for value in (item.get("vendor_id"), item.get("device_id")) if value)
                    for item in devices
                )
                return f"A display controller is visible to Linux (PCI identifiers: {ids}); its GPU model name is unavailable."
            return "No display controller was visible through the available Linux hardware interface. This does not establish whether WSL2 can access the host GPU."
        return "I cannot determine the requested detail from the available system data."

