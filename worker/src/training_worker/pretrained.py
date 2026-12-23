"""Approved pretrained checkpoints; runtime never downloads user-selected repositories."""
from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Pretrained:
    trainer: str
    name: str
    repo: str
    revision: str
    revision_field: str

    def cache(self):
        home = os.environ.get("HF_HOME")
        if not home:
            return None
        return Path(home) / "hub" / ("models--" + self.repo.replace("/", "--")) / "snapshots" / self.revision

    def ready(self):
        local = self.cache()
        return bool(local and all((local / name).is_file() for name in
                                  ("config.json", "tokenizer.json", "tokenizer_config.json", "model.safetensors")))


QWEN = Pretrained("qwen-lora-v1", "Qwen3-0.6B", "Qwen/Qwen3-0.6B",
                  "c1899de289a04d12100db370d81485cdf75e47ca", "qwen_revision")
SMOLLM2 = Pretrained("smollm2-lora-v1", "SmolLM2-135M-Instruct", "HuggingFaceTB/SmolLM2-135M-Instruct",
                     "12fd25f77366fa6b3b4b768ec3050bf629380bac", "smollm2_revision")
PRETRAINED = {entry.trainer: entry for entry in (QWEN, SMOLLM2)}
