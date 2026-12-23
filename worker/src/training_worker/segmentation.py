"""Small binary U-Net; the mask is a pixel class, not an image label."""
import base64
import csv
import io
import json
import math
import zipfile

import numpy as np
import torch
from PIL import Image
from safetensors.torch import load, save
from torch import nn

from .epoch_metrics import EpochMetrics
from .parameter_metrics import monitored_parameters, sample_parameters
from .training_data import split_rows

SIDE = 128
LABELS = ["背景", "前景"]


def conv(in_channels, out_channels):
    return nn.Sequential(nn.Conv2d(in_channels, out_channels, 3, padding=1), nn.ReLU(),
                         nn.Conv2d(out_channels, out_channels, 3, padding=1), nn.ReLU())


class SmallUNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.enc1, self.enc2, self.bottleneck = conv(3, 8), conv(8, 16), conv(16, 32)
        self.up2, self.up1 = nn.ConvTranspose2d(32, 16, 2, 2), nn.ConvTranspose2d(16, 8, 2, 2)
        self.dec2, self.dec1 = conv(32, 16), conv(16, 8)
        self.pool, self.output = nn.MaxPool2d(2), nn.Conv2d(8, 2, 1)

    def forward(self, x):
        first = self.enc1(x)
        second = self.enc2(self.pool(first))
        deep = self.bottleneck(self.pool(second))
        x = self.dec2(torch.cat((self.up2(deep), second), 1))
        return self.output(self.dec1(torch.cat((self.up1(x), first), 1)))


def image_tensor(raw):
    with Image.open(io.BytesIO(raw)) as image:
        if image.format not in {"PNG", "JPEG"} or image.width * image.height > 2048 * 2048:
            raise ValueError("图片格式或尺寸超限")
        picture = image.convert("RGB").resize((SIDE, SIDE), Image.Resampling.BILINEAR)
        return torch.from_numpy(np.array(picture)).permute(2, 0, 1).float() / 255


def paired_image(archive, row):
    x = image_tensor(archive.read(row["filename"]))
    with Image.open(io.BytesIO(archive.read(row["mask"]))) as mask:
        y = torch.from_numpy(np.array(mask.resize((SIDE, SIDE), Image.Resampling.NEAREST))).long()
    if not ((y == 0) | (y == 1)).any() or not ((y == 0) | (y == 1) | (y == 255)).all():
        raise ValueError("掩码在 128×128 下无有效像素或索引超出范围")
    return x, y


def matrix_for(prediction, target):
    valid = target != 255
    return torch.bincount(2 * target[valid] + prediction[valid], minlength=4).reshape(2, 2).cpu()


def segmentation_scores(matrix):
    matrix = [[int(value) for value in row] for row in matrix]
    ious = []
    for index in range(2):
        tp = matrix[index][index]
        union = sum(matrix[index]) + sum(row[index] for row in matrix) - tp
        ious.append(tp / union if union else None)
    known = [value for value in ious if value is not None]
    result = {"labels": LABELS, "confusion_matrix": matrix, "valid_pixels": sum(map(sum, matrix))}
    if known:
        result["mean_iou"] = sum(known) / len(known)
    if ious[1] is not None:
        result.update(foreground_iou=ious[1], foreground_dice=2 * ious[1] / (1 + ious[1]))
    return result


def mask_png(mask):
    image = Image.fromarray(mask.to(torch.uint8).mul(255).cpu().numpy())
    raw = io.BytesIO()
    image.save(raw, format="PNG")
    return base64.b64encode(raw.getvalue()).decode("ascii")


