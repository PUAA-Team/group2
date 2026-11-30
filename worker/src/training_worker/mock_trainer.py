"""Mock 训练器（42-2，21-1 残留）。

mock Worker（环境变量 MT_WORKER_MOCK_GPU=1，与 42-1 的 mock GPU 同一开关）
收到训练/评估任务后不跑真实训练：不读数据、不加载模型、不依赖 torch，
按预设曲线逐 epoch 生成 loss/accuracy 事件并回传，供平台侧联调训练全流程
（派发 → 运行中 → 已结束）用；训练详情页按真实任务的事件形状渲染。
取消与超长截断口径与真训练器一致：每轮开始先 check_stop()，取消文件一到
即停（executor 超时同样写 cancel.json），结果为 stopped；结果与产物里标
mock，统计口径收口见 42-5。49-3：结果补确定性样本数与标签/混淆矩阵
（样本数按 seed 与验证比例推导，标签只取任务配置的 inference 标签集，
混淆矩阵对角占优且行和与验证样本数一致；无 inference 标签时标签与矩阵
仍为空，不编造标签名），训练详情页无需改动即可渲染。
"""
import json
import math
import random
import struct
import zipfile
from pathlib import Path


def mock_curve(epoch, epochs, seed):
    """预设曲线：loss 单调下降、accuracy 单调上升，同一 seed 下确定性可复现。

    每轮用 (seed, epoch) 独立播种，抖动只影响本轮数值，不破坏整体单调趋势。
    """
    jitter = random.Random(f"mock-trainer:{seed}:{epoch}").uniform(-0.01, 0.01)
    progress = epoch / max(1, epochs)
    loss = round(2.3 * (1 - progress) ** 1.5 + 0.12 + jitter, 4)
    accuracy = round(min(0.99, 0.45 + 0.5 * progress + jitter), 4)
    val_loss = round(loss + 0.05, 4)
    val_accuracy = round(max(0.0, accuracy - 0.03), 4)
    return loss, accuracy, val_loss, val_accuracy


def mock_sample_counts(seed, trainer_id, validation_ratio=0.2, n_labels=0):
    """确定性样本量（49-3）：总数由 seed 与训练器 id 播种的伪随机数在 200–999
    间取值，再按 validation_ratio 切分训练/验证；有标签时总数至少保证每类
    验证样本 12 条（否则每类只有 1–2 条、取整后矩阵隐含准确率恒为 1.0，与
    验证准确率明显不符；12 条时取整偏差 ≤ 0.5/12，隐含准确率与验证准确率
    之差在 0.05 以内）；MockTrainer 不读数据，拿不到真实样本量，该值只供
    详情页渲染，与真实样本量无关。返回 (training, validation)。"""
    total = random.Random(f"mock-trainer-samples:{trainer_id}:{seed}").randint(200, 999)
    if n_labels and n_labels > 0:
        total = max(total, math.ceil(12 * n_labels / max(validation_ratio, 0.01)))
    validation = max(1, min(total - 1, round(total * validation_ratio)))
    return total - validation, validation


