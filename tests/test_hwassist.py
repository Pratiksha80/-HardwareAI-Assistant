import json
import subprocess
from types import SimpleNamespace

import pytest

from hwassist.router import route
from hwassist.session import Session
from hwassist.tools.parsers.block import parse_lsblk_json
from hwassist.tools.parsers.cpu import parse_lscpu
from hwassist.tools.parsers.dmi import parse_dmidecode_memory
from hwassist.tools.parsers.gpu import parse_lspci
from hwassist.tools.parsers.mem import parse_meminfo, topology_fallback
from hwassist.tools import runner


def test_cpu_parser():
    out = parse_lscpu("Architecture: x86_64\nCPU(s): 8\nCore(s) per socket: 4\nFlags: noisy flags\n")
    assert out["architecture"] == "x86_64" and out["logical_cpus"] == 8
    assert out["cores_per_socket"] == 4
    assert "flags" not in out and "cpu_s" not in out


def test_memory_parser_and_topology():
    data = parse_meminfo("MemTotal: 8192 kB\nMemAvailable: 4096 kB\n")
    assert data["mem_total_bytes"] == 8192 * 1024
    parsed = parse_dmidecode_memory("Handle 0x1\nMemory Device\n Size: 8 GB\n Locator: DIMM_A\nHandle 0x2\nMemory Device\n Size: No Module Installed\n Locator: DIMM_B\n")
    assert (parsed["used_slots"], parsed["free_slots"]) == (1, 1)
    assert topology_fallback("MemTotal: 1024 kB\n")["topology_available"] is False


def test_storage_and_gpu_parsers():
    parsed = parse_lsblk_json(json.dumps({"blockdevices": [{"name": "sda", "type": "disk", "children": [{"name": "sda1", "type": "part"}]}]}))
    assert (parsed["disk_count"], parsed["partition_count"]) == (1, 1)
    assert "flat_devices" not in parsed and "blockdevices" not in parsed
    gpu = parse_lspci("00:02.0 VGA compatible controller: Example Graphics\n")
    assert gpu["gpu_count"] == 1


def test_router_and_strict_selection():
    assert route("how much RAM and what CPU", {"get_memory_topology", "get_cpu_info"}) == ["get_memory_topology", "get_cpu_info"]
    assert runner.validate_selection_json('{"tools":[{"name":"get_cpu_info"}]}', {"get_cpu_info"}) == ["get_cpu_info"]
    for bad in ('{"tools":[{"name":"get_cpu_info; id"}]}', '{"tools":[],"command":"id"}', 'not json'):
        with pytest.raises(ValueError):
            runner.validate_selection_json(bad, {"get_cpu_info"})
    with pytest.raises(ValueError):
        runner.validate_tool_call("get_cpu_info", {"arg": "x"})
    assert "get_virtualization_info" in route("Is WSL2 virtualized?", {"get_virtualization_info"})
    assert "get_memory_topology" in runner.available_tools()
    assert route("What CPU model is installed?", {"get_cpu_info", "get_dmi_identity"}) == ["get_cpu_info"]
    assert route("What operating system is this?", {"get_system_info"}) == ["get_system_info"]


def test_all_tool_schemas_match_registry_and_reject_extra_arguments():
    schemas = runner.TOOL_SCHEMAS
    assert {item["function"]["name"] for item in schemas} == set(runner.REGISTRY)
    for item in schemas:
        function = item["function"]
        params = function["parameters"]
        assert params == {
            "type": "object", "properties": {}, "required": [], "additionalProperties": False
        }
        assert function["name"] in runner.REGISTRY
        with pytest.raises(ValueError):
            runner.validate_tool_call(function["name"], {"unexpected": "value"})


def test_timeout_and_unavailable(monkeypatch):
    def timeout(*args, **kwargs):
        assert kwargs["shell"] is False
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])
    monkeypatch.setattr(runner.Path, "is_file", lambda self: True)
    monkeypatch.setattr(runner.subprocess, "run", timeout)
    assert "timed out" in runner.execute_tool("get_cpu_info")["error"]
    monkeypatch.setattr(runner.Path, "is_file", lambda self: False)
    assert "unavailable" in runner.execute_tool("get_cpu_info")["error"]


def test_session_memory_and_followup_cache():
    s = Session()
    s.add_user("show RAM")
    s.record("get_memory_summary", {"mem_total_gib": 8})
    s.add_assistant("8 GB")
    s.add_user("and CPU?")
    assert s.fact("get_memory_summary")["mem_total_gib"] == 8
    assert len(s.history) == 3
    s.clear()
    assert not s.history and not s.facts


def test_assistant_followup_uses_cached_facts_and_ignores_misroute(monkeypatch):
    from hwassist.assistant import HardwareAssistant

    class FakeClient:
        def chat(self, **kwargs):
            messages = kwargs["messages"]
            if "tools" in kwargs:
                return SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[]))
            if messages[-1]["content"].startswith("Select only tools"):
                # Model chooses CPU even for a RAM question; the deterministic
                # route must keep this unrelated selection from executing.
                return SimpleNamespace(message=SimpleNamespace(content='{"tools":[{"name":"get_cpu_info"}]}'))
            return SimpleNamespace(message=SimpleNamespace(content="Grounded answer."))

    calls = []
    def fake_execute(name, args):
        calls.append(name)
        return {"mem_total_gib": 7.6} if name == "get_memory_summary" else {"model_name": "Test CPU"}
    monkeypatch.setattr("hwassist.assistant.execute_tool", fake_execute)
    monkeypatch.setattr("hwassist.assistant.available_tools", lambda: {"get_memory_summary", "get_memory_topology", "get_cpu_info"})
    assistant = HardwareAssistant(client=FakeClient())
    assistant.reply("How much RAM is installed?")
    assistant.reply("And what about the CPU?")
    assert "get_memory_summary" in calls
    assert "get_cpu_info" in calls
    assert "get_block_devices" not in calls
    assert assistant.session.fact("get_memory_summary")["mem_total_gib"] == 7.6


