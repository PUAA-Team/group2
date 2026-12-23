"""Pre-populate one trusted public safetensors model for a Worker, never during a job."""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker" / "src"))
from training_worker.pretrained import SMOLLM2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True, help="Worker --model-cache 或 HF_HOME 路径")
    home = parser.parse_args().cache_dir.expanduser().resolve()
    os.environ.update(HF_HOME=str(home), HF_HUB_DISABLE_IMPLICIT_TOKEN="1")
    from huggingface_hub import snapshot_download

    folder = snapshot_download(
        SMOLLM2.repo, revision=SMOLLM2.revision, token=False, cache_dir=home / "hub",
        allow_patterns=["config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json",
                        "special_tokens_map.json", "model.safetensors", "vocab.json", "merges.txt"],
        max_workers=2,
    )
    if Path(folder).name != SMOLLM2.revision or not SMOLLM2.ready():
        raise RuntimeError("固定公开模型缓存不完整")
    print(f"{SMOLLM2.name} ready at {folder}. Refresh the approved Worker inventory.")


if __name__ == "__main__":
    main()
