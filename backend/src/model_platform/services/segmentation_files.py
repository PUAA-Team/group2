"""Paired image/mask archives; never unpack a user archive to the filesystem."""
import csv
import hashlib
import io
from pathlib import PurePosixPath
import warnings
import zipfile

from PIL import Image, UnidentifiedImageError

from ..errors import Problem
from .dataset_files import sample_limit_problem
from .image_files import validate_archive

MAX_PAIRS = 800
MAX_PIXELS = 2048 * 2048


def segmentation_rows(content, max_samples):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive, warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            names = validate_archive(archive)
            lines = io.StringIO(archive.read("pairs.csv").decode("utf-8-sig"), newline="")
            reader = csv.DictReader(lines, strict=True)
            if reader.fieldnames != ["filename", "mask"]:
                raise ValueError("pairs.csv 表头必须为 filename,mask")
            rows, seen, pixels = [], set(), 0
            for row in reader:
                if len(rows) >= min(MAX_PAIRS, max_samples):
                    raise sample_limit_problem(min(MAX_PAIRS, max_samples))
                image_name, mask_name = row["filename"], row["mask"]
                if (None in row or not image_name or not mask_name or image_name == mask_name or
                        not {image_name, mask_name} <= names or {image_name, mask_name} & seen or
                        PurePosixPath(image_name).suffix.lower() not in {".jpg", ".jpeg", ".png"} or
                        PurePosixPath(mask_name).suffix.lower() != ".png"):
                    raise ValueError("图片与掩码路径缺失、重复或格式错误")
                image_bytes = archive.read(image_name)
                with Image.open(io.BytesIO(image_bytes)) as image:
                    size = image.size
                    if image.format not in {"JPEG", "PNG"} or size[0] * size[1] > MAX_PIXELS or min(size) < 16:
                        raise ValueError("图像格式或尺寸不符合要求")
                    pixels += size[0] * size[1]
                    if pixels > 80_000_000:
                        raise ValueError("图片和掩码总像素超出安全上限，请分包或缩小分辨率")
                    image.verify()
                with Image.open(io.BytesIO(archive.read(mask_name))) as mask:
                    if (mask.format != "PNG" or mask.size != size or mask.mode not in {"L", "P"} or
                            mask.info.get("transparency") is not None):
                        raise ValueError("掩码须为与原图同尺寸的无透明度索引/灰度 PNG")
                    # Histograms preserve palette indices rather than interpreting RGB colors.
                    hist = mask.histogram()
                    if not (hist[0] + hist[1]) or sum(hist[2:255]):
                        raise ValueError("掩码只允许 0 背景、1 前景及 255 忽略，不能全忽略")
                seen.update((image_name, mask_name))
                rows.append({**row, "image_sha256": hashlib.sha256(image_bytes).hexdigest(),
                             "width": size[0], "height": size[1]})
            if not rows:
                raise ValueError("没有有效配对")
            if len({row["image_sha256"] for row in rows}) != len(rows):
                raise ValueError("数据包有内容相同的重复图片")
            return rows
    except (ValueError, KeyError, zipfile.BadZipFile, OSError, UnicodeError, csv.Error,
            UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        hint = str(error) if type(error) is ValueError else "检查 pairs.csv、图片和 PNG 掩码"
        raise Problem(422, "INVALID_SEGMENTATION_DATASET", f"图像分割数据包无效：{hint}") from None


def sample_png(content, filename, *, mask=False):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        with Image.open(io.BytesIO(archive.read(filename))) as image:
            if mask:
                # The preview uses white foreground and gray ignore; training keeps indices.
                image = image.point(lambda value: 255 if value == 1 else 128 if value == 255 else 0)
                if image.mode == "P":
                    image.putpalette([value for index in range(256) for value in (index,) * 3])
                image = image.convert("L")
            else:
                image = image.convert("RGB")
            image.thumbnail((640, 640), Image.Resampling.NEAREST if mask else Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