class Segmenter:
    def __init__(self, spec, runtime):
        self.spec, self.runtime, self.device = spec, runtime, runtime.device
        self.model = SmallUNet().to(self.device)
        self.criterion = nn.CrossEntropyLoss(ignore_index=255, reduction="sum")
        if spec.get("model_path"):
            with zipfile.ZipFile(spec["model_path"]) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                if manifest != self.manifest():
                    raise ValueError("U-Net 模型产物配置不匹配")
                self.model.load_state_dict(load(archive.read("weights.safetensors")), strict=True)

    @staticmethod
    def manifest():
        return {"format_version": 1, "trainer_id": "image-unet-v1", "resolution": SIDE, "labels": LABELS}

    @staticmethod
    def rows(archive):
        with io.TextIOWrapper(archive.open("pairs.csv"), encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def run_epoch(self, archive, rows, batch_size, optimizer=None, *, examples=False, observation=None):
        self.model.train(optimizer is not None)
        matrix = torch.zeros((2, 2), dtype=torch.long)
        loss_sum = valid_total = 0
        preview = []
        for start in range(0, len(rows), batch_size):
            self.runtime.check_stop()
            images, masks = zip(*(paired_image(archive, row) for row in rows[start:start + batch_size]), strict=True)
            x, y = torch.stack(images).to(self.device), torch.stack(masks).to(self.device)
            valid = int((y != 255).sum())
            with torch.set_grad_enabled(optimizer is not None):
                if optimizer is not None:
                    optimizer.zero_grad(set_to_none=True)
                logits = self.model(x)
                loss = self.criterion(logits, y)
                # Pixel cross-entropy alone can favor a blank mask under foreground imbalance.
                active = y != 255
                positive = (y == 1).to(logits.dtype)
                if positive.any():
                    probability = logits.softmax(dim=1)[:, 1] * active
                    dice_loss = 1 - (2 * (probability * positive).sum() + 1) / (probability.sum() + positive.sum() + 1)
                    loss = loss + valid * dice_loss
                scalar = float(loss.detach())
                if not math.isfinite(scalar):
                    raise ValueError("分割损失为非有限值")
                if optimizer is not None:
                    (loss / valid).backward()
                    capture = observation is not None and start + len(images) == len(rows)
                    if capture:
                        parameters, samples = observation
                        samples.extend(sample_parameters(parameters, "gradient"))
                    optimizer.step()
                    if capture:
                        samples.extend(sample_parameters(parameters, "weight"))
            predicted = logits.detach().argmax(dim=1)
            matrix += matrix_for(predicted, y)
            if examples:
                # Strictly bound output even when the eval set is large.
                for offset in range(min(len(images), 3 - len(preview))):
                    score = segmentation_scores(matrix_for(predicted[offset], y[offset]))
                    preview.append({"index": start + offset, "mask_png": mask_png(predicted[offset]),
                                    "error_png": mask_png((y[offset] != 255) & (y[offset] != predicted[offset])),
                                    **({"foreground_iou": score["foreground_iou"]} if "foreground_iou" in score else {})})
            loss_sum += scalar; valid_total += valid
        result = {**segmentation_scores(matrix), "loss": loss_sum / valid_total, "samples": len(rows)}
        if examples:
            result["segmentation_examples"] = preview
        return result

    def train(self):
        cfg = self.spec["snapshot"]["config"]
        opt = torch.optim.Adam(self.model.parameters(), lr=cfg["learning_rate"])
        record = EpochMetrics(self.spec["device"])
        step = 0
        parameters = monitored_parameters(self.model) if self.spec.get("telemetry_batch") == 1 else []
        with zipfile.ZipFile(self.spec["dataset_path"]) as archive:
            train, validation = split_rows(self.rows(archive), cfg["validation_ratio"], cfg["seed"], False)
            self.runtime.log(f"U-Net 像素分割：训练 {len(train)} 对、验证 {len(validation)} 对，设备 {self.device}")
            for epoch in range(1, cfg["epochs"] + 1):
                samples = []
                fitted = self.run_epoch(archive, train, cfg["batch_size"], opt,
                                        observation=(parameters, samples) if parameters else None)
                assessed = self.run_epoch(archive, validation, cfg["batch_size"])
                step += math.ceil(len(train) / cfg["batch_size"])
                values = {"loss": fitted["loss"], "val_loss": assessed["loss"]}
                for field in ("mean_iou", "foreground_iou", "foreground_dice"):
                    if field in fitted:
                        values[field] = fitted[field]
                    if field in assessed:
                        values["val_" + field] = assessed[field]
                self.runtime.log(f"Epoch {epoch} · loss {fitted['loss']:.4f} · 验证 mIoU {assessed['mean_iou']:.4f}")
                self.runtime.emit("metric", record.record(epoch, step, opt, len(train), len(validation), **values))
                if samples:
                    self.runtime.emit("distribution", {"epoch": epoch, "step": step, "tensors": samples})
        self.runtime.check_stop()
        with zipfile.ZipFile(self.runtime.root / "artifact.zip", "w", compression=zipfile.ZIP_DEFLATED) as output:
            output.writestr("manifest.json", json.dumps(self.manifest(), ensure_ascii=False))
            output.writestr("weights.safetensors", save({name: param.detach().cpu().contiguous()
                                                        for name, param in self.model.state_dict().items()}))
        return {**assessed, "validation_loss": assessed["loss"], "validation_samples": len(validation),
                "training_samples": len(train), "device": self.device}

    def evaluate(self):
        with zipfile.ZipFile(self.spec["dataset_path"]) as archive:
            return self.run_epoch(archive, self.rows(archive), 8, examples=True)

    def predict(self, payload):
        try:
            x = image_tensor(base64.b64decode(payload["image_base64"], validate=True))
        except (ValueError, KeyError, OSError):
            raise ValueError("图片须是有效的 PNG/JPEG，且尺寸在支持范围内") from None
        self.runtime.check_stop()
        self.model.eval()
        with torch.inference_mode():
            mask = self.model(x.unsqueeze(0).to(self.device)).argmax(dim=1)[0]
        return {"mask_png": mask_png(mask), "width": SIDE, "height": SIDE, "foreground_ratio": float(mask.float().mean())}
