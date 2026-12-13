"""Read-only access to unprivileged sysfs/procfs interfaces."""

from __future__ import annotations

from pathlib import Path

DMI_DIR = Path("/sys/class/dmi/id")

#: DMI identity fields exposed (some are root-only and may fail to read).
DMI_FIELDS = {
    "sys_vendor": "sys_vendor",
    "product_name": "product_name",
    "product_version": "product_version",
    "product_family": "product_family",
    "board_vendor": "board_vendor",
    "board_name": "board_name",
    "bios_vendor": "bios_vendor",
    "bios_version": "bios_version",
    "bios_date": "bios_date",
    "chassis_type": "chassis_type",
    "chassis_vendor": "chassis_vendor",
    "serial_number": "product_serial",
}

MEMINFO = Path("/proc/meminfo")


def read_meminfo() -> str:
    return MEMINFO.read_text(encoding="utf-8", errors="replace")


def read_dmi_identity() -> dict:
    """Read /sys/class/dmi/id without requiring root; skip unreadable files."""
    data: dict = {}
    for key, filename in DMI_FIELDS.items():
        path = DMI_DIR / filename
        try:
            value = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if value:
            data[key] = value
    if data:
        data["source"] = "sysfs_dmi"
    return data


def dmi_identity_available() -> bool:
    try:
        return DMI_DIR.is_dir() and any((DMI_DIR / name).exists() for name in DMI_FIELDS.values())
    except OSError:  # pragma: no cover - defensive
        return False


PCI_DEVICES = Path("/sys/bus/pci/devices")


def read_pci_display_devices() -> list[dict]:
    """Return display-controller PCI devices from sysfs (no lspci needed).

    PCI class ``0x03xxxx`` covers VGA/3D/display controllers.
    """
    devices: list[dict] = []
    try:
        entries = list(PCI_DEVICES.iterdir())
    except OSError:
        return devices

    for entry in entries:
        try:
            pci_class = (entry / "class").read_text().strip()
        except OSError:
            continue
        if not pci_class.lower().startswith("0x03"):
            continue

        def _read(name: str) -> str | None:
            try:
                return (entry / name).read_text().strip()
            except OSError:
                return None

        devices.append(
            {
                "slot": entry.name,
                "class_id": pci_class,
                "vendor_id": _read("vendor"),
                "device_id": _read("device"),
                "driver": (entry / "driver").resolve().name if (entry / "driver").exists() else None,
            }
        )
    return devices


def pci_display_available() -> bool:
    return bool(read_pci_display_devices())
