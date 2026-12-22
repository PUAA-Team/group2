import csv
import hashlib
import io
import json
from pathlib import Path

from ..errors import Problem


class InvalidCsvRow(ValueError):
    """CSV 行有明确的可修复错误。"""


def upload_limit_text(limit):
    if limit >= 1048576 and limit % 1048576 == 0:
        return f"{limit // 1048576} MiB"
    if limit >= 1024 and limit % 1024 == 0:
        return f"{limit // 1024} KiB"
    return f"{limit} 字节"


def sample_limit_problem(limit, observed=None, *, exact=False):
    count = limit + 1 if observed is None else observed
    count_text = f"{count:,} 条" if exact else f"至少 {count:,} 条"
    return Problem(422, "SAMPLE_LIMIT_EXCEEDED",
                   f"样本数超限：当前上限 {limit:,} 条，已检测到{count_text}。请拆分文件或请管理员提高单版本样本上限。",
                   [{"limit": limit, "observed_samples": count, "count_exact": exact}])


def validate_filename(filename):
    if not filename or len(filename) > 200 or any(char in filename for char in ("/", "\\", "\x00")) or filename in {".", ".."}:
        raise Problem(422, "VALIDATION_ERROR", "文件名不能包含目录或非法字符")


def parse_samples(content: bytes, task_type: str, filename: str, max_samples: int):
    validate_filename(filename)
    suffix = Path(filename).suffix.lower()
    expected = {"text_classification": ".csv", "text_multilabel": ".csv", "llm_sft": ".jsonl", "image_classification": ".zip", "image_segmentation": ".zip"}.get(task_type)
    if expected is None or expected != suffix:
        names = {'.csv': 'CSV', '.jsonl': 'JSONL', '.zip': 'ZIP'}
        raise Problem(415, "UNSUPPORTED_FORMAT", f"当前任务请上传 {names.get(expected, '受支持格式')} 文件")
    if task_type == "image_segmentation":
        from .segmentation_files import segmentation_rows
        rows = segmentation_rows(content, max_samples)
        return rows, {"format": "zip", "size_bytes": len(content), "sample_count": len(rows),
                      "sha256": hashlib.sha256(content).hexdigest(), "status": "available"}
    if suffix == ".zip":
        from .image_files import image_rows
        rows = image_rows(content, max_samples)
        return rows, {"format": "zip", "size_bytes": len(content), "sample_count": len(rows),
                      "sha256": hashlib.sha256(content).hexdigest(), "status": "available" if all(row["label"] for row in rows) else "needs_annotation"}
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Problem(422, "VALIDATION_ERROR", "文件必须使用 UTF-8 编码") from None
    try:
        if task_type == "text_multilabel":
            rows = _multilabel_rows(text, max_samples)
        elif suffix == ".csv":
            rows = _csv_rows(text, max_samples)
        else:
            rows = _jsonl_rows(text, max_samples)
    except InvalidCsvRow as error:
        raise Problem(422, "VALIDATION_ERROR", str(error)) from None
    except (csv.Error, json.JSONDecodeError, ValueError, RecursionError):
        raise Problem(422, "VALIDATION_ERROR", "文件内容或字段不符合模板") from None
    if not rows:
        raise Problem(422, "VALIDATION_ERROR", "文件没有有效样本")
    if task_type == "text_multilabel":
        status = "annotated" if all(row["labels"] for row in rows) else "needs_annotation"
    else:
        status = "needs_annotation" if suffix == ".csv" and any(not row["label"] for row in rows) else "available"
    return rows, {"format": suffix[1:], "size_bytes": len(content), "sample_count": len(rows),
                  "sha256": hashlib.sha256(content).hexdigest(), "status": status}


def _csv_rows(text, max_samples):
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if not reader.fieldnames or len(reader.fieldnames) != 2 or set(reader.fieldnames) != {"text", "label"}:
        raise InvalidCsvRow("CSV 表头应为 text,label；无标签样本可保留 label 列并留空单元格")
    rows = []
    for row in reader:
        if len(rows) >= max_samples:
            raise sample_limit_problem(max_samples)
        if None in row or any(value is None for value in row.values()):
            raise InvalidCsvRow(f"第 {reader.line_num} 行列数与表头不一致")
        if not row["text"].strip():
            raise InvalidCsvRow(f"第 {reader.line_num} 行文本不能为空")
        rows.append({"text": row["text"], "label": row["label"].strip()})
    return rows


def _multilabel_rows(text, max_samples):
    from .multilabel import validate_rows

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if not reader.fieldnames or len(reader.fieldnames) != 2 or set(reader.fieldnames) != {"text", "labels"}:
        raise Problem(422, "INVALID_LABELS", "多标签 CSV 表头应为 text,labels；多个标签用 | 分隔，未标注时留空 labels")
    rows = []
    for row in reader:
        if len(rows) >= max_samples:
            raise sample_limit_problem(max_samples)
        if None in row or any(value is None for value in row.values()) or not row["text"].strip():
            raise Problem(422, "INVALID_LABELS", f"第 {reader.line_num} 行文本为空或列数不正确")
        rows.append({"text": row["text"], "labels": row["labels"]})
    return validate_rows(rows)


def _jsonl_rows(text, max_samples):
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if len(rows) >= max_samples:
            raise sample_limit_problem(max_samples)
        row = json.loads(line)
        if not isinstance(row, dict) or set(row) - {"instruction", "input", "output"}:
            raise ValueError("fields")
        if any(not isinstance(row.get(key), str) or not row[key].strip() for key in ("instruction", "output")):
            raise ValueError("required")
        if not isinstance(row.get("input", ""), str):
            raise ValueError("input")
        rows.append({"instruction": row["instruction"], "input": row.get("input", ""), "output": row["output"]})
    return rows


def controlled_path(settings, storage_key):
    root = settings.storage_dir.resolve()
    target = (root / storage_key).resolve()
    if not target.is_relative_to(root) or target == root:
        raise Problem(409, "CONFLICT", "存储引用无效")
    return target
