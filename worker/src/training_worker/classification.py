from collections import Counter
import io
import json
from pathlib import Path
import zipfile

from safetensors.torch import load, save
import torch
from torch import nn

from .training_data import image_input, read_rows, row_pixels, scores, split_rows
from .result_limits import evaluation_result
from .epoch_metrics import EpochMetrics
from .training_logs import log_epoch
from .parameter_metrics import monitored_parameters, sample_parameters


TEXT_TRAINERS = {"text-classifier-v1", "text-cnn-v1"}
IMAGE_TRAINERS = {"image-classifier-v1", "image-depthwise-v1"}
TEXT_SEQUENCE = 128


class TextCNN(nn.Module):
    def __init__(self, vocabulary_size, labels):
        super().__init__()
        self.embedding = nn.Embedding(vocabulary_size + 2, 16, padding_idx=0)
        self.conv = nn.Conv1d(16, 32, kernel_size=3, padding=1)
        self.head = nn.Linear(32, labels)

    def forward(self, x):
        features = self.conv(self.embedding(x).transpose(1, 2)).relu()
        # Mask padding independently of the convolution bias; empty text is
        # rejected by the dataset contract, but all-padding is still finite.
        mask = x.ne(0)
        pooled = features.masked_fill(~mask[:, None, :], 0).amax(dim=-1)
        return self.head(pooled)


def separable(in_channels, out_channels):
    return nn.Sequential(nn.Conv2d(in_channels, in_channels, 3, padding=1, groups=in_channels, bias=False),
                         nn.Conv2d(in_channels, out_channels, 1), nn.ReLU(), nn.MaxPool2d(2))


