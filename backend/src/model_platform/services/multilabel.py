"""文本多标签数据的统一编码：CSV 单元格内以 | 分隔标签。"""

from collections import Counter

from ..errors import Problem


def valid_label(label):
    return (0 < len(label) <= 64 and label != "未标注"
            and not any(c in label for c in "|\r\n"))


def label_list(value):
    if not isinstance(value, str):
        raise Problem(422, "INVALID_LABELS", "标签须为文本，多个标签用 | 分隔")
    if not value.strip():
        return []
    labels = [part.strip() for part in value.split("|")]
    if (len(labels) > 32 or any(not valid_label(label) for label in labels)
            or len(set(labels)) != len(labels)):
        raise Problem(422, "INVALID_LABELS", "每条样本最多 32 个不同标签；标签须为 1～64 字的单行文本，用 | 分隔，未标注时留空")
    return labels


def encode_labels(labels):
    return "|".join(sorted(set(labels)))


def validate_rows(rows):
    all_labels = set()
    for index, row in enumerate(rows, 1):
        try:
            labels = label_list(row["labels"])
        except Problem as error:
            raise Problem(422, error.code, f"第 {index} 条样本的标签无效。{error.message}") from None
        row["labels"] = encode_labels(labels)
        all_labels.update(labels)
    if len(all_labels) > 32:
        raise Problem(422, "INVALID_LABELS", "数据集最多包含 32 个不同标签")
    return rows


def split_multilabel(rows, options, rng, check):
    """按样本分配，优先让稀有标签出现在各分区。"""
    counts = Counter()
    samples = []
    for i, row in enumerate(rows):
        check(i, len(rows))
        labels = set(label_list(row["labels"]))
        if not labels:
            raise Problem(422, "MISSING_LABEL", "划分前请完成多标签标注")
        counts.update(labels)
        samples.append((row, labels))
    if min(counts.values(), default=0) < 3:
        raise Problem(422, "TOO_FEW_SAMPLES", "多标签划分要求每个标签至少出现在 3 条样本中")
    size = len(samples)
    train = min(size - 2, max(1, round(size * options["train_ratio"])))
    valid = min(size - train - 1, max(1, round(size * options["validation_ratio"])))
    limits = [train, valid, size - train - valid]
    # 不拆分同一条样本，使用固定随机种子处理相同优先级。
    rng.shuffle(samples)
    samples.sort(key=lambda pair: (min(counts[tag] for tag in pair[1]), -len(pair[1])))
    parts = [[], [], []]
    covered = [set(), set(), set()]
    for row, labels in samples:
        free = [i for i in range(3) if len(parts[i]) < limits[i]]
        chosen = max(free, key=lambda i: (len(labels - covered[i]), 1 - len(parts[i]) / limits[i]))
        parts[chosen].append(row)
        covered[chosen].update(labels)
    if any(len(tags) < len(counts) for tags in covered):
        raise Problem(422, "LABEL_COVERAGE", "当前划分未覆盖全部标签，请调整比例或随机种子，或补充稀有标签样本")
    return parts
