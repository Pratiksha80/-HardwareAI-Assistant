"""Parse ``lspci`` output and identify display adapters."""

from __future__ import annotations

import re

_LINE_RE = re.compile(r"^(?P<slot>[0-9a-fA-F:.]+)\s+(?P<cls>[^:]+):\s*(?P<desc>.+)$")
_GPU_HINTS = ("vga", "3d controller", "display controller", "graphics")


def parse_lspci(text: str) -> dict:
    devices: list[dict] = []
    gpus: list[dict] = []

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        match = _LINE_RE.match(line)
        if match:
            item = {
                "slot": match.group("slot"),
                "class": match.group("cls").strip(),
                "description": match.group("desc").strip(),
            }
        else:
            item = {"slot": None, "class": None, "description": line}

        devices.append(item)
        haystack = f"{item['class'] or ''} {item['description']}".lower()
        if any(hint in haystack for hint in _GPU_HINTS):
            gpus.append(item)

    return {"devices": devices, "gpus": gpus, "count": len(devices), "gpu_count": len(gpus)}
