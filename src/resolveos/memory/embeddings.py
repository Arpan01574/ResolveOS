"""Pinned Sentence Transformers encoder using the publisher's CPU ONNX export."""

import asyncio
import hashlib
from importlib import import_module
from math import isfinite
from pathlib import Path
from threading import Lock
from typing import Any, Protocol
from urllib.request import urlopen

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
FILES = {
    "onnx/model.onnx": (
        "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
        90405214,
    ),
    "tokenizer.json": ("be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037", 466247),
}
ROOT = Path(".resolve_cache") / REVISION
DIMENSION = 384
BATCH = 16


class Unavailable(Exception):
    """Fixed diagnostic code safe for telemetry."""


class Provider(Protocol):
    model: str

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


def validated(rows: list[list[float]], count: int) -> list[list[float]]:
    if len(rows) != count or any(
        len(v) != DIMENSION
        or not all(isfinite(x) for x in v)
        or not 0.99 < sum(x * x for x in v) < 1.01
        for v in rows
    ):
        raise Unavailable("invalid_vector")
    return rows


def checked(name: str, *, download: bool = False) -> bytes:
    fingerprint, size = FILES[name]
    path = ROOT / Path(name).name
    if download and not path.exists():
        with urlopen(
            f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}", timeout=90
        ) as response:
            data = response.read(size + 1)
        if hashlib.sha256(data).hexdigest() != fingerprint:
            raise Unavailable("download_digest")
        ROOT.mkdir(exist_ok=True, parents=True)
        temp = path.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(path)
    if not path.is_file():
        raise Unavailable("missing_model")
    if path.stat().st_size != size:
        raise Unavailable("size_mismatch")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != fingerprint:
        raise Unavailable("model_digest")
    return data


def prepare() -> None:
    for name in FILES:
        checked(name, download=True)


class Local:
    name = "MiniLM WordPiece (including special tokens)"
    model = MODEL + "@" + REVISION + "/mean-l2-v1"

    def __init__(self) -> None:
        self.lock = Lock()
        self.session: Any = None
        self.tokenizer: Any = None

    def load(self) -> None:
        if self.session is not None:
            return
        runtime = import_module("onnxruntime")
        tokenizer = import_module("tokenizers").Tokenizer.from_str(
            checked("tokenizer.json").decode()
        )
        tokenizer.no_padding()
        tokenizer.no_truncation()
        opts = runtime.SessionOptions()
        opts.intra_op_num_threads = 2
        session = runtime.InferenceSession(
            checked("onnx/model.onnx"), opts, providers=["CPUExecutionProvider"]
        )
        if session.get_outputs()[0].shape[-1] != DIMENSION:
            raise Unavailable("wrong_dimension")
        self.tokenizer, self.session = tokenizer, session

    def count(self, value: str) -> int:
        with self.lock:
            self.load()
            return len(self.tokenizer.encode(value).ids)

    def infer(self, texts: list[str]) -> list[list[float]]:
        with self.lock:
            self.load()
            np = import_module("numpy")
            # Pool every window for long historical messages, without truncation.
            windows: list[tuple[int, list[int]]] = []
            for i, encoded in enumerate(
                self.tokenizer.encode_batch(texts, add_special_tokens=False)
            ):
                tokens = encoded.ids
                if not tokens:
                    raise Unavailable("empty_tokens")
                for j in range(0, len(tokens), 254):
                    windows.append((i, [101, *tokens[j : j + 254], 102]))
            result = np.zeros((len(texts), DIMENSION))
            for start in range(0, len(windows), BATCH):
                part = windows[start : start + BATCH]
                ids = np.zeros((len(part), max(len(t) for _, t in part)), dtype=np.int64)
                mask = np.zeros_like(ids)
                for j, (_, t) in enumerate(part):
                    ids[j, : len(t)] = t
                    mask[j, : len(t)] = 1
                hidden = self.session.run(
                    None,
                    {
                        "input_ids": ids,
                        "attention_mask": mask,
                        "token_type_ids": np.zeros_like(ids),
                    },
                )[0]
                for j, (index, t) in enumerate(part):
                    result[index] += hidden[j, : len(t)].sum(axis=0)
            return validated(
                (result / np.linalg.norm(result, axis=1, keepdims=True)).tolist(), len(texts)
            )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not 1 <= len(texts) <= BATCH or any(not x.strip() or len(x) > 10000 for x in texts):
            raise Unavailable("input_bounds")
        try:
            return await asyncio.to_thread(self.infer, texts)
        except Unavailable:
            raise
        except ImportError as exc:
            raise Unavailable("runtime_unavailable") from exc
        except Exception as exc:
            raise Unavailable("inference_failure") from exc


LOCAL = Local()
