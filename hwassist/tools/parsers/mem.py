"""Parse memory summaries and provide a topology fallback."""

from __future__ import annotations

GB = 1024 ** 3


def parse_free_b(text: str) -> dict:
    """Parse ``free -b`` into byte counts, including swap."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        raise ValueError("unexpected 'free' output")

    header = lines[0].split()
    # Rows are "Mem:" and "Swap:"; map each to the header columns.
    result: dict = {}
    for line in lines[1:]:
        parts = line.split()
        if not parts:
            continue
        label = parts[0].rstrip(":").lower()
        values = parts[1:]
        row: dict = {}
        for name, value in zip(header, values):
            if value.isdigit():
                row[name] = int(value)
        result[label] = row
    return result


def parse_meminfo(text: str) -> dict:
    """Parse ``/proc/meminfo`` into byte counts plus convenience ratios."""
    raw: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        parts = value.split()
        if parts and parts[0].isdigit():
            raw[key.strip()] = int(parts[0]) * 1024

    total = raw.get("MemTotal", 0)
    if total <= 0:
        raise ValueError("MemTotal is missing from /proc/meminfo")
    available = raw.get("MemAvailable", raw.get("MemFree", 0))
    return {
        "mem_total_bytes": total,
        "mem_total_gib": round(total / GB, 2),
        "mem_free_bytes": raw.get("MemFree", 0),
        "mem_available_bytes": available,
        "mem_available_gib": round(available / GB, 2),
        "swap_total_bytes": raw.get("SwapTotal", 0),
        "swap_total_gib": round(raw.get("SwapTotal", 0) / GB, 2),
    }


def topology_fallback(meminfo_text: str) -> dict:
    """Best-effort memory topology when DMI/dmidecode is unavailable."""
    summary = parse_meminfo(meminfo_text)
    return {
        "topology_available": False,
        "maximum_capacity": "Unknown",
        "total_slots": None,
        "used_slots": None,
        "free_slots": None,
        "installed_modules": [],
        "slots": [],
        "total_memory_bytes": summary["mem_total_bytes"],
        "total_memory_gib": summary["mem_total_gib"],
        "source": "proc_meminfo_fallback",
        "note": (
            "Physical memory-slot topology could not be read (dmidecode/DMI "
            "unavailable or not permitted). Only total memory is reported."
        ),
    }
