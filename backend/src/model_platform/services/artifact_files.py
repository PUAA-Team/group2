import hashlib
import io
import json
import struct
import zipfile
import zlib

from ..errors import Problem

MAX_ARTIFACT = 64 * 1024 * 1024


# 本平台训练器使用的常见张量类型。其他编码仍由 Worker 加载时校验。
_ELEMENT_BYTES = {"BOOL": 1, "I8": 1, "U8": 1, "I16": 2, "U16": 2, "F16": 2, "BF16": 2,
                  "I32": 4, "U32": 4, "F32": 4, "I64": 8, "U64": 8, "F64": 8}


def validate_tensor_layout(header, data_size):
    """只核对声明的字节区间，不在控制端加载模型。"""
    if not isinstance(header, dict):
        raise ValueError("tensor header")
    spans = []
    for name, tensor in header.items():
        if name == "__metadata__":
            if not isinstance(tensor, dict) or not all(isinstance(v, str) for v in tensor.values()):
                raise ValueError("tensor metadata")
            continue
        if not isinstance(tensor, dict) or not isinstance(tensor.get("dtype"), str):
            raise ValueError("tensor descriptor")
        shape = tensor.get("shape")
        if not isinstance(shape, list) or any(type(d) is not int or d < 0 for d in shape):
            raise ValueError("tensor shape")
        offsets = tensor.get("data_offsets")
        if not isinstance(offsets, list) or len(offsets) != 2 or not all(type(x) is int for x in offsets):
            raise ValueError("tensor offsets")
        start, end = offsets
        if not 0 <= start <= end <= data_size:
            raise ValueError("tensor bounds")
        width = _ELEMENT_BYTES.get(tensor["dtype"])
        if width is not None:
            expected = 0 if 0 in shape else width
            for dimension in shape:
                expected *= dimension
                if expected > data_size:
                    raise ValueError("tensor size")
            if end - start != expected:
                raise ValueError("tensor length")
        spans.append((start, end))
    cursor = 0
    for start, end in sorted(spans):
        if start != cursor:
            raise ValueError("tensor gap or overlap")
        cursor = end
    if not spans or cursor != data_size:
        raise ValueError("tensor length")


def validate_artifact(content, trainer_id):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            allowed = {"manifest.json", "weights.safetensors", "adapter_config.json", "adapter_model.safetensors"}
            if not infos or len(infos) > 4 or len({i.filename for i in infos}) != len(infos) or any(i.filename not in allowed or i.file_size > MAX_ARTIFACT for i in infos) or sum(i.file_size for i in infos) > MAX_ARTIFACT:
                raise ValueError("entries")
            manifest = json.loads(archive.read("manifest.json"))
            if not isinstance(manifest, dict) or manifest.get("trainer_id") != trainer_id or manifest.get("format_version") != 1:
                raise ValueError("manifest")
            required = {"adapter_config.json", "adapter_model.safetensors"} if trainer_id == "qwen-lora-v1" else {"weights.safetensors"}
            if not required.issubset(archive.namelist()):
                raise ValueError("weights")
            # 控制端只检查有界文件结构，模型张量由隔离的 Worker 加载。
            for name in required:
                raw = archive.read(name)
                if name.endswith(".json"):
                    config = json.loads(raw)
                    if not isinstance(config, dict) or config.get("peft_type") != "LORA" or config.get("auto_mapping") or config.get("r", 0) not in {4, 8, 16}:
                        raise ValueError("adapter config")
                else:
                    if len(raw) < 8:
                        raise ValueError("tensor")
                    length = struct.unpack("<Q", raw[:8])[0]
                    if length > min(1024 * 1024, len(raw) - 8):
                        raise ValueError("tensor header")
                    header = json.loads(raw[8:8 + length])
                    validate_tensor_layout(header, len(raw) - 8 - length)
            return hashlib.sha256(content).hexdigest()
    except (ValueError, KeyError, TypeError, zipfile.BadZipFile, struct.error, RuntimeError, EOFError, RecursionError, zlib.error):
        raise Problem(422, "INVALID_ARTIFACT", "模型产物不符合安全格式") from None