def test_native_tool_loop_returns_structured_result_then_final_answer(monkeypatch):
    from hwassist.assistant import HardwareAssistant

    class FakeClient:
        def __init__(self):
            self.requests = []
        def chat(self, **kwargs):
            self.requests.append(kwargs)
            if len(self.requests) == 1:
                call = SimpleNamespace(
                    id="call-1",
                    function=SimpleNamespace(name="get_cpu_info", arguments={}),
                )
                return SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call]))
            messages = kwargs["messages"]
            assert messages[-2]["role"] == "assistant"
            assert messages[-1]["role"] == "tool"
            assert messages[-1]["tool_name"] == "get_cpu_info"
            assert json.loads(messages[-1]["content"]) == {"model_name": "Test CPU", "logical_cpus": 4}
            return SimpleNamespace(message=SimpleNamespace(content="Verified CPU: Test CPU, 4 logical CPUs.", tool_calls=[]))

    monkeypatch.setattr("hwassist.assistant.available_tools", lambda: {"get_cpu_info"})
    monkeypatch.setattr("hwassist.assistant.execute_tool", lambda name, args: {"model_name": "Test CPU", "logical_cpus": 4})
    client = FakeClient()
    assistant = HardwareAssistant(client=client)
    answer = assistant.reply("What CPU is installed?")
    assert answer == "CPU: Test CPU."
    assert len(client.requests) == 2
    offered = client.requests[0]["tools"]
    assert [item["function"]["name"] for item in offered] == ["get_cpu_info"]


def test_router_required_tools_finish_before_final_answer(monkeypatch):
    from hwassist.assistant import HardwareAssistant

    class FakeClient:
        def chat(self, **kwargs):
            system = kwargs["messages"][0]["content"]
            assert '"get_memory_topology"' in system
            assert '"get_memory_summary"' in system
            return SimpleNamespace(message=SimpleNamespace(content="RAM topology is unavailable; Linux reports 8 GiB."))

    monkeypatch.setattr("hwassist.assistant.available_tools", lambda: {"get_memory_topology", "get_memory_summary"})
    calls = []
    def execute(name, args):
        calls.append(name)
        if name == "get_memory_topology":
            return {"topology_available": False, "total_memory_gib": 8}
        return {"mem_total_gib": 8}
    monkeypatch.setattr("hwassist.assistant.execute_tool", execute)
    assistant = HardwareAssistant(client=FakeClient())

    def partial_loop(messages, candidates):
        assistant.session.record("get_memory_topology", execute("get_memory_topology", {}))
        return {"get_memory_topology": assistant.session.fact("get_memory_topology")}, "Premature answer"
    monkeypatch.setattr(assistant, "_native_tool_loop", partial_loop)

    answer = assistant.reply("How much RAM is installed and how many slots?")
    assert "8.00 GiB" in answer
    assert "unavailable" in answer
    assert "get_memory_summary" in calls
    assert assistant.session.fact("get_memory_summary")["mem_total_gib"] == 8


def test_ram_answer_cannot_invent_slot_counts_or_capacity():
    from hwassist.assistant import HardwareAssistant
    facts = {
        "get_memory_topology": {"topology_available": False, "total_memory_gib": 7.62},
        "get_memory_summary": {"mem_total_gib": 7.62, "mem_available_gib": 5.53},
    }
    answer = HardwareAssistant._memory_answer(
        "How many physical RAM slots are used and what is the maximum capacity?",
        facts,
        "WSL2 detected.",
    )
    assert answer is not None
    assert "7.62 GiB" in answer
    assert "unavailable" in answer
    assert "2 physical" not in answer
    assert not HardwareAssistant._numeric_claims_grounded("You have 64 GiB maximum.", facts)


def test_answer_prompt_requires_direct_concrete_and_non_vague_style():
    from hwassist.prompts import SYSTEM_PROMPT
    assert "Lead with the direct answer" in SYSTEM_PROMPT
    assert "concrete values and units" in SYSTEM_PROMPT
    assert "avoid vague phrases" in SYSTEM_PROMPT


def test_cpu_reply_uses_short_fact_based_format():
    from hwassist.assistant import HardwareAssistant
    answer = HardwareAssistant._cpu_answer(
        "What CPU model is installed and how many logical CPUs are visible?",
        {"get_cpu_info": {"model_name": "Example CPU 123", "cores_per_socket": 4, "sockets": 1, "logical_cpus": 8}},
    )
    assert answer == "CPU: Example CPU 123. 4 cores across 1 socket; 8 logical CPUs visible to Linux."


def test_unavailable_dmi_and_gpu_names_are_not_filled_in_by_model():
    from hwassist.assistant import HardwareAssistant
    assert "cannot determine" in HardwareAssistant._unavailable_answer(
        "What motherboard model is this?",
        {"get_dmi_identity": {"available": False, "error": "DMI unavailable"}},
        None,
    )
    answer = HardwareAssistant._unavailable_answer(
        "What GPU model is installed?",
        {"get_gpu_info": {"devices": [{"vendor_id": "0x1414", "device_id": "0x008e"}]}},
        None,
    )
    assert "model name is unavailable" in answer