def mock_confusion_matrix(labels, validation_samples, val_accuracy):
    """确定性混淆矩阵（49-3）：标签只取任务配置里的 inference 标签集
    （config.inference.labels，在线服务的标签分类口径；训练任务通常不带，
    此时返回空标签与空矩阵，不编造标签名）；每类验证样本尽量均分，行和与
    验证样本数一致；对角按验证准确率取整，误差均分到其余列，对角占优
    （终轮验证准确率约 0.91–0.93，误差远小于对角值）。返回 (labels, matrix)。"""
    labels = list(labels or [])
    if not labels:
        return [], []
    if len(labels) == 1:
        return labels, [[validation_samples]]
    per_class = [validation_samples // len(labels)] * len(labels)
    for index in range(validation_samples % len(labels)):
        per_class[index] += 1
    matrix = []
    for row, count in enumerate(per_class):
        correct = round(count * val_accuracy)
        errors = count - correct
        cells = [0] * len(labels)
        cells[row] = correct
        others = [index for index in range(len(labels)) if index != row]
        for position, column in enumerate(others):
            cells[column] = errors // len(others) + (1 if position < errors % len(others) else 0)
        matrix.append(cells)
    return labels, matrix


def _minimal_safetensors():
    """最小合法 safetensors 负载：8 字节头长度 + 空 JSON 头，后端只做结构校验。"""
    header = b"{}"
    return struct.pack("<Q", len(header)) + header


def _write_mock_artifact(root, trainer_id):
    """写 mock 产物：manifest 标 mock，结构须过后端 validate_artifact。

    非 qwen 训练器要求 weights.safetensors；qwen-lora-v1 要求 adapter 配对文件。
    """
    manifest = {"format_version": 1, "trainer_id": trainer_id, "mock": True}
    with zipfile.ZipFile(Path(root) / "artifact.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        if trainer_id == "qwen-lora-v1":
            archive.writestr("adapter_config.json", json.dumps({"peft_type": "LORA", "r": 8}))
            archive.writestr("adapter_model.safetensors", _minimal_safetensors())
        else:
            archive.writestr("weights.safetensors", _minimal_safetensors())


class MockTrainer:
    """不跑真实训练的模拟训练器：只发事件、写 mock 产物、返回定值指标。"""

    def __init__(self, spec, runtime):
        self.spec, self.runtime = spec, runtime
        config = spec["snapshot"]["config"]
        self.epochs = max(1, int(config.get("epochs", 5)))
        self.seed = config.get("seed", 0)
        self.validation_ratio = config.get("validation_ratio", 0.2)
        # 标签只取任务配置里的 inference 标签集（在线服务标签分类口径）；
        # 训练任务通常不带该配置，此时标签为空、混淆矩阵为空，不编造标签名。
        # 真实标签集只在数据集文件里，MockTrainer 不读数据，拿不到。
        raw_labels = (config.get("inference") or {}).get("labels") or []
        cleaned = [label for label in raw_labels if isinstance(label, str) and label.strip()]
        self.labels = cleaned[:32] if len(cleaned) >= 2 else []

    def _mock_results(self, accuracy, val_loss, val_accuracy):
        """训练/评估共用的确定性结果：样本数按 seed 与验证比例推导，标签与
        混淆矩阵按任务配置的 inference 标签集推导；数值只来自任务配置与
        确定性推导，不读数据、不加载模型、不依赖 torch。"""
        training_samples, validation_samples = mock_sample_counts(
            self.seed, self.spec["snapshot"]["trainer_id"], self.validation_ratio, len(self.labels))
        labels, matrix = mock_confusion_matrix(self.labels, validation_samples, val_accuracy)
        return {"accuracy": accuracy, "macro_f1": round(max(0.0, accuracy - 0.02), 4), "labels": labels,
                "confusion_matrix": matrix, "samples": validation_samples,
                "validation_samples": validation_samples, "training_samples": training_samples,
                "device": str(self.runtime.device), "validation_loss": val_loss, "mock": True}

    def train(self):
        self.runtime.log(f"Mock 训练 {self.epochs} 轮（不跑真实训练，结果仅供平台联调）")
        loss = accuracy = val_loss = val_accuracy = 0.0
        for epoch in range(1, self.epochs + 1):
            # 与真训练器同一口径：每轮先查取消，超时/人工取消都在轮次边界截断。
            self.runtime.check_stop()
            loss, accuracy, val_loss, val_accuracy = mock_curve(epoch, self.epochs, self.seed)
            # 事件形状与 Classifier.train 的 metric 事件逐字段一致，前端无需改动。
            self.runtime.emit("metric", {"epoch": epoch, "step": epoch, "loss": loss, "accuracy": accuracy,
                                         "val_loss": val_loss, "val_accuracy": val_accuracy})
        self.runtime.check_stop()
        _write_mock_artifact(self.runtime.root, self.spec["snapshot"]["trainer_id"])
        return self._mock_results(accuracy, val_loss, val_accuracy)

    def evaluate(self):
        self.runtime.check_stop()
        _, accuracy, val_loss, val_accuracy = mock_curve(1, 1, self.seed)
        return self._mock_results(accuracy, val_loss, val_accuracy)
