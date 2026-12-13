"""Parse ``lsblk -J`` output."""

from __future__ import annotations

import json


def _walk(devices: list[dict]) -> list[dict]:
    flat: list[dict] = []
    for device in devices:
        flat.append({k: v for k, v in device.items() if k != "children"})
        children = device.get("children") or []
        if children:
            flat.extend(_walk(children))
    return flat


def parse_lsblk_json(text: str) -> dict:
    """Return block devices plus a flattened view and disk-level summary."""
    data = json.loads(text)
    devices = data.get("blockdevices") or []
    flat = _walk(devices)
    disks = [d for d in flat if (d.get("type") or "").lower() == "disk"]
    partitions = [d for d in flat if (d.get("type") or "").lower() in {"part", "lvm", "crypt"}]
    return {
        "disks": disks,
        "partitions": partitions,
        "disk_count": len(disks),
        "partition_count": len(partitions),
    }
