import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

WORKER = Path(__file__).resolve().parents[2] / "worker" / "src"


@pytest.mark.parametrize(("slopes", "expected"), [
    ([1, 3, 5, 7], [2, 6]),     # 两组完整批次
    ([1, 3, 9], [2, 9]),        # 完整批次 + 不足一批
    ([9], [9]),                 # 整个训练集不足一批
])
def test_qwen_averages_actual_samples_before_clipping(monkeypatch, tmp_path, slopes, expected):
    param = SimpleNamespace(grad=0.0, requires_grad=True, numel=lambda: 1)
    before_clip, updates, events = [], [], []
    zero_grad = lambda: setattr(param, "grad", 0.0)
    optimizer = SimpleNamespace(zero_grad=zero_grad, step=lambda: updates.append(param.grad))

    def clip(params, max_norm):
        (p,) = tuple(params)
        before_clip.append(p.grad)
        p.grad = min(p.grad, max_norm)

    torch = SimpleNamespace(ones_like=lambda ids: ids, isfinite=lambda loss: True,
                            optim=SimpleNamespace(AdamW=lambda *a, **k: optimizer),
                            nn=SimpleNamespace(utils=SimpleNamespace(clip_grad_norm_=clip)))
    monkeypatch.syspath_prepend(str(WORKER))
    with monkeypatch.context() as isolated:
        isolated.setitem(sys.modules, "torch", torch)
        isolated.setitem(sys.modules, "peft", SimpleNamespace(LoraConfig=None, PeftModel=None, get_peft_model=None))
        isolated.setitem(sys.modules, "transformers", SimpleNamespace(AutoModelForCausalLM=None, AutoTokenizer=None))
        spec = importlib.util.spec_from_file_location("training_worker._qwen_accumulation", WORKER / "training_worker/qwen.py")
        qwen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(qwen)

    class Loss:
        def __init__(self, slope):
            self.slope = slope

        def __truediv__(self, count):
            return Loss(self.slope / count)

        def backward(self):
            param.grad += self.slope

        def item(self):
            return self.slope

    class Model:
        def __call__(self, *, input_ids, **kwargs):
            return SimpleNamespace(loss=Loss(input_ids))

        def save_pretrained(self, path, **kwargs):
            for name in ("adapter_config.json", "adapter_model.safetensors"):
                (path / name).write_bytes(b"cpu-test-stub")

        gradient_checkpointing_enable = lambda self, **kwargs: None
        enable_input_require_grads = train = lambda self: None
        parameters = lambda self: [param]

    monkeypatch.setattr(qwen, "read_rows", lambda spec: slopes)
    monkeypatch.setattr(qwen, "split_rows", lambda rows, *args: (rows, []))
    monkeypatch.setattr(qwen, "EpochMetrics", lambda device:
                        SimpleNamespace(record=lambda epoch, step, *a, **kw: (epoch, step, kw["loss"])))
    trainer = qwen.Qwen.__new__(qwen.Qwen)
    trainer.spec = {"device": {"kind": "cpu"}, "snapshot": {"config": {
        "epochs": 2, "batch_size": 2, "validation_ratio": 0, "seed": 1, "learning_rate": 0.001}}}
    trainer.runtime = SimpleNamespace(root=tmp_path, device="cpu", log=lambda *a: None,
                                      check_stop=lambda: None, emit=lambda *event: events.append(event))
    trainer.model = Model()
    trainer.encoded = lambda slope: (slope, None)
    trainer.validation = lambda rows: (0.0, 0)

    result = trainer.train()
    assert before_clip == pytest.approx(expected * 2)
    assert updates == [1.0] * (2 * len(expected))
    assert events == [("metric", (epoch, epoch * len(expected), sum(slopes) / len(slopes))) for epoch in (1, 2)]
    assert result["training_samples"] == len(slopes)
    assert result["response_tokens"] == 0
