"""读取 CPU/内存计数；Linux 容器优先使用 cgroup 限额，失败时回退整机计数。"""
import ctypes
import math
import os
import time
from pathlib import Path
from threading import Lock

CGROUP_ROOT = Path('/sys/fs/cgroup')
_previous = None
_previous_cgroup = None
_lock = Lock()
_monotonic = time.monotonic


def _read_text(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def _positive_int(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _cpu_quota_pair(root=None):
    root = Path(root or CGROUP_ROOT)
    values = _read_text(root / 'cpu.max')
    if values:
        parts = values.split()
        if len(parts) == 2 and parts[0] != 'max':
            quota, period = _positive_int(parts[0]), _positive_int(parts[1])
            if quota and period:
                return quota, period
    quota = _positive_int(_read_text(root / 'cpu' / 'cpu.cfs_quota_us'))
    period = _positive_int(_read_text(root / 'cpu' / 'cpu.cfs_period_us'))
    return (quota, period) if quota and period else None


def _cpu_quota_cpus(root=None):
    pair = _cpu_quota_pair(root)
    return pair[0] / pair[1] if pair else None


def effective_cpu_count():
    quota = _cpu_quota_cpus()
    if quota is not None:
        return max(1, math.ceil(quota - 1e-9))
    return os.cpu_count() or 1


def _memory_limit_bytes(root=None):
    root = Path(root or CGROUP_ROOT)
    value = _read_text(root / 'memory.max')
    if value and value != 'max':
        limit = _positive_int(value)
        if limit:
            return limit
    limit = _positive_int(_read_text(root / 'memory' / 'memory.limit_in_bytes'))
    return limit if limit and limit < (1 << 60) else None


def memory_limit_mb():
    limit = _memory_limit_bytes()
    if limit:
        return max(0, limit // 1048576)
    return host_memory_mb()


def host_cpu_count():
    return os.cpu_count() or 1


def host_memory_mb():
    try:
        if os.name == 'nt':
            class Memory(ctypes.Structure):
                _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [(name, ctypes.c_ulonglong) for name in
                    ('total', 'available', 'page_total', 'page_available', 'virtual_total', 'virtual_available', 'extended')]
            value = Memory(); value.length = ctypes.sizeof(value)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
                return value.total // 1048576
            return 0
        fields = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines() if ':' in line}
        return fields['MemTotal'] // 1024
    except (ValueError, OSError, AttributeError):
        return 0


def isolation_kind():
    if os.name == 'nt':
        return 'host'
    if Path('/.dockerenv').exists() or Path('/run/.containerenv').exists():
        return 'container'
    cgroup = _read_text(Path('/proc/1/cgroup')) or ''
    return 'container' if any(token in cgroup for token in ('docker', 'containerd', 'kubepods', 'podman', 'lxc')) else 'host'


def metrics_source():
    return 'cgroup' if _cpu_quota_cpus() is not None or _memory_limit_bytes() is not None else 'host'


def _inactive_file_bytes(root):
    values = _read_text(Path(root) / 'memory.stat')
    if not values:
        return 0
    for line in values.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == 'inactive_file':
            return _positive_int(parts[1]) or 0
    return 0


def _cgroup_cpu_usage_usec(root=None):
    root = Path(root or CGROUP_ROOT)
    if _cpu_quota_cpus(root) is None:
        return None
    values = _read_text(root / 'cpu.stat')
    if values:
        for line in values.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] == 'usage_usec':
                return _positive_int(parts[1])
    usage = _positive_int(_read_text(root / 'cpuacct' / 'cpuacct.usage'))
    return usage // 1000 if usage is not None else None


def counters():
    if os.name == 'nt':
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return kernel.value + user.value, idle.value
    values = (Path('/proc/stat').read_text().splitlines()[0]).split()
    ticks = [int(value) for value in values[1:9]]
    return sum(ticks), ticks[3] + ticks[4]


def used_memory():
    limit = _memory_limit_bytes()
    if limit:
        current = _positive_int(_read_text(CGROUP_ROOT / 'memory.current'))
        if current is not None:
            return max(0, current - _inactive_file_bytes(CGROUP_ROOT)) // 1048576
        current = _positive_int(_read_text(CGROUP_ROOT / 'memory' / 'memory.usage_in_bytes'))
        if current is not None:
            return current // 1048576
    if os.name == 'nt':
        class Memory(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [(name, ctypes.c_ulonglong) for name in
                ('total', 'available', 'page_total', 'page_available', 'virtual_total', 'virtual_available', 'extended')]
        value = Memory(); value.length = ctypes.sizeof(value)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
            return (value.total - value.available) // 1048576
        return None
    fields = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines() if ':' in line}
    return (fields['MemTotal'] - fields['MemAvailable']) // 1024


def sample():
    global _previous, _previous_cgroup
    utilization, memory = None, None
    with _lock:
        usage = _cgroup_cpu_usage_usec()
        if usage is not None:
            current = (usage, _monotonic())
            if _previous_cgroup and _previous_cgroup[0] is not None:
                delta_usage = current[0] - _previous_cgroup[0]
                delta_time = current[1] - _previous_cgroup[1]
                if delta_usage >= 0 and delta_time > 0:
                    quota = _cpu_quota_cpus() or float(os.cpu_count() or 1)
                    value = 100 * (delta_usage / 1_000_000) / (delta_time * quota)
                    utilization = round(max(0.0, min(100.0, value)), 2)
            _previous_cgroup = current
            _previous = None
        else:
            _previous_cgroup = None
            try:
                current = counters()
                if current and _previous:
                    total, idle = current[0] - _previous[0], current[1] - _previous[1]
                    if total > 0 and 0 <= idle <= total:
                        utilization = round(100 * (total - idle) / total, 2)
                _previous = current
            except (OSError, ValueError, IndexError):
                _previous = None
        try:
            memory = used_memory()
        except (OSError, ValueError, KeyError):
            pass
    return utilization, memory
