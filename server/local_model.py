"""Runs the language model on your own graphics card: `uv run python local_model.py`

Needs two things in `../models`:
  llama/       llama.cpp, from https://github.com/ggml-org/llama.cpp/releases
  qwen3-8b/    Qwen3-8B-Q4_K_M.gguf, from https://huggingface.co/Qwen/Qwen3-8B-GGUF
"""

import subprocess
import sys
from pathlib import Path

models = Path(__file__).resolve().parents[1] / "models"

program = next((p for p in (models / "llama").rglob("llama-server*") if p.suffix in ("", ".exe")), None)
model = next((models / "qwen3-8b").glob("*.gguf"), None)
if not program or not model:
    sys.exit(__doc__)

sys.exit(
    subprocess.call(
        [
            program, "--model", model, "--alias", "qwen3-8b",
            "--host", "127.0.0.1", "--port", "8180",  # only for this computer
            "--gpu-layers", "all",
            "--ctx-size", "12288", "--parallel", "1",
            "--cache-type-k", "q8_0", "--cache-type-v", "q8_0",  # half the memory, so that it fits into 8 GB
            "--reasoning", "off",  # thinking out loud first would take much longer
        ]
    )
)  # fmt: skip
