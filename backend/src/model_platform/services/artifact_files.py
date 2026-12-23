import hashlib
import io
import json
import struct
import zipfile

from ..errors import Problem
from .assets import LORA_TRAINERS, SMOLLM2_REPO, SMOLLM2_REVISION, SMOLLM2_TRAINER

MAX_ARTIFACT = 64 * 1024 * 1024


def validate_artifact(content, trainer_id):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            allowed = {"manifest.json", "weights.safetensors", "adapter_config.json", "adapter_model.safetensors"}
            if not infos or len(infos) > 4 or len({i.filename for i in infos}) != len(infos) or any(i.filename not in allowed or i.file_size > MAX_ARTIFACT for i in infos) or sum(i.file_size for i in infos) > MAX_ARTIFACT:
                raise ValueError("entries")
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("trainer_id") != trainer_id or manifest.get("format_version") != 1:
                raise ValueError("manifest")
            if trainer_id == SMOLLM2_TRAINER and (manifest.get("base_model"), manifest.get("revision")) != (SMOLLM2_REPO, SMOLLM2_REVISION):
                raise ValueError("base model")
            required = {"adapter_config.json", "adapter_model.safetensors"} if trainer_id in LORA_TRAINERS else {"weights.safetensors"}
            if not required.issubset(archive.namelist()):
                raise ValueError("weights")
            # 控制端只检查有界文件结构，模型张量由隔离的 Worker 加载。
            for name in required:
                raw = archive.read(name)
                if name.endswith(".json"):
                    config = json.loads(raw)
                    if config.get("peft_type") != "LORA" or config.get("auto_mapping") or config.get("r", 0) not in {4, 8, 16}:
                        raise ValueError("adapter config")
                    if trainer_id == SMOLLM2_TRAINER and (
                        config.get("base_model_name_or_path") != SMOLLM2_REPO or config.get("task_type") != "CAUSAL_LM"
                        or config.get("bias", "none") != "none"
                        or sorted(config.get("target_modules") or []) != ["q_proj", "v_proj"]
                        or any(config.get(key) for key in ("modules_to_save", "use_dora", "use_rslora", "use_qalora",
                                "rank_pattern", "alpha_pattern", "layer_replication", "target_parameters",
                                "trainable_token_indices", "megatron_config", "loftq_config", "eva_config",
                                "corda_config", "arrow_config", "alora_invocation_tokens", "fan_in_fan_out",
                                "lora_bias", "layers_to_transform", "exclude_modules", "layers_pattern"))
                    ):
                        raise ValueError("adapter lightweight contract")
                else:
                    if len(raw) < 8:
                        raise ValueError("tensor")
                    length = struct.unpack("<Q", raw[:8])[0]
                    if length > min(1024 * 1024, len(raw) - 8):
                        raise ValueError("tensor header")
                    json.loads(raw[8:8 + length])
            return hashlib.sha256(content).hexdigest()
    except (ValueError, KeyError, TypeError, zipfile.BadZipFile, struct.error, UnicodeError):
        raise Problem(422, "INVALID_ARTIFACT", "模型产物不符合安全格式") from None
