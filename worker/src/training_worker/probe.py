import csv
import ctypes
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

# cgroup 挂载点：容器内 Worker 优先读这里，区分容器配额与宿主机总量。
CGROUP_ROOT = Path("/sys/fs/cgroup")
# cgroup v1 的 limit_in_bytes 不受限时是很大的哨兵值（2**63 附近），按不受限处理。
_UNLIMITED_BYTES = 1 << 60

RUNTIME_CODE = r'''
import importlib.util, importlib.metadata, json, platform, sys
out={'python_version':platform.python_version(),'torch_version':None,'cuda_version':None,'cuda_available':False,'trainers':[],'packages':{},'error':None}
try:
    import torch
    out['torch_version']=torch.__version__;out['cuda_version']=torch.version.cuda
    out['cuda_available']=torch.cuda.is_available()
    if out['cuda_available']:
        torch.ones(4,device='cuda').sum().item()
    for distribution,module in [('transformers','transformers'),('peft','peft'),('accelerate','accelerate'),('safetensors','safetensors'),('Pillow','PIL')]:
        if importlib.util.find_spec(module):
            out['packages'][distribution]=importlib.metadata.version(distribution)
    sys.path.insert(0,sys.argv[1])
    try:
        from training_worker.trainer_registry import supported_trainers
        from training_worker.executor import EXECUTION_CONTRACT_VERSION
        out['execution_contract_version']=EXECUTION_CONTRACT_VERSION
        out['trainers']=supported_trainers()
        try:
            from training_worker.inference_contract import prepare_request
            out['inference_contract_version']=1
        except ImportError:
            pass
    except ImportError:
        pass
except Exception:
    out['error']='runtime_probe_failed'
print(json.dumps(out))
'''


def machine_id():
    return hashlib.sha256(f"{platform.system()}|{platform.node()}|{uuid.getnode()}".encode()).hexdigest()


def _read_int(path):
    try:
        return int(Path(path).read_text(encoding="utf-8").strip().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _read_limit_bytes(path):
    """读 cgroup 内存上限（字节），"max" 或哨兵大值表示不受限，返回 None。"""
    try:
        text = Path(path).read_text(encoding="utf-8").strip().split()[0]
    except (OSError, ValueError, IndexError):
        return None
    if text == "max":
        return None
    try:
        value = int(text)
    except ValueError:
        return None
    return None if value >= _UNLIMITED_BYTES else value


def cgroup_memory(root=None):
    """返回 (容器内存上限 MiB, 容器已用内存 MiB)。

    优先读 cgroup v2（memory.max / memory.current），读不到再读 v1
    （memory.limit_in_bytes / memory.usage_in_bytes）；不受限或不在容器内时
    对应项为 None。
    """
    root = Path(CGROUP_ROOT if root is None else root)
    used = _read_int(Path(root) / "memory.current")
    if used is None:
        used = _read_int(Path(root) / "memory.usage_in_bytes")
    limit = _read_limit_bytes(Path(root) / "memory.max")
    if limit is None:
        limit = _read_limit_bytes(Path(root) / "memory.limit_in_bytes")
    if used is None and limit is None:
        return None, None
    return (limit // 1048576 if limit is not None else None,
            used // 1048576 if used is not None else None)


def cpu_quota(root=None):
    """返回 cgroup 配额折算的有效 CPU 核数，不受限或读不到返回 None。

    优先读 cgroup v2（cpu.max 的 "quota period"），再读 v1
    （cpu.cfs_quota_us / cpu.cfs_period_us）。
    """
    root = Path(CGROUP_ROOT if root is None else root)
    try:
        parts = Path(root, "cpu.max").read_text(encoding="utf-8").strip().split()
        if len(parts) == 2 and parts[0] != "max":
            return int(parts[0]) / int(parts[1])
    except (OSError, ValueError, IndexError):
        pass
    quota = _read_int(Path(root) / "cpu.cfs_quota_us")
    period = _read_int(Path(root) / "cpu.cfs_period_us")
    if quota is not None and quota > 0 and period:
        return quota / period
    return None


def memory_mb():
    try:
        if os.name == "nt":
            class Memory(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(name, ctypes.c_ulonglong) for name in ("total", "available", "page_total", "page_available", "virtual_total", "virtual_available", "extended")]
            value = Memory(); value.length = ctypes.sizeof(value)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
                return value.total // 1048576
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 1048576
    except (ValueError, OSError, AttributeError):
        return 0


def devices(fingerprint):
    from .system_metrics import sample
    utilization, used = sample()
    limit_mb, _ = cgroup_memory()
    result = [{"uuid": fingerprint, "kind": "cpu", "name": platform.processor() or "CPU", "memory_mb": memory_mb(),
               # memory_mb 是宿主机总量，memory_limit_mb 是容器配额（不受限为 None）。
               "memory_limit_mb": limit_mb, "utilization": utilization, "used_memory_mb": used, "driver": None}]
    errors = []
    executable = shutil.which("nvidia-smi")
    if not executable:
        return result, ["nvidia_smi_unavailable"]
    try:
        output = subprocess.run([executable, "--query-gpu=uuid,name,memory.total,utilization.gpu,memory.used,driver_version", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8, check=True)
        for row in csv.reader(output.stdout.splitlines()):
            if len(row) != 6:
                continue
            uid, name, total, utilization, used, driver = (part.strip() for part in row)
            number = lambda value: int(value) if value.isdigit() else None
            result.append({"uuid": uid, "kind": "cuda", "name": name, "memory_mb": number(total) or 0,
                           "utilization": number(utilization), "used_memory_mb": number(used), "driver": driver})
    except (OSError, subprocess.SubprocessError, ValueError):
        errors.append("nvidia_probe_failed")
    return result, errors


def full_probe(fingerprint, training_python, bundle):
    hardware, errors = devices(fingerprint)
    try:
        process = subprocess.run([training_python, "-B", "-c", RUNTIME_CODE, str(bundle)], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=60, check=True)
        runtime = json.loads(process.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        runtime = {"error": "training_python_unavailable"}
    limit_mb, used_mb = cgroup_memory()
    return {"hostname": platform.node() or "worker", "platform": platform.platform(), "cpu_count": os.cpu_count() or 1,
            "cpu_quota": cpu_quota(), "memory_mb": memory_mb(), "memory_limit_mb": limit_mb, "memory_used_mb": used_mb,
            "runtime": runtime, "devices": hardware, "errors": errors}
