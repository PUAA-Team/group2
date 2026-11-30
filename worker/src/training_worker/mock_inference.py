"""Mock 推理后端（42-3，21-1 残留）。

mock Worker（环境变量 MT_WORKER_MOCK_GPU=1，与 42-1 的 mock GPU 同一开关）
收到在线服务任务后不加载真实模型：不读权重、不依赖 torch/transformers，
走与真实 Qwen 推理同一份 `prepare_request`/`LabelConstraint` 校验，返回
确定性 mock 标注结果，供智能标注流程在 mock 下端到端跑通（建服务 → 派发 →
调用 → 回传 → 标注结果落库）。
"""
import hashlib

from .inference_contract import prepare_request

# mock 标注固定置信度：mock 结果不由模型算出，置信度只作占位、结果里标 mock。
MOCK_CONFIDENCE = 0.99


class MockTokenizer:
    """只实现 prepare_request/LabelConstraint 用到的分词器接口，不依赖 transformers。

    标签按首次出现顺序编为 1000 起的单 token 编号，decode 可逐字还原，满足
    LabelConstraint 对“标签可完整编码、无特殊 Token”的校验；prompt 长度按
    文本长度折算（每 4 字符约 1 token），超长输入仍触发 512 Token 上限校验。
    """

    eos_token_id = 9
    all_special_ids = [9]

    def __init__(self):
        self._ids = {}
        self._texts = {}

    def encode(self, value, add_special_tokens=False):
        if value not in self._ids:
            token = 1000 + len(self._ids)
            self._ids[value] = token
            self._texts[token] = value
        return [self._ids[value]]

    def decode(self, values, skip_special_tokens=True):
        return "".join(self._texts.get(token, "invalid") for token in values)

    def apply_chat_template(self, messages, tokenize, add_generation_prompt, enable_thinking):
        content = messages[0]["content"] if messages else ""
        return [8] * (3 + len(content) // 4)


def mock_label(text, labels):
    """按输入文本哈希确定性选标签：同一文本永远得到同一标签，不同文本可分到不同标签。"""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return labels[int.from_bytes(digest[:8], "big") % len(labels)]


class MockInference:
    """不跑真实推理的模拟推理后端：只校验请求、返回确定性 mock 结果。"""

    def __init__(self, spec, runtime):
        self.spec, self.runtime = spec, runtime
        self.profile = spec["snapshot"]["config"].get("inference")
        self.tokenizer = MockTokenizer()

    def predict(self, payload):
        self.runtime.check_stop()
        # 校验口径与真实 Qwen.predict 完全一致：输入超长、预算不足、标签非法
        # 都在这里按同一错误拒绝，不因 mock 而放宽。
        _request = prepare_request(self.tokenizer, payload, self.profile)
        mode = (self.profile or {}).get("mode", "generate")
        if mode == "label":
            label = mock_label(payload["text"], self.profile["labels"])
            return {"text": label, "label": label, "confidence": MOCK_CONFIDENCE, "mock": True}
        return {"text": f"mock 生成：{payload['text'][:64]}", "mock": True}
