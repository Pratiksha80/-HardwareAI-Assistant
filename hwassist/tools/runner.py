"""Allow-listed, read-only Linux hardware command execution."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .parsers import (
    parse_dmidecode_memory, parse_lscpu, parse_lsblk_json,
    parse_lspci,
)
from .parsers.mem import parse_meminfo, topology_fallback
from .parsers.sysfs import PCI_DEVICES, read_dmi_identity, read_meminfo, read_pci_display_devices


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    executable: str | None
    args: tuple[str, ...]
    parser: Callable[[str], dict]
    timeout: float = 5.0
    parameters: dict | None = None


def _parse_system(text: str) -> dict:
    release: dict[str, str] = {}
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                release[key] = value.strip().strip('"')
    except OSError:
        pass
    return {"kernel": text.strip(), "distribution": release.get("PRETTY_NAME"), "wsl2": detect_wsl2(), "source": "uname+os-release"}


def _parse_virtualization(text: str) -> dict:
    cpu = parse_lscpu(text)
    return {
        "wsl2": detect_wsl2(),
        "hypervisor_present": bool(cpu.get("hypervisor_vendor")) or detect_wsl2(),
        "hypervisor_vendor": cpu.get("hypervisor_vendor"),
        "virtualization_type": cpu.get("virtualization_type"),
        "cpu_virtualization": cpu.get("virtualization"),
        "source": "lscpu+kernel",
    }


def detect_wsl2() -> bool:
    try:
        text = Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8").lower()
        return "microsoft" in text or "wsl" in text
    except OSError:
        return "WSL_DISTRO_NAME" in os.environ


def _parse_topology(text: str) -> dict:
    try:
        result = parse_dmidecode_memory(text)
        if result["total_slots"] == 0:
            raise ValueError("dmidecode returned no memory devices")
        return result
    except (ValueError, KeyError):
        return topology_fallback(read_meminfo())


def _gpu_sysfs(_: str) -> dict:
    if not PCI_DEVICES.is_dir():
        return {"available": False, "error": "PCI display-device data unavailable"}
    devices = read_pci_display_devices()
    return {"devices": devices, "gpu_count": len(devices), "source": "sysfs_pci"}


def _dmi_sysfs(_: str) -> dict:
    data = read_dmi_identity()
    if not data:
        return {"available": False, "wsl2": detect_wsl2(), "error": "DMI identity is unavailable or permission was denied"}
    return {**data, "wsl2": detect_wsl2()}


REGISTRY: dict[str, Tool] = {
    "get_cpu_info": Tool("get_cpu_info", "CPU model, architecture, sockets, cores and threads.", "/usr/bin/lscpu", (), parse_lscpu),
    "get_memory_summary": Tool("get_memory_summary", "Current RAM and swap usage in bytes.", None, (), lambda _: parse_meminfo(read_meminfo())),
    "get_memory_topology": Tool("get_memory_topology", "Physical RAM modules and slot topology when DMI permits.", "/usr/sbin/dmidecode", ("--type", "memory"), _parse_topology),
    "get_block_devices": Tool("get_block_devices", "Storage devices and partitions, without filesystem details.", "/usr/bin/lsblk", ("--json", "--bytes", "--output", "NAME,SIZE,TYPE,MOUNTPOINT,MODEL,ROTA,TRAN"), parse_lsblk_json),
    "get_gpu_info": Tool("get_gpu_info", "Display controllers visible on the PCI bus.", None, (), _gpu_sysfs),
    "get_pci_devices": Tool("get_pci_devices", "PCI devices, when lspci is installed.", "/usr/bin/lspci", ("-nn",), parse_lspci),
    "get_system_info": Tool("get_system_info", "Kernel and operating system identity.", "/usr/bin/uname", ("-a",), _parse_system),
    "get_virtualization_info": Tool("get_virtualization_info", "Virtualization and hypervisor details visible to Linux.", "/usr/bin/lscpu", (), _parse_virtualization),
    "get_dmi_identity": Tool("get_dmi_identity", "System and motherboard identity fields exposed through sysfs.", None, (), _dmi_sysfs),
}

TOOL_SCHEMAS = [
    {"type": "function", "function": {"name": t.name, "description": t.description,
     "parameters": t.parameters or {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}}
    for t in REGISTRY.values()
]


def available_tools() -> set[str]:
    available = set()
    for name, tool in REGISTRY.items():
        if name == "get_memory_topology":
            available.add(name)  # /proc fallback remains useful without dmidecode.
        elif tool.executable is None:
            available.add(name)
        elif Path(tool.executable).is_file() and os.access(tool.executable, os.X_OK):
            available.add(name)
    return available


def validate_tool_call(name: object, arguments: object) -> Tool:
    if not isinstance(name, str) or name not in REGISTRY:
        raise ValueError("Unknown hardware tool")
    if not isinstance(arguments, dict) or arguments:
        raise ValueError("This tool accepts no arguments")
    return REGISTRY[name]


def execute_tool(name: object, arguments: object = None, *, timeout: float | None = None) -> dict:
    args = {} if arguments is None else arguments
    tool = validate_tool_call(name, args)
    if tool.executable is None:
        try:
            return tool.parser("")
        except (OSError, ValueError) as exc:
            return {"available": False, "error": f"System data unavailable: {exc}"}
    if not Path(tool.executable).is_file():
        if name == "get_memory_topology":
            try:
                return topology_fallback(read_meminfo())
            except OSError as exc:
                return {"topology_available": False, "available": False, "error": f"Memory data unavailable: {exc}"}
        return {"available": False, "error": f"Required command unavailable: {Path(tool.executable).name}"}
    try:
        result = subprocess.run(
            [tool.executable, *tool.args], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            check=False, timeout=tool.timeout if timeout is None else timeout,
            shell=False, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        )
    except subprocess.TimeoutExpired:
        return {"available": False, "error": f"{name} timed out"}
    except OSError as exc:
        return {"available": False, "error": f"Could not run {Path(tool.executable).name}: {exc.strerror}"}
    if result.returncode:
        if name == "get_memory_topology":
            try:
                fallback = topology_fallback(read_meminfo())
                fallback["note"] += " dmidecode was unavailable or permission was denied."
                return fallback
            except OSError:
                pass
        detail = result.stderr.strip()[:300]
        return {"available": False, "error": detail or f"{name} exited with status {result.returncode}"}
    try:
        parsed = tool.parser(result.stdout)
        if not isinstance(parsed, dict):
            raise ValueError("parser returned a non-object result")
        return parsed
    except Exception as exc:
        return {"available": False, "error": f"Could not parse {name} output: {exc}"}


def validate_selection_json(text: str, available: set[str] | None = None) -> list[str]:
    """Validate strict JSON emitted by the model: {"tools":[{"name":...}]} ."""
    if len(text) > 4000:
        raise ValueError("Selection response too large")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Selection must be valid JSON") from exc
    if not isinstance(data, dict) or set(data) != {"tools"} or not isinstance(data["tools"], list):
        raise ValueError("Selection schema must contain only a tools array")
    allow = available if available is not None else available_tools()
    result = []
    for item in data["tools"]:
        if not isinstance(item, dict) or set(item) != {"name"}:
            raise ValueError("Each tool selection must contain only a name")
        name = item["name"]
        validate_tool_call(name, {})
        if name not in allow:
            raise ValueError("Selected hardware tool is unavailable")
        if name not in result:
            result.append(name)
    if len(result) > 6:
        raise ValueError("Too many tools selected")
    return result


def wsl_limitations() -> str | None:
    if detect_wsl2():
        return ("WSL2 detected. Physical RAM slots, motherboard maximum memory capacity, "
                "and physical disk specifications may not be exposed to this Linux environment.")
    return None
