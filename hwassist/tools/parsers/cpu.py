"""Parse lscpu output into concise, stable CPU facts."""
from __future__ import annotations

import re


def _normalise_key(key: str) -> str:
    key = key.strip().lower()
    key = re.sub(r"[^a-z0-9]+", "_", key)
    return key.strip("_")


_FIELD_MAP = {
    "architecture": "architecture",
    "cpu_op_mode_s": "cpu_modes",
    "address_sizes": "address_sizes",
    "byte_order": "byte_order",
    "cpu_s": "logical_cpus",
    "on_line_cpu_s_list": "online_cpu_list",
    "vendor_id": "vendor_id",
    "model_name": "model_name",
    "cpu_family": "cpu_family",
    "model": "model_number",
    "stepping": "stepping",
    "thread_s_per_core": "threads_per_core",
    "core_s_per_socket": "cores_per_socket",
    "socket_s": "sockets",
    "virtualization": "cpu_virtualization",
    "hypervisor_vendor": "hypervisor_vendor",
    "virtualization_type": "virtualization_type",
    "numa_node_s": "numa_nodes",
    "l1d_cache": "l1d_cache",
    "l1i_cache": "l1i_cache",
    "l2_cache": "l2_cache",
    "l3_cache": "l3_cache",
}

_INTEGER_FIELDS = {
    "logical_cpus", "cpu_family", "model_number", "stepping",
    "threads_per_core", "cores_per_socket", "sockets", "numa_nodes",
}


def parse_lscpu(text: str) -> dict:
    """Parse only useful CPU identity/topology fields, excluding noisy flags."""
    raw: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        norm = _normalise_key(key)
        if norm:
            raw[norm] = value.strip()
    data: dict = {}
    for source, target in _FIELD_MAP.items():
        value = raw.get(source)
        if value is None:
            continue
        data[target] = int(value) if target in _INTEGER_FIELDS and value.isdigit() else value
    return data
