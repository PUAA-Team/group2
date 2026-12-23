import importlib.util

from .pretrained import SMOLLM2


def supported_trainers():
    if not all(importlib.util.find_spec(name) for name in ("torch", "safetensors", "numpy")):
        return []
    result = ["text-classifier-v1", "text-cnn-v1"]
    if importlib.util.find_spec("PIL"):
        result.extend(["image-classifier-v1", "image-depthwise-v1", "image-unet-v1"])
    if all(importlib.util.find_spec(name) for name in ("transformers", "peft", "accelerate")):
        result.append("qwen-lora-v1")
        if SMOLLM2.ready():
            result.append(SMOLLM2.trainer)
    return result
