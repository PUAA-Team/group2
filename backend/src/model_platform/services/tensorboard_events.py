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
    "val_macro_precision": "precision/macro_validation", "val_macro_recall": "recall/macro_validation",
    "val_macro_f1": "f1/macro_validation", "training_samples": "samples/training",
    "validation_samples": "samples/validation", "epoch_duration_seconds": "time/epoch_seconds",
    "optimizer_steps_per_second": "speed/optimizer_steps_per_second",
    "ram_used_mb": "host/ram_used_mb", "ram_total_mb": "host/ram_total_mb",
    "vram_used_mb": "device/vram_used_mb", "vram_total_mb": "device/vram_total_mb",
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


def encode_events(events, result, *, include_header=True, allow_empty=False):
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
        if not records and include_header:
            records.append(_record(wall_time + _field(0x1A, b"brain.Event:2")))
        records.append(_record(wall_time + b"\x10" + _varint(step) + _field(0x2A, bytes(summary))))
    if not records and not allow_empty:
        raise Problem(409, "NO_METRICS", "当前训练还没有可导出的指标")
    return b"".join(records)


def encode_run_hparams(job, first_event):
    """Official HParams metadata, only immutable submitted numeric configuration."""
    snapshot = job.snapshot or {}
    config = snapshot.get("config") or {}
    fields = ["epochs", "batch_size", "learning_rate", "validation_ratio", "seed"]
    if snapshot.get("task_type") == "llm_sft":
        fields.extend(["max_length", "lora_rank"])
    parameters = {key: config[key] for key in fields if type(config.get(key)) in (int, float)
                  and math.isfinite(config[key])}
    if not parameters:
        return b""
    # Official native TensorBoard summaries; never import/write TensorFlow.
    from tensorboard.compat.proto.event_pb2 import Event
    from tensorboard.plugins.hparams import summary_v2 as hp

    wall = aware(first_event.created_at).timestamp()
    definitions = [hp.HParam(key, hp.Discrete([value])) for key, value in parameters.items()]
    # Declare only metrics observed in this real event. Later metrics remain
    # visible in Scalars/Time Series independent of HParams experiment metadata.
    metrics = [hp.Metric(tag) for key, tag in TAGS.items()
               if type(first_event.payload.get(key)) in (int, float)
               and math.isfinite(first_event.payload[key])
               and not (key.startswith("val_") and (
                   (job.result or {}).get("validation_samples") == 0
                   or first_event.payload.get("validation_samples") == 0))]
    messages = [
        Event(wall_time=wall, file_version="brain.Event:2"),
        Event(wall_time=wall, step=0, summary=hp.hparams_config_pb(
            definitions, metrics, time_created_secs=wall)),
        Event(wall_time=wall, step=0, summary=hp.hparams_pb(
            parameters, trial_id="training", start_time_secs=wall)),
    ]
    return b"".join(_record(message.SerializeToString()) for message in messages)


def encode_run_end(status, finished_at, step):
    """Native HParams session status from the actual execution receipt."""
    from tensorboard.compat.proto.event_pb2 import Event
    from tensorboard.compat.proto.summary_pb2 import Summary
    from tensorboard.plugins.hparams import api_pb2, metadata, plugin_data_pb2

    end = aware(finished_at).timestamp()
    outcome = {"succeeded": api_pb2.STATUS_SUCCESS, "failed": api_pb2.STATUS_FAILURE}.get(
        status, api_pb2.STATUS_UNKNOWN)
    data = plugin_data_pb2.HParamsPluginData(session_end_info=plugin_data_pb2.SessionEndInfo(
        status=outcome, end_time_secs=end))
    summary = Summary()
    summary.value.add(tag=metadata.SESSION_END_INFO_TAG,
                      metadata=metadata.create_summary_metadata(data), tensor=metadata.NULL_TENSOR)
    return _record(Event(wall_time=end, step=step, summary=summary).SerializeToString())


def _aggregate_matrix(result, task_type):
    """Return only a verified aggregate count matrix, never original samples."""
    matrix = result.get("confusion_matrix")
    if not isinstance(matrix, list) or not 1 <= len(matrix) <= 32:
        return None
    n = len(matrix)
    if not isinstance(result.get("labels"), list) or len(result["labels"]) != n:
        return None
    if any(not isinstance(row, list) or len(row) != n or
           any(type(value) is not int or not 0 <= value <= 2**31 - 1 for value in row)
           for row in matrix):
        return None
    expected = result.get("valid_pixels" if task_type == "image_segmentation" else "validation_samples")
    if type(expected) is not int or expected <= 0 or sum(map(sum, matrix)) != expected:
        return None
    if task_type == "image_segmentation" and n != 2:
        return None
    return matrix


