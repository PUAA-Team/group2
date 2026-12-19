import csv
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from .system_metrics import (
    effective_cpu_count, host_cpu_count, host_memory_mb, isolation_kind,
    memory_limit_mb, metrics_source, sample,
)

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


def host_identity():
    if os.name != "nt":
        try:
            boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
            if boot_id:
                return hashlib.sha256(("boot:" + boot_id).encode()).hexdigest()
        except OSError:
            pass
    return machine_id()


def memory_mb():
    return memory_limit_mb()


def devices(fingerprint):
    utilization, used = sample()
    result = [{"uuid": fingerprint, "kind": "cpu", "name": platform.processor() or "CPU", "memory_mb": memory_mb(), "utilization": utilization, "used_memory_mb": used, "driver": None}]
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
    return {"hostname": platform.node() or "worker", "platform": platform.platform(), "cpu_count": effective_cpu_count(),
            "memory_mb": memory_mb(), "host_id": host_identity(), "isolation": isolation_kind(),
            "metrics_source": metrics_source(), "host_cpu_count": host_cpu_count(), "host_memory_mb": host_memory_mb(),
            "runtime": runtime, "devices": hardware, "errors": errors}