def network(manifest):
    labels = manifest["labels"]
    if not 2 <= len(labels) <= 32 or any(not isinstance(label, str) or len(label) > 100 for label in labels):
        raise ValueError("分类模型标签超限")
    trainer = manifest["trainer_id"]
    if trainer in TEXT_TRAINERS:
        vocabulary = manifest["vocabulary"]
        if (not isinstance(vocabulary, list) or not 1 <= len(vocabulary) <= 2048
                or any(not isinstance(char, str) or len(char) != 1 for char in vocabulary)
                or len(set(vocabulary)) != len(vocabulary)):
            raise ValueError("词表无效或超限")
        if trainer == "text-cnn-v1":
            return TextCNN(len(vocabulary), len(labels))
        return nn.Linear(len(vocabulary), len(labels))
    if trainer == "image-depthwise-v1":
        return nn.Sequential(nn.Conv2d(3, 12, 3, padding=1), nn.ReLU(),
                             separable(12, 24), separable(24, 32),
                             nn.AdaptiveAvgPool2d((2, 2)), nn.Flatten(), nn.Linear(128, len(labels)))
    if trainer not in IMAGE_TRAINERS:
        raise ValueError("分类模型与训练模板不匹配")
    return nn.Sequential(nn.Conv2d(3, 16, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
                         nn.Conv2d(16, 32, 3, padding=1), nn.ReLU(), nn.AdaptiveAvgPool2d((4, 4)), nn.Flatten(), nn.Linear(512, len(labels)))


def tensors(rows, manifest):
    if manifest["trainer_id"] == "text-cnn-v1":
        vocabulary = {char: index + 2 for index, char in enumerate(manifest["vocabulary"])}
        x = torch.zeros((len(rows), TEXT_SEQUENCE), dtype=torch.long)
        for index, row in enumerate(rows):
            ids = [vocabulary.get(char, 1) for char in row["text"][:TEXT_SEQUENCE]]
            x[index, :len(ids)] = torch.tensor(ids, dtype=torch.long)
    elif manifest["trainer_id"] == "text-classifier-v1":
        vocabulary = {char: index for index, char in enumerate(manifest["vocabulary"])}
        x = torch.zeros((len(rows), len(vocabulary)))
        for index, row in enumerate(rows):
            for char, count in Counter(row["text"][:4096]).items():
                if char in vocabulary:
                    x[index, vocabulary[char]] = count
        x = x / x.sum(dim=1, keepdim=True).clamp(min=1)
    else:
        x = torch.tensor([row_pixels(row) for row in rows], dtype=torch.float32).reshape(-1, 32, 32, 3).permute(0, 3, 1, 2) / 255
    labels = {label: index for index, label in enumerate(manifest["labels"])}
    if any(row["label"] not in labels for row in rows):
        raise ValueError("数据标签不在当前模型的标签表内，请保持原标签或从基础模板训练")
    y = torch.tensor([labels[row["label"]] for row in rows], dtype=torch.long)
    return x, y


def load_model(path, device, expected_trainer=None):
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if expected_trainer is not None and manifest.get("trainer_id") != expected_trainer:
            raise ValueError("分类模型产物与训练模板不匹配")
        model = network(manifest)
        model.load_state_dict(load(archive.read("weights.safetensors")), strict=True)
    return model.to(device), manifest


def validation_macro_metrics(expected, predicted, classes):
    # O(N + C) count reduction on actual validation predictions; no
    # per-example output or labels leave this process.
    expected = expected.cpu().long()
    predicted = predicted.cpu().long()
    if not expected.numel():
        return {}
    actual = torch.bincount(expected, minlength=classes)
    guessed = torch.bincount(predicted, minlength=classes)
    matched = torch.bincount(expected[expected == predicted], minlength=classes)
    return {
        "val_macro_precision": float((matched.double() / guessed.clamp_min(1)).mean()),
        "val_macro_recall": float((matched.double() / actual.clamp_min(1)).mean()),
        "val_macro_f1": float((2 * matched.double() / (actual + guessed).clamp_min(1)).mean()),
    }


class Classifier:
    def __init__(self, spec, runtime):
        self.spec, self.runtime, self.device = spec, runtime, runtime.device
        self.model = self.manifest = None
        if spec.get("model_path"):
            self.model, self.manifest = load_model(spec["model_path"], self.device, spec["snapshot"]["trainer_id"])

    def train(self):
        config = self.spec["snapshot"]["config"]
        self.runtime.log("开始读取分类数据并划分训练集与验证集")
        rows = read_rows(self.spec)
        train, validation = split_rows(rows, config["validation_ratio"], config["seed"])
        if not train:
            raise ValueError("训练集为空，无法训练")
        has_validation = len(validation) > 0
        if self.model is None:
            self.manifest = {"format_version": 1, "trainer_id": self.spec["snapshot"]["trainer_id"], "labels": sorted({row["label"] for row in rows})}
            if self.manifest["trainer_id"] in TEXT_TRAINERS:
                # 逐行累计词频，不把全部训练文本拼成一个大字符串。
                limit = TEXT_SEQUENCE if self.manifest["trainer_id"] == "text-cnn-v1" else 4096
                counts = Counter()
                for row in train:
                    counts.update(row["text"][:limit])
                self.manifest["vocabulary"] = [char for char, count in counts.most_common(2048)]
            self.model = network(self.manifest).to(self.device)
        x, y = tensors(train, self.manifest)
        vx, vy = (tensors(validation, self.manifest) if has_validation else (None, None))
        self.runtime.log(f"训练 {len(train)} 条，验证 {len(validation)} 条；设备 {self.device}")
        if not has_validation:
            self.runtime.log("验证集为空，本次不计算验证指标", "WARN")
        self.runtime.log("分类模型初始化完成，开始训练")
        optimizer = torch.optim.Adam(self.model.parameters(), lr=config["learning_rate"])
        criterion = nn.CrossEntropyLoss()
        step = 0
        val_loss, accuracy, output = 0.0, 0.0, None
        metrics = EpochMetrics(self.spec["device"])
        observed = monitored_parameters(self.model) if self.spec.get("telemetry_batch") == 1 else []
        for epoch in range(1, config["epochs"] + 1):
            sampled = []
            extra = {}
            self.model.train(); total = 0; correct = 0
            indices = torch.randperm(len(train))
            for start in range(0, len(train), config["batch_size"]):
                self.runtime.check_stop()
                batch = indices[start:start + config["batch_size"]]
                bx, by = x[batch].to(self.device), y[batch].to(self.device)
                optimizer.zero_grad(); logits = self.model(bx); loss = criterion(logits, by)
                if not torch.isfinite(loss):
                    raise ValueError("loss 非有限值，请调整学习率或数据")
                loss.backward()
                capture = observed and start + len(batch) == len(train)
                if capture:
                    sampled = sample_parameters(observed, "gradient")
                optimizer.step(); step += 1
                if capture:
                    sampled += sample_parameters(observed, "weight")
                total += loss.item() * len(batch); correct += (logits.argmax(-1) == by).sum().item()
            if has_validation:
                self.model.eval()
                with torch.no_grad():
                    output = self.model(vx.to(self.device)); val_loss = criterion(output, vy.to(self.device)).item()
                    predicted = output.argmax(-1).cpu()
                    accuracy = (predicted == vy).float().mean().item()
                    extra = validation_macro_metrics(vy, predicted, len(self.manifest["labels"]))
            log_epoch(self.runtime, epoch, config["epochs"], step, total / len(train),
                      val_loss if has_validation else None, correct / len(train), accuracy if has_validation else None)
            self.runtime.emit("metric", metrics.record(epoch, step, optimizer, len(train), len(validation),
                loss=total / len(train), accuracy=correct / len(train), val_loss=val_loss, val_accuracy=accuracy, **extra))
            if sampled:
                self.runtime.emit("distribution", {"epoch": epoch, "step": step, "tensors": sampled})
        self.runtime.check_stop()
        with zipfile.ZipFile(self.runtime.root / "artifact.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(self.manifest, ensure_ascii=False))
            archive.writestr("weights.safetensors", save({key: value.detach().cpu().contiguous() for key, value in self.model.state_dict().items()}))
        predicted = output.argmax(-1).cpu().tolist() if output is not None else []
        result = scores(self.manifest["labels"], vy.tolist() if vy is not None else [], predicted)
        return {**result, "validation_samples": len(validation), "training_samples": len(train), "device": str(self.device), "validation_loss": val_loss}

    def evaluate(self):
        rows = read_rows(self.spec); x, y = tensors(rows, self.manifest)
        predicted = []
        self.model.eval()
        with torch.no_grad():
            for start in range(0, len(rows), 32):
                self.runtime.check_stop(); predicted.extend(self.model(x[start:start + 32].to(self.device)).argmax(-1).cpu().tolist())
        labels = self.manifest["labels"]
        errors = [{"index": index, "actual": labels[actual], "predicted": labels[guess]}
                  for index, (actual, guess) in enumerate(zip(y.tolist(), predicted)) if actual != guess]
        return evaluation_result({**scores(labels, y.tolist(), predicted), "device": str(self.device)}, errors)

    def predict(self, payload):
        row = {"label": self.manifest["labels"][0]}
        if self.manifest["trainer_id"] in TEXT_TRAINERS:
            row["text"] = payload["text"]
        else:
            row["pixels"] = image_input(payload["image_base64"])
        x, _ = tensors([row], self.manifest); self.model.eval()
        with torch.no_grad():
            probabilities = self.model(x.to(self.device)).softmax(-1)[0].cpu().tolist()
        index = max(range(len(probabilities)), key=probabilities.__getitem__)
        return {"label": self.manifest["labels"][index], "scores": dict(zip(self.manifest["labels"], probabilities))}
