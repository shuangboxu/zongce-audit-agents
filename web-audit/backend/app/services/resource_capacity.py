from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class ResourceSnapshot:
    effective_cpu: float
    available_memory_bytes: int | None
    load_one_minute: float | None


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def _effective_cpu() -> float:
    candidates: list[float] = []
    count = os.cpu_count()
    if count:
        candidates.append(float(count))
    try:
        candidates.append(float(len(os.sched_getaffinity(0))))
    except (AttributeError, OSError):
        pass

    cpu_max = _read("/sys/fs/cgroup/cpu.max").split()
    if len(cpu_max) == 2 and cpu_max[0] != "max":
        try:
            candidates.append(int(cpu_max[0]) / int(cpu_max[1]))
        except (ValueError, ZeroDivisionError):
            pass
    else:
        quota = _read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
        period = _read("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
        try:
            if int(quota) > 0 and int(period) > 0:
                candidates.append(int(quota) / int(period))
        except ValueError:
            pass
    return max(0.1, min(candidates) if candidates else 1.0)


def _host_available_memory() -> int | None:
    for line in _read("/proc/meminfo").splitlines():
        if line.startswith("MemAvailable:"):
            try:
                return int(line.split()[1]) * 1024
            except (IndexError, ValueError):
                return None
    return None


def _windows_available_memory() -> int | None:
    if os.name != "nt":
        return None
    try:
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("memory_load", ctypes.c_ulong),
                ("total_physical", ctypes.c_ulonglong),
                ("available_physical", ctypes.c_ulonglong),
                ("total_page_file", ctypes.c_ulonglong),
                ("available_page_file", ctypes.c_ulonglong),
                ("total_virtual", ctypes.c_ulonglong),
                ("available_virtual", ctypes.c_ulonglong),
                ("available_extended_virtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.available_physical)
    except (AttributeError, OSError, ValueError):
        pass
    return None


def _cgroup_available_memory() -> int | None:
    maximum = _read("/sys/fs/cgroup/memory.max")
    current = _read("/sys/fs/cgroup/memory.current")
    if maximum and maximum != "max" and current:
        try:
            return max(0, int(maximum) - int(current))
        except ValueError:
            return None
    maximum = _read("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    current = _read("/sys/fs/cgroup/memory/memory.usage_in_bytes")
    try:
        limit = int(maximum)
        used = int(current)
        if 0 < limit < 1 << 60:
            return max(0, limit - used)
    except ValueError:
        pass
    return None


def resource_snapshot() -> ResourceSnapshot:
    memory_values = [
        value
        for value in (
            _host_available_memory(),
            _windows_available_memory(),
            _cgroup_available_memory(),
        )
        if value is not None
    ]
    try:
        load = float(os.getloadavg()[0])
    except (AttributeError, OSError):
        load = None
    return ResourceSnapshot(
        effective_cpu=_effective_cpu(),
        available_memory_bytes=min(memory_values) if memory_values else None,
        load_one_minute=load,
    )


def calculate_worker_capacity(config: Mapping[str, object], snapshot: ResourceSnapshot, running: int = 0) -> int:
    raw_override = str(config.get("HEAVY_JOB_CONCURRENCY", "auto")).strip().lower()
    if raw_override != "auto":
        try:
            cpu_slots = max(0, int(raw_override))
        except ValueError:
            cpu_slots = 0
    else:
        reserve_ratio = float(config.get("HEAVY_JOB_CPU_RESERVE_RATIO", 0.30))
        usable_cpu = max(0.1, snapshot.effective_cpu * max(0.0, 1.0 - reserve_ratio))
        cpu_slots = max(1, math.floor(usable_cpu))

    memory_slots = cpu_slots
    if snapshot.available_memory_bytes is not None:
        reserve = int(config.get("HEAVY_JOB_MEMORY_RESERVE_BYTES", 1024 * 1024 * 1024))
        estimate = max(1, int(config.get("HEAVY_JOB_MEMORY_ESTIMATE_BYTES", 512 * 1024 * 1024)))
        memory_slots = max(0, math.floor((snapshot.available_memory_bytes - reserve) / estimate))
    capacity = min(cpu_slots, memory_slots)

    load_ratio = None if snapshot.load_one_minute is None else snapshot.load_one_minute / snapshot.effective_cpu
    if load_ratio is not None and load_ratio >= float(config.get("HEAVY_JOB_LOAD_START_RATIO", 0.85)):
        return running
    return max(running, capacity)


def queue_limit(config: Mapping[str, object], snapshot: ResourceSnapshot | None = None) -> int:
    raw = str(config.get("HEAVY_JOB_QUEUE_LIMIT", "auto")).strip().lower()
    if raw != "auto":
        try:
            return max(1, int(raw))
        except ValueError:
            return 1
    capacity = calculate_worker_capacity(config, snapshot or resource_snapshot())
    return max(1, capacity * 4)
