import importlib.util

from .probe import mock_gpu_enabled

# mock Worker 模拟的训练器：mock 开关打开时上报这三个（与 42-1 的 mock GPU 同一开关，
# MT_WORKER_MOCK_GPU=1；mock 训练器模拟真实训练，结果里标 mock，调度器可据此派发
# 真实训练任务给 mock 节点；cuda 作业仍受 device_fits 的 cuda_available 门禁，
# 实际只认领 CPU 作业，qwen 的 cuda 分发口径见 42-4）。
MOCK_TRAINERS = ["text-classifier-v1", "image-classifier-v1", "qwen-lora-v1"]


def supported_trainers():
    if mock_gpu_enabled():
        return list(MOCK_TRAINERS)
    if not all(importlib.util.find_spec(name) for name in ("torch", "safetensors", "numpy")):
        return []
    result = ["text-classifier-v1"]
    if importlib.util.find_spec("PIL"):
        result.append("image-classifier-v1")
    if all(importlib.util.find_spec(name) for name in ("transformers", "peft", "accelerate")):
        result.append("qwen-lora-v1")
    return result
