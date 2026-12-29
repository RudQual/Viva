"""Search by meaning: a small neural network turns a text into 384 numbers.

Texts that mean something similar get similar numbers, even when they share no word. "Kept away from strangers"
and `gate(req, res)` can meet here, which search by words will never see.
"""

import threading
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import onnxruntime
from tokenizers import Tokenizer

from viva.sources.passages import Passage

SIZE = 384
MAX_TOKENS = 512  # the network was made for this much. The rest of a longer text isn't seen
_QUESTION = "Represent this sentence for searching relevant passages: "  # the model was trained with these words


def describe(passage: Passage) -> str:
    """What the network gets to read. What the file is for raised the top 10 from 55% to 68%."""
    return f"{passage.path} {passage.title}. {passage.about}\n{passage.text}"


class Meaning:
    def __init__(self, folder: Path, threads: int = 0):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self._network = onnxruntime.InferenceSession(folder / "model.onnx", options, ["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._network.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.enable_padding()
        self._lock = threading.Lock()

    def _numbers(self, texts: Sequence[str]) -> np.ndarray:
        with self._lock:
            tokens = self._tokenizer.encode_batch(list(texts))
        feed = {
            "input_ids": np.array([t.ids for t in tokens], dtype=np.int64),
            "attention_mask": np.array([t.attention_mask for t in tokens], dtype=np.int64),
            "token_type_ids": np.array([t.type_ids for t in tokens], dtype=np.int64),
        }
        first = self._network.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0][:, 0]
        # Every vector gets length 1. Then "how similar" is one multiplication and one sum
        return (first / np.linalg.norm(first, axis=1, keepdims=True)).astype(np.float32)

    def question(self, text: str) -> np.ndarray:
        return self._numbers([_QUESTION + text])[0]

    def passages(self, passages: Sequence[Passage], batch: int = 16) -> np.ndarray:
        """One row for every passage."""
        texts = [describe(p) for p in passages]
        result = np.zeros((len(texts), SIZE), dtype=np.float32)
        # Similar lengths together: a short text in a batch with a long one costs as much as the long one
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        for start in range(0, len(order), batch):
            rows = order[start : start + batch]
            result[rows] = self._numbers([texts[i] for i in rows])
        return result


def nearest(question: np.ndarray, passages: np.ndarray, count: int = 10) -> list[int]:
    """The passages that mean the most similar thing, best first."""
    return [int(i) for i in np.argsort(-(passages @ question), kind="stable")[:count]]
