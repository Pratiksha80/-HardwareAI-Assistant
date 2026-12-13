"""Parse ``dmidecode`` output for memory, BIOS and system identity."""

from __future__ import annotations

_MISSING_VALUES = {"", "none", "unknown", "not specified", "no module installed"}


def _blocks(text: str) -> list[list[str]]:
    """Split dmidecode output into per-handle blocks."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("Handle "):
            if current:
                blocks.append(current)
                current = []
        current.append(line)
    if current:
        blocks.append(current)
    return blocks


def _fields(block: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in block:
        stripped = line.strip()
        if not stripped or stripped.startswith("Handle "):
            continue
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        fields[key.strip()] = value.strip()
    return fields


def _is_installed(size: str | None) -> bool:
    return bool(size) and size.strip().lower() not in _MISSING_VALUES


def parse_dmidecode_memory(text: str) -> dict:
    """Extract maximum capacity and per-slot memory details."""
    maximum: str | None = None
    slots: list[dict] = []

    for block in _blocks(text):
        fields = _fields(block)
        if "Maximum Capacity" in fields:
            maximum = fields["Maximum Capacity"]
        if "Size" in fields and ("Locator" in fields or "Form Factor" in fields):
            size = fields.get("Size")
            slots.append(
                {
                    "locator": fields.get("Locator", "Unknown"),
                    "bank_locator": fields.get("Bank Locator"),
                    "size": size,
                    "installed": _is_installed(size),
                    "type": fields.get("Type"),
                    "form_factor": fields.get("Form Factor"),
                    "speed": fields.get("Speed"),
                    "manufacturer": fields.get("Manufacturer"),
                    "part_number": fields.get("Part Number"),
                }
            )

    installed = [slot for slot in slots if slot["installed"]]
    return {
        "topology_available": True,
        "maximum_capacity": maximum or "Unknown",
        "total_slots": len(slots),
        "used_slots": len(installed),
        "free_slots": len(slots) - len(installed),
        "installed_modules": installed,
        "slots": slots,
        "source": "dmidecode",
    }


def _first_block_fields(text: str, needle: str) -> dict[str, str]:
    for block in _blocks(text):
        if any(needle in line for line in block):
            return _fields(block)
    return {}


def parse_dmidecode_bios(text: str) -> dict:
    fields = _first_block_fields(text, "BIOS Information")
    return {
        "vendor": fields.get("Vendor"),
        "version": fields.get("Version"),
        "release_date": fields.get("Release Date"),
        "address": fields.get("Address"),
        "rom_size": fields.get("ROM Size"),
        "runtime_size": fields.get("Runtime Size"),
        "source": "dmidecode",
    }


def parse_dmidecode_system(text: str) -> dict:
    fields = _first_block_fields(text, "System Information")
    return {
        "manufacturer": fields.get("Manufacturer"),
        "product_name": fields.get("Product Name"),
        "version": fields.get("Version"),
        "serial_number": fields.get("Serial Number"),
        "uuid": fields.get("UUID"),
        "family": fields.get("Family"),
        "source": "dmidecode",
    }
