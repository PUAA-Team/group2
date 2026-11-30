"""Stage 49-3：mock 训练结果补确定性样本数与标签/混淆矩阵（42-2 残留）。

核查结论（先核查、再补值）：MockTrainer 能拿到的任务配置里没有标签集与
样本量——TrainConfig 只有 epochs/batch_size/learning_rate/validation_ratio/
seed/max_length/lora_rank/inference，snapshot 也只有 dataset_version_id 与
sha256（无行数）；真实标签集与真实样本量只在数据集文件里，MockTrainer 按
42-2 口径不读数据，拿不到。唯一可用的标签源是 config.inference.labels
（在线服务的标签分类口径，训练任务通常不带）；样本数按 seed 与验证比例
确定性推导（总数 200–999，有标签时至少保证每类验证样本 12 条）；混淆矩阵
对角按验证准确率取整、误差均分到其余列，对角占优且行和与验证样本数一致；
无 inference 标签时标签与矩阵仍为空，不编造标签名。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/src"))

from training_worker.mock_trainer import MockTrainer, mock_sample_counts


def _spec(tmp_path, epochs=3, trainer_id="text-classifier-v1", seed=7, labels=None, ratio=0.2):
    config = {"epochs": epochs, "seed": seed, "batch_size": 8,
              "learning_rate": 0.01, "validation_ratio": ratio}
    if labels is not None:
        config["inference"] = {"mode": "label", "instruction": "分类", "labels": labels}
    return {"execution_id": "exe_mock", "job_id": "job_mock", "kind": "train",
            "snapshot": {"protocol_version": 1, "trainer_id": trainer_id, "task_type": "text_classification",
                         "config": config},
            "device": {"kind": "cpu", "hardware_id": "cpu:0"},
            "run_dir": str(tmp_path), "event_seq": 0}


class _FakeRuntime:
    """只实现 MockTrainer 用到的 runtime 接口：emit/log/check_stop/root/device。"""

    def __init__(self, tmp_path):
        self.root, self.device = tmp_path, "cpu"
        self.events, self.logs = [], []

    def emit(self, kind, payload):
        self.events.append({"type": kind, "payload": payload})

    def log(self, text):
        self.logs.append(text)

    def check_stop(self):
        pass


def test_mock_results_deterministic_with_labels(tmp_path):
    """样本数与标签/混淆矩阵确定性：同一任务配置两次训练结果逐字段相同；
    样本数与推导值一致，标签即任务配置的 inference 标签集，矩阵对角占优、
    行和与验证样本数一致，隐含准确率贴近验证准确率；评估结果同样确定性。"""
    labels = ["正面", "负面", "中性"]
    spec = _spec(tmp_path, labels=labels)
    first = MockTrainer(spec, _FakeRuntime(tmp_path)).train()
    second = MockTrainer(spec, _FakeRuntime(tmp_path)).train()
    assert first == second
    training, validation = mock_sample_counts(7, "text-classifier-v1", 0.2, len(labels))
    assert first["training_samples"] == training and first["validation_samples"] == validation
    assert first["samples"] == validation
    assert first["labels"] == labels
    assert len(first["confusion_matrix"]) == len(labels)
    # 行和与验证样本数一致，隐含准确率贴近验证准确率（取整偏差在 0.05 以内）。
    assert sum(sum(row) for row in first["confusion_matrix"]) == validation
    implied = sum(first["confusion_matrix"][i][i] for i in range(len(labels))) / validation
    assert abs(implied - (first["accuracy"] - 0.03)) <= 0.05
    for index, row in enumerate(first["confusion_matrix"]):
        assert row[index] > max(value for j, value in enumerate(row) if j != index)
    # 评估结果同样确定性、同一口径。
    eval_first = MockTrainer(spec, _FakeRuntime(tmp_path)).evaluate()
    eval_second = MockTrainer(spec, _FakeRuntime(tmp_path)).evaluate()
    assert eval_first == eval_second
    assert eval_first["labels"] == labels and eval_first["samples"] == validation
    assert sum(sum(row) for row in eval_first["confusion_matrix"]) == validation


def test_mock_results_row_sums_without_labels(tmp_path):
    """行和与样本数一致（多标签数/多验证比例/多 seed 抽查）：每行行和即该类
    验证样本数，总和等于验证样本数且等于 samples，对角占优；无 inference
    标签时标签与矩阵仍为空，但样本数仍为确定性非零值，不编造标签名。"""
    for seed, n_labels, ratio in [(7, 2, 0.2), (11, 5, 0.1), (42, 8, 0.5), (99, 32, 0.35)]:
        labels = [f"标签{i}" for i in range(n_labels)]
        result = MockTrainer(_spec(tmp_path, seed=seed, labels=labels, ratio=ratio),
                             _FakeRuntime(tmp_path)).train()
        _, validation = mock_sample_counts(seed, "text-classifier-v1", ratio, n_labels)
        assert result["samples"] == validation == result["validation_samples"]
        assert result["training_samples"] + validation >= 200
        assert sum(sum(row) for row in result["confusion_matrix"]) == validation
        for index, row in enumerate(result["confusion_matrix"]):
            assert row[index] > max(value for j, value in enumerate(row) if j != index)
    # 无 inference 标签：标签与矩阵为空，样本数仍为确定性非零值。
    result = MockTrainer(_spec(tmp_path), _FakeRuntime(tmp_path)).train()
    assert result["labels"] == [] and result["confusion_matrix"] == []
    training, validation = mock_sample_counts(7, "text-classifier-v1", 0.2)
    assert (result["training_samples"], result["validation_samples"]) == (training, validation)
    assert result["samples"] == validation > 0
    # 单标签（后端要求标签分类至少两个标签，属无效配置）：回落为空，不编造第二类。
    single = MockTrainer(_spec(tmp_path, labels=["唯一"]), _FakeRuntime(tmp_path)).train()
    assert single["labels"] == [] and single["confusion_matrix"] == []
    # helper 本身的单标签分支（直接调用才可达）：单格全对。
    from training_worker.mock_trainer import mock_confusion_matrix
    assert mock_confusion_matrix(["唯一"], 100, 0.9) == (["唯一"], [[100]])
