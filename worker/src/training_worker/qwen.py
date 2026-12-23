import json
import math
import zipfile

import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

from .training_data import read_rows, split_rows
from .epoch_metrics import EpochMetrics
from .training_logs import log_epoch
from .pretrained import PRETRAINED, QWEN, SMOLLM2
from .parameter_metrics import monitored_parameters, sample_parameters

REPO = QWEN.repo
REVISION = QWEN.revision


class Qwen:
    def __init__(self, spec, runtime):
        self.spec, self.runtime = spec, runtime
        snapshot = spec["snapshot"]
        preset = PRETRAINED.get(snapshot.get("trainer_id", QWEN.trainer))
        if not preset or snapshot.get(preset.revision_field) != preset.revision:
            raise ValueError("基础模型版本不匹配")
        local = preset.cache()
        if local is None or not local.is_dir() or (preset is SMOLLM2 and not preset.ready()):
            raise ValueError(preset.name + " 基础权重未缓存，请先按运行文档下载固定版本")
        runtime.log("加载 " + preset.name + " 固定版本")
        self.tokenizer = AutoTokenizer.from_pretrained(local, local_files_only=True, trust_remote_code=False)
        self.model = AutoModelForCausalLM.from_pretrained(local, local_files_only=True, trust_remote_code=False,
                                                        use_safetensors=True, torch_dtype=torch.float32 if runtime.device == "cpu" else torch.bfloat16,
                                                        attn_implementation="eager").to(runtime.device)
        self.model.config.use_cache = False
        if spec.get("model_path"):
            adapter = runtime.root / "adapter"; adapter.mkdir(exist_ok=True)
            with zipfile.ZipFile(spec["model_path"]) as archive:
                if preset is SMOLLM2:
                    manifest = json.loads(archive.read("manifest.json"))
                    if (manifest.get("trainer_id"), manifest.get("base_model"), manifest.get("revision")) != (
                        preset.trainer, preset.repo, preset.revision
                    ):
                        raise ValueError("LoRA 产物的基础模型或版本不匹配")
                    config = json.loads(archive.read("adapter_config.json"))
                    if (config.get("base_model_name_or_path") != preset.repo
                            or config.get("task_type") != "CAUSAL_LM" or config.get("peft_type") != "LORA"
                            or config.get("auto_mapping") or config.get("bias", "none") != "none"
                            or sorted(config.get("target_modules") or []) != ["q_proj", "v_proj"]
                            or any(config.get(key) for key in ("modules_to_save", "use_dora", "use_rslora", "use_qalora",
                                "rank_pattern", "alpha_pattern", "layer_replication", "target_parameters",
                                "trainable_token_indices", "megatron_config", "loftq_config", "eva_config",
                                "corda_config", "arrow_config", "alora_invocation_tokens", "fan_in_fan_out",
                                "lora_bias", "layers_to_transform", "exclude_modules", "layers_pattern"))
                            or config.get("r") not in {4, 8, 16}):
                        raise ValueError("LoRA 产物不符合固定轻量配置")
                    if spec["kind"] == "train" and config["r"] != snapshot["config"]["lora_rank"]:
                        raise ValueError("二次微调的 LoRA rank 必须与所选 Adapter 相同")
                for name in ("adapter_config.json", "adapter_model.safetensors"):
                    (adapter / name).write_bytes(archive.read(name))
            self.model = PeftModel.from_pretrained(self.model, adapter, is_trainable=spec["kind"] == "train", local_files_only=True)
        elif spec["kind"] == "train":
            rank = snapshot["config"]["lora_rank"]
            self.model = get_peft_model(self.model, LoraConfig(task_type="CAUSAL_LM", r=rank, lora_alpha=rank * 2, target_modules=["q_proj", "v_proj"], lora_dropout=0.05))
        self.runtime.check_stop()

    def encoded(self, row):
        config = self.spec["snapshot"]["config"]
        prompt = row["instruction"] + ("\n" + row.get("input", "") if row.get("input") else "")
        prefix = self.tokenizer.apply_chat_template([{"role": "user", "content": prompt}], tokenize=True, add_generation_prompt=True, enable_thinking=False)
        response = self.tokenizer.encode(row["output"], add_special_tokens=False)[:config["max_length"] // 2] + [self.tokenizer.eos_token_id]
        prefix = prefix[-(config["max_length"] - len(response)):]
        return torch.tensor([prefix + response], device=self.runtime.device), torch.tensor([[-100] * len(prefix) + response], device=self.runtime.device)

    def validation(self, rows):
        self.model.eval(); total = tokens = 0
        with torch.no_grad():
            for row in rows:
                self.runtime.check_stop(); ids, labels = self.encoded(row)
                loss = self.model(input_ids=ids, attention_mask=torch.ones_like(ids), labels=labels).loss
                count = (labels[:, 1:] != -100).sum().item()
                total += float(loss.item()) * count; tokens += count
        return total / max(1, tokens), tokens

    def train(self):
        config = self.spec["snapshot"]["config"]
        train, validation = split_rows(read_rows(self.spec), config["validation_ratio"], config["seed"], False)
        self.runtime.log(f"指令数据划分完成，训练 {len(train)} 条，验证 {len(validation)} 条")
        if not validation:
            self.runtime.log("验证集为空，本次不计算验证指标", "WARN")
        if not train:
            raise ValueError("训练集为空，无法训练")
        self.model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        self.model.enable_input_require_grads()
        optimizer = torch.optim.AdamW((p for p in self.model.parameters() if p.requires_grad), lr=config["learning_rate"])
        self.runtime.log(f"LoRA 可训练参数 {sum(p.numel() for p in self.model.parameters() if p.requires_grad)}；梯度累积 {config['batch_size']}")
        step = 0
        batch_size = config["batch_size"]
        metrics = EpochMetrics(self.spec["device"])
        observed = monitored_parameters(self.model, adapters_only=True) if self.spec.get("telemetry_batch") == 1 else []
        for epoch in range(1, config["epochs"] + 1):
            sampled, scalars = [], {}
            self.model.train(); total = 0; optimizer.zero_grad()
            for start in range(0, len(train), batch_size):
                batch = train[start:start + batch_size]
                for row in batch:
                    self.runtime.check_stop(); ids, labels = self.encoded(row)
                    output = self.model(input_ids=ids, attention_mask=torch.ones_like(ids), labels=labels)
                    raw_loss = output.loss
                    if not torch.isfinite(raw_loss):
                        raise ValueError("loss 非有限值，请调整学习率或数据")
                    (raw_loss / len(batch)).backward(); total += raw_loss.item()
                capture = observed and start + len(batch) == len(train)
                if capture:
                    sampled = sample_parameters(observed, "gradient")
                grad_norm = torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
                optimizer.step(); optimizer.zero_grad(); step += 1
                if capture:
                    value = grad_norm.detach().item()
                    if math.isfinite(value):
                        scalars["gradient_norm"] = value
                    sampled += sample_parameters(observed, "weight")
            val_loss, tokens = self.validation(validation)
            log_epoch(self.runtime, epoch, config["epochs"], step, total / len(train), val_loss if tokens else None)
            if tokens and math.isfinite(val_loss):
                scalars["val_perplexity"] = math.exp(min(20, val_loss))
                scalars["val_response_tokens"] = tokens
            self.runtime.emit("metric", metrics.record(epoch, step, optimizer, len(train), len(validation),
                loss=total / len(train), val_loss=val_loss, **scalars))
            if sampled:
                self.runtime.emit("distribution", {"epoch": epoch, "step": step, "tensors": sampled})
        self.runtime.check_stop()
        adapter = self.runtime.root / "output"; adapter.mkdir(exist_ok=True)
        preset = PRETRAINED[self.spec["snapshot"].get("trainer_id", QWEN.trainer)]
        if preset is SMOLLM2:
            # Do not leak an execution host's absolute cache path in exported artifacts.
            self.model.peft_config["default"].base_model_name_or_path = preset.repo
        self.model.save_pretrained(adapter, safe_serialization=True, save_embedding_layers=False)
        manifest = {"format_version": 1, "trainer_id": preset.trainer, "base_model": preset.repo, "revision": preset.revision}
        with zipfile.ZipFile(self.runtime.root / "artifact.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            for name in ("adapter_config.json", "adapter_model.safetensors"):
                archive.write(adapter / name, name)
        return {"validation_loss": val_loss, "perplexity": math.exp(min(20, val_loss)), "response_tokens": tokens,
                "training_samples": len(train), "validation_samples": len(validation), "device": str(self.runtime.device)}

    def evaluate(self):
        rows = read_rows(self.spec); loss, tokens = self.validation(rows)
        return {"loss": loss, "perplexity": math.exp(min(20, loss)), "response_tokens": tokens, "samples": len(rows)}

    def predict(self, payload):
        self.model.eval(); self.model.config.use_cache = True
        from .inference_contract import prepare_request
        profile = self.spec["snapshot"]["config"].get("inference")
        request = prepare_request(self.tokenizer, payload, profile)
        ids = torch.tensor([request["input_ids"]], device=self.runtime.device)
        generation = {}
        if request["constraint"]:
            generation = {"prefix_allowed_tokens_fn": request["constraint"], "eos_token_id": request["constraint"].eos_token_id}
        from transformers import StoppingCriteria, StoppingCriteriaList
        runtime = self.runtime
        class Cancelled(StoppingCriteria):
            def __call__(self, *args, **kwargs):
                return (runtime.root / "cancel.json").exists()
        with torch.no_grad():
            result = self.model.generate(input_ids=ids, attention_mask=torch.ones_like(ids), max_new_tokens=request["max_new_tokens"], do_sample=False,
                                         stopping_criteria=StoppingCriteriaList([Cancelled()]), **generation)
        self.runtime.check_stop()
        text = self.tokenizer.decode(result[0, ids.shape[1]:], skip_special_tokens=True)
        if request["constraint"]:
            if text not in profile["labels"]:
                raise ValueError("分类输出未满足部署标签约束")
            return {"text": text, "label": text}
        return {"text": text}