def _matrix_png(matrix, task_type):
    """Bounded generated image from numeric counts only. No data images/labels."""
    import io
    from PIL import Image, ImageDraw

    n = len(matrix)
    cell, margin, top = max(26, min(120, 720 // n)), 64, 58
    size = n * cell
    image = Image.new("RGB", (margin + size + 12, top + size + 12), "#ffffff")
    draw = ImageDraw.Draw(image)
    draw.text((8, 8), "Final validation confusion matrix", fill="#1f2937")
    draw.text((margin, 27), "Predicted (columns)  /  Actual (rows)", fill="#4b5563")
    peak = max(max(row) for row in matrix)
    labels = ["BG", "FG"] if task_type == "image_segmentation" else [f"C{i}" for i in range(n)]
    for i, label in enumerate(labels):
        draw.text((margin + i * cell + cell // 2, top - 9), label, fill="#1f2937", anchor="mm")
        draw.text((margin - 18, top + i * cell + cell // 2), label, fill="#1f2937", anchor="mm")
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            intensity = value / max(1, peak)
            color = tuple(round(246 - (246 - c) * intensity) for c in (38, 82, 156))
            x, y = margin + j * cell, top + i * cell
            draw.rectangle((x, y, x + cell - 1, y + cell - 1), fill=color, outline="#ffffff")
            # Large-class grids still show a valid heatmap; use compact
            # annotated counts if an exact number doesn't fit in the cell.
            label = str(value) if len(str(value)) * 7 < cell else f"{value/1000:.0f}k"
            draw.text((x + cell // 2, y + cell // 2), label,
                      fill="#ffffff" if intensity > .6 else "#111827", anchor="mm")
    raw = io.BytesIO()
    image.save(raw, format="PNG", optimize=True)
    return raw.getvalue(), image.width, image.height


def last_observed_step(events):
    return max((next((row.payload[key] for key in ("step", "epoch")
                      if type(row.payload.get(key)) is int and 0 <= row.payload[key] < 2**63), 0)
                for row in events), default=0)


def encode_final_result(job, finished_at, step, *, include_header=False):
    """Native final-result scalars/Images from the actual successful job receipt."""
    if job.status != "succeeded" or job.kind != "train" or job.mock or finished_at is None:
        return b""
    from tensorboard.compat.proto.event_pb2 import Event
    from tensorboard.compat.proto.summary_pb2 import Summary

    result, task = job.result or {}, (job.snapshot or {}).get("task_type")
    summary = Summary()
    counts = {"training_samples": "final/samples/training", "validation_samples": "final/samples/validation"}
    if task == "image_segmentation":
        counts["valid_pixels"] = "final/validation/valid_pixels"
    elif task == "llm_sft":
        counts["response_tokens"] = "final/validation/response_tokens"
    for key, tag in counts.items():
        value = result.get(key)
        if type(value) is int and 0 <= value < 2**53:
            summary.value.add(tag=tag, simple_value=value)
    valid = type(result.get("validation_samples")) is int and result["validation_samples"] > 0
    if valid:
        bounded = {
            "text_classification": ("accuracy", "macro_precision", "macro_recall", "macro_f1"),
            "image_classification": ("accuracy", "macro_precision", "macro_recall", "macro_f1"),
            "image_segmentation": ("mean_iou", "foreground_iou", "foreground_dice"),
        }.get(task, ())
        for key in (*bounded, "validation_loss", *(("perplexity",) if task == "llm_sft" else ())):
            value = result.get(key)
            if (type(value) in (int, float) and 0 <= value <= (1 if key in bounded else 3.40282346e38)
                    and math.isfinite(value)):
                summary.value.add(tag="final/validation/" + key, simple_value=value)
        if task in {"text_classification", "image_classification", "image_segmentation"}:
            matrix = _aggregate_matrix(result, task)
            if matrix is not None:
                payload, width, height = _matrix_png(matrix, task)
                summary.value.add(tag="final/validation/confusion_matrix", image=Summary.Image(
                    encoded_image_string=payload, width=width, height=height, colorspace=3))
    if not summary.value:
        return b""
    wall = aware(finished_at).timestamp()
    header = _record(Event(wall_time=wall, file_version="brain.Event:2").SerializeToString()) if include_header else b""
    return header + _record(Event(wall_time=wall, step=step, summary=summary).SerializeToString())
