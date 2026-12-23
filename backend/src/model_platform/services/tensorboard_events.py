"""TensorBoard 的标量、采样直方图，无需控制面安装训练依赖。"""
import math
from struct import pack

from ..database import aware
from ..errors import Problem

TAGS = {
    "loss": "loss/train", "val_loss": "loss/validation",
    "accuracy": "accuracy/train", "val_accuracy": "accuracy/validation",
    "mean_iou": "iou/mean_train", "val_mean_iou": "iou/mean_validation",
    "foreground_iou": "iou/foreground_train", "val_foreground_iou": "iou/foreground_validation",
    "foreground_dice": "dice/foreground_train", "val_foreground_dice": "dice/foreground_validation",
    "learning_rate": "optimizer/learning_rate", "samples_per_second": "speed/samples_per_second",
    "elapsed_seconds": "time/elapsed_seconds", "cpu_percent": "host/cpu_percent",
    "ram_percent": "host/ram_percent", "gpu_percent": "device/gpu_percent",
    "vram_percent": "device/vram_percent",
    "gradient_norm": "optimizer/gradient_norm_before_clip",
    "val_perplexity": "loss/validation_perplexity",
    "val_response_tokens": "samples/validation_response_tokens",
}


def _varint(value):
    encoded = bytearray()
    while value >= 128:
        encoded.append(value & 127 | 128)
        value >>= 7
    encoded.append(value)
    return bytes(encoded)


def _field(key, data):
    return bytes([key]) + _varint(len(data)) + data


def _crc_entry(n):
    for _ in range(8):
        n = (n >> 1) ^ (0x82F63B78 if n & 1 else 0)
    return n


_CRC32C = tuple(_crc_entry(i) for i in range(256))


def _checked(data):
    crc = 0xFFFFFFFF
    for byte in data:
        crc = _CRC32C[(crc ^ byte) & 255] ^ (crc >> 8)
    crc ^= 0xFFFFFFFF
    masked = ((crc >> 15) | (crc << 17)) + 0xA282EAD8
    return data + pack("<I", masked & 0xFFFFFFFF)


def _record(message):
    # TFRecord 的长度与正文分别附带 masked CRC32C。
    return _checked(pack("<Q", len(message))) + _checked(message)


def _histograms(point):
    raw = bytearray()
    for item in point["tensors"]:
        # HistogramProto: double fields 1–5 and packed double arrays 6–7.
        stats = bytes()
        for i, key in enumerate(("min", "max", "samples", "sum", "sum_squares"), 1):
            stats += bytes((i << 3 | 1,)) + pack("<d", item[key])
        for tag, key in ((0x32, "edges"), (0x3A, "counts")):
            stats += _field(tag, b"".join(pack("<d", number) for number in item[key]))
        name = f"parameters/{item['kind']}/{item['name']}"
        raw += _field(0x0A, _field(0x0A, name.encode()) + _field(0x2A, stats))
    return raw


def encode_events(events, result):
    records = []
    for event in events:
        point = event.payload
        step = next((point.get(k) for k in ("step", "epoch")
                     if type(point.get(k)) is int and 0 <= point[k] < 2**63), None)
        if step is None:
            continue
        if getattr(event, "type", "metric") == "distribution":
            summary = _histograms(point)
        else:
            summary = bytearray()
            for key, tag in TAGS.items():
                value = point.get(key)
                if type(value) not in (int, float) or not (abs(value) <= 3.40282346e38 and math.isfinite(value)):
                    continue
                if key.startswith("val_") and (
                        result.get("validation_samples") == 0 or point.get("validation_samples") == 0):
                    continue
                # Summary.value = 1, Value.tag = 1, Value.simple_value = 2.
                summary += _field(0x0A, _field(0x0A, tag.encode()) + b"\x15" + pack("<f", value))
        if not summary:
            continue
        wall_time = b"\x09" + pack("<d", aware(event.created_at).timestamp())
        if not records:
            records.append(_record(wall_time + _field(0x1A, b"brain.Event:2")))
        records.append(_record(wall_time + b"\x10" + _varint(step) + _field(0x2A, bytes(summary))))
    if not records:
        raise Problem(409, "NO_METRICS", "当前训练还没有可导出的指标")
    return b"".join(records)
