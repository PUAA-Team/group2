import csv
import io
from pathlib import PurePosixPath
import tarfile
import warnings
import zipfile

from PIL import Image, UnidentifiedImageError

from ..config import DEFAULT_DATASET_SAMPLES
from ..errors import Problem
from .dataset_files import sample_limit_problem


# 归档结构和解压安全边界不随管理员配置的文本样本上限增加。
MAX_IMAGE_ARCHIVE_ENTRIES = DEFAULT_DATASET_SAMPLES + 20


def archive_entry_problem():
    return Problem(422, "ARCHIVE_ENTRY_LIMIT_EXCEEDED",
                   f"图像归档超过 {MAX_IMAGE_ARCHIVE_ENTRIES:,} 个条目上限，请拆分数据包。",
                   [{"limit": MAX_IMAGE_ARCHIVE_ENTRIES}])


def tar_to_zip(content):
    """校验 TAR 条目并转换为下游统一读取的 ZIP，不向磁盘解包。"""
    output = io.BytesIO()
    try:
        with tarfile.open(fileobj=io.BytesIO(content), mode='r:*') as source, zipfile.ZipFile(output, 'w') as target:
            names, total, count = set(), 0, 0
            for member in source:
                count += 1
                name, path = member.name, PurePosixPath(member.name)
                if count > MAX_IMAGE_ARCHIVE_ENTRIES:
                    raise archive_entry_problem()
                if (name in names or path.is_absolute() or
                        '..' in name.split('/') or '\\' in name or ':' in name or
                        not (member.isfile() or member.isdir())):
                    raise ValueError('压缩包路径或条目类型无效')
                names.add(name)
                if member.isdir():
                    continue
                total += member.size
                if member.size > 8 * 1024 * 1024 or total > 64 * 1024 * 1024:
                    raise ValueError('图片或解压大小超过限制')
                entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                target.writestr(entry, source.extractfile(member).read())
                if output.tell() > 10 * 1024 * 1024:
                    raise Problem(413, 'FILE_TOO_LARGE', '转换后的图像数据包超过 10 MiB 上限')
        return output.getvalue()
    except Problem:
        raise
    except (tarfile.TarError, ValueError, OSError, EOFError):
        raise Problem(422, 'INVALID_IMAGE_DATASET', '图像压缩包无效，请检查图片、labels.csv、路径和大小限制') from None


def validate_archive(archive):
    infos = archive.infolist()
    if len(infos) > MAX_IMAGE_ARCHIVE_ENTRIES:
        raise archive_entry_problem()
    names, total = set(), 0
    for item in infos:
        name, path = item.filename, PurePosixPath(item.filename)
        if name in names or path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name or (item.external_attr >> 16) & 0o170000 == 0o120000 or item.flag_bits & 1:
            raise ValueError("压缩包路径或加密无效")
        names.add(name)
        total += item.file_size
        if item.file_size > 8 * 1024 * 1024 or total > 64 * 1024 * 1024 or item.file_size > max(1024 * 1024, item.compress_size * 200):
            raise ValueError("图片或解压大小超过限制")
    return names


def image_rows(content, max_samples):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = validate_archive(archive)
            reader = csv.DictReader(io.StringIO(archive.read("labels.csv").decode("utf-8-sig")), strict=True)
            if reader.fieldnames != ["filename", "label"]:
                raise ValueError("labels.csv 需要 filename,label 两列")
            rows, seen = [], set()
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                for row in reader:
                    if len(rows) >= max_samples:
                        raise sample_limit_problem(max_samples)
                    if None in row or any(value is None for value in row.values()):
                        raise ValueError("标签行无效")
                    filename, label = row["filename"], row["label"].strip()
                    if filename in seen or filename not in names or PurePosixPath(filename).suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                        raise ValueError("图片引用无效或重复")
                    seen.add(filename)
                    with Image.open(io.BytesIO(archive.read(filename))) as image:
                        if image.format not in {"PNG", "JPEG"} or image.width * image.height > 4096 * 4096:
                            raise ValueError("图片格式或尺寸超限")
                        image.verify()
                    rows.append({"filename": filename, "label": label})
            if not rows:
                raise ValueError("没有图片样本")
            return rows
    except (ValueError, KeyError, zipfile.BadZipFile, UnicodeError, csv.Error, OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise Problem(422, "INVALID_IMAGE_DATASET", "图像数据包无效，请检查 labels.csv、图片和大小限制") from None
