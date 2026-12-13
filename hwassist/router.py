"""Deterministic keyword router.

The local model is tiny (llama3.2:1b) and may fail to emit a tool call. This
router gives the agent a deterministic fallback so hardware facts are still
gathered when the model forgets.
"""

from __future__ import annotations

import re

#: Keyword groups mapped to the tools that answer them.
KEYWORD_GROUPS: dict[str, tuple[str, ...]] = {
    "memory": ("ram", "memory", "dimm", "slot", "mem", "sodimm", "swap", "capacity", "upgrade", "upgradeable"),
    "cpu": ("cpu", "processor", "core", "thread", "clock", "frequency", "lscpu"),
    "storage": ("disk", "drive", "ssd", "hdd", "storage", "nvme", "partition", "mount", "filesystem"),
    "gpu": ("gpu", "graphics", "vga", "nvidia", "radeon", "arc", "display"),
    "pci": ("pci", "bus"),
    "identity": ("bios", "serial", "motherboard", "manufacturer", "chassis", "product", "vendor"),
    "system_info": ("system", "kernel", "linux", "operating", "os", "hostname"),
    "virtualization": ("virtualization", "virtualised", "virtualized", "hypervisor", "wsl", "container"),
}

#: Tools to suggest per keyword group, in priority order.
GROUP_TOOLS: dict[str, tuple[str, ...]] = {
    "memory": ("get_memory_topology", "get_memory_summary"),
    "cpu": ("get_cpu_info",),
    "storage": ("get_block_devices",),
    "gpu": ("get_gpu_info",),
    "pci": ("get_pci_devices",),
    "identity": ("get_dmi_identity",),
    "system_info": ("get_system_info",),
    "virtualization": ("get_virtualization_info",),
}


def _group_for_word(word: str) -> str | None:
    for group, keywords in KEYWORD_GROUPS.items():
        if any(word == kw or (len(kw) > 3 and word.startswith(kw)) for kw in keywords):
            return group
    return None


def route(text: str, available: set[str]) -> list[str]:
    """Return tool names (available ones only) appropriate for *text*.

    Ordering is deterministic and duplicate-free.
    """
    words = re.findall(r"[a-z0-9]+", text.lower())
    groups: list[str] = []
    for word in words:
        group = _group_for_word(word)
        if group and group not in groups:
            groups.append(group)

    suggested: list[str] = []
    for group in groups:
        for tool in GROUP_TOOLS[group]:
            if tool in available and tool not in suggested:
                suggested.append(tool)
    return suggested
