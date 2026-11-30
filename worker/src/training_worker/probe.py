import csv
import ctypes
import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

# cgroup 挂载点：容器内 Worker 优先读这里，区分容器配额与宿主机总量。
CGROUP_ROOT = Path("/sys/fs/cgroup")
# cgroup v1 的 limit_in_bytes 不受限时是很大的哨兵值（2**63 附近），按不受限处理。
_UNLIMITED_BYTES = 1 << 60

RUNTIME_CODE = r'''
import importlib.util, importlib.metadata, json, os, platform, sys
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
except Exception:
    # mock 模式不装 torch 是预期情况，不记为探针失败；真机缺 torch 仍记失败。
    if os.environ.get("MT_WORKER_MOCK_GPU") != "1":
        out['error']='runtime_probe_failed'
# 训练器清单与 torch 探针解耦：无 torch 的机器（mock 节点）也要上报清单，
# 否则后端 runtime_fits 永远不命中，节点领不到任务（42-4 发现）。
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
print(json.dumps(out))
'''


# Mock GPU 开关：MT_WORKER_MOCK_GPU=1 时，在无 GPU 的机器上返回一组虚构 GPU 设备，
# 供 21-1 平台侧联调用 mock Worker 先行联调；型号带 mock 前缀，上报里可识别。
# 真机上有真实 GPU 时 mock 不生效；开关收口见 42-5（worker/.env.example、启动日志标记）。
MOCK_GPU_ENV = "MT_WORKER_MOCK_GPU"
MOCK_GPU_NAME = "mock GeForce RTX 4090"
MOCK_GPU_UUID = "mock-gpu-0000"
MOCK_GPU_MEMORY_MB = 24576
# mock 设备指标波动区间（46-4）：温度 38–55°C、利用率 3–25%、显存已用
# 512–4096 MiB，均在合理区间，不触发任何阈值告警；固定值已改为随时间波动。
MOCK_GPU_TEMPERATURE_RANGE_C = (38, 55)
MOCK_GPU_UTILIZATION_RANGE = (3, 25)
MOCK_GPU_USED_MEMORY_RANGE_MB = (512, 4096)
MOCK_GPU_DRIVER = "mock-550.54"
# mock 设备指标平滑负载曲线（49-2，46-4 残留）：三路指标各取一组正弦叠加
# （慢周期定基线漂移、快周期给小幅起伏），周期与相位各不相同，避免三路同步
# 波动；权重 0.7 慢周期 + 0.3 快周期，归一化后映射到 46-4 的区间内。
# 元组为（慢周期秒，慢相位，快周期秒，快相位）。
_MOCK_CURVE_PERIODS = {
    "temperature_c": (600, 0.0, 97, 1.3),
    "utilization": (420, 2.1, 61, 0.4),
    "used_memory_mb": (900, 4.2, 131, 2.6),
}


def _mock_smooth_value(low, high, second, slow_period, slow_phase, fast_period, fast_phase):
    """正弦叠加平滑值：0.7 慢周期 + 0.3 快周期，归一化到 [-1, 1] 后映射到
    [low, high] 并取整；同一秒返回值一致，相邻秒变化平滑（斜率受周期与
    权重限制，不会秒级跳变）。"""
    mix = (0.7 * math.sin(2 * math.pi * second / slow_period + slow_phase)
           + 0.3 * math.sin(2 * math.pi * second / fast_period + fast_phase))
    return low + round((mix + 1) / 2 * (high - low))


def mock_gpu_enabled():
    """mock GPU 开关是否打开（仅环境变量 MT_WORKER_MOCK_GPU=1）。"""
    return os.environ.get(MOCK_GPU_ENV) == "1"


def _mock_fluctuation(now=None):
    """按探针调用时刻算 mock 设备指标的平滑负载曲线（49-2，46-4 残留）。

    三路指标各取一组正弦叠加（慢周期定基线漂移、快周期给小幅起伏，周期与
    相位各不相同）：同一秒内多次调用返回值一致，随时间连续变化、相邻秒
    变化平滑，不再像 46-4 的逐秒哈希那样秒级跳变；仍落在 46-4 的区间内
    （温度 38–55°C、利用率 3–25%、显存已用 512–4096 MiB）。
    返回 (temperature_c, utilization, used_memory_mb)。
    """
    second = int(now if now is not None else time.time())
    return (
        _mock_smooth_value(*MOCK_GPU_TEMPERATURE_RANGE_C, second, *_MOCK_CURVE_PERIODS["temperature_c"]),
        _mock_smooth_value(*MOCK_GPU_UTILIZATION_RANGE, second, *_MOCK_CURVE_PERIODS["utilization"]),
        _mock_smooth_value(*MOCK_GPU_USED_MEMORY_RANGE_MB, second, *_MOCK_CURVE_PERIODS["used_memory_mb"]),
    )


def _mock_cuda_device(now=None):
    """一组虚构 GPU 设备：型号、显存总量/用量、利用率、温度齐全，型号带 mock 前缀。

    温度/利用率/显存用量按调用时刻走平滑负载曲线（49-2，正弦叠加），同一秒内
    多次调用返回值一致；显存总量与驱动仍为固定值。
    """
    temperature_c, utilization, used_memory_mb = _mock_fluctuation(now)
    return {"uuid": MOCK_GPU_UUID, "kind": "cuda", "name": MOCK_GPU_NAME, "memory_mb": MOCK_GPU_MEMORY_MB,
            "utilization": utilization, "used_memory_mb": used_memory_mb,
            "temperature_c": temperature_c, "driver": MOCK_GPU_DRIVER}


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
        errors.append("nvidia_smi_unavailable")
    else:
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
    # 无真实 GPU 且 mock 开关打开时补一块虚构 GPU：mock 设备已补位，不再报无 GPU。
    if not any(device["kind"] == "cuda" for device in result) and mock_gpu_enabled():
        result.append(_mock_cuda_device())
        errors = []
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
