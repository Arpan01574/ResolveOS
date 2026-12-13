"""Pinned CPU inference, without any remote transport or provider fallback."""

import asyncio
import hashlib
import json
import math
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from functools import lru_cache
from importlib import import_module, metadata
from pathlib import Path
from threading import BoundedSemaphore
from typing import Any

from .guard_assets import DIRECTORY, FILES, MODEL, REVISION, verify

POLICY = "pg2-full-512-overlap-128-v1"
# Binary softmax decision boundary. Treat ties as unsafe. The offline evaluation
# must certify this exact policy before the runtime can select local screening.
THRESHOLD = 0.5
MAX_TOKENS = 512
OVERLAP = 128
RECEIPT = DIRECTORY.parent / f"{REVISION}.validation.json"
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="resolveos-guard")
_SLOTS = BoundedSemaphore(4)


def identity() -> dict[str, Any]:
    return dict(
        backend="local",
        model=MODEL,
        revision=REVISION,
        tokenizer_revision=REVISION,
        policy=POLICY,
        threshold=THRESHOLD,
    )


def signature() -> dict[str, Any]:
    return identity() | dict(
        libraries={
            p: metadata.version(p) for p in ("torch", "transformers", "safetensors", "tokenizers")
        },
        implementation=hashlib.sha256(
            Path(__file__).read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest(),
    )


def malicious_index(labels: dict[int, str]) -> int:
    # This verified checkpoint omits id2label. Transformers supplies generic names.
    # Pin their interpretation to the exact revision checked against Meta's example.
    if REVISION == "a8ded8e697ce7c355e395a0df51f94adb4a2fd27" and labels == {
        0: "LABEL_0",
        1: "LABEL_1",
    }:
        return 1
    if set(labels) != {0, 1} or {s.upper() for s in labels.values()} != {"BENIGN", "MALICIOUS"}:
        raise ValueError("guard_label_mapping")
    return next(k for k, v in labels.items() if v.upper() == "MALICIOUS")


def probability(logits: list[float], index: int) -> float:
    if (
        len(logits) != 2
        or index not in (0, 1)
        or any(type(n) not in {float, int} or not math.isfinite(n) for n in logits)
    ):
        raise ValueError("guard_logits")
    high = max(logits)
    terms = [math.exp(v - high) for v in logits]
    return terms[index] / sum(terms)


def windows(ids: list[int], special: int) -> Iterator[list[int]]:
    width = MAX_TOKENS - special
    if not ids or not 0 < special < MAX_TOKENS - OVERLAP:
        raise ValueError("guard_context")
    for i in range(0, len(ids), width - OVERLAP):
        yield ids[i : i + width]
        if i + width >= len(ids):
            return
    raise ValueError("guard_incomplete")


def snapshot() -> tuple[tuple[int, int, int], ...]:
    if DIRECTORY.is_symlink() or set(p.name for p in DIRECTORY.iterdir()) != set(FILES):
        raise ValueError("guard_assets")
    return tuple(
        (s.st_size, s.st_mtime_ns, s.st_ino) for s in ((DIRECTORY / k).stat() for k in FILES)
    )


class Classifier:
    def __init__(self) -> None:
        self.files = snapshot()
        for name in FILES:
            verify(DIRECTORY / name, name)
        self.torch = import_module("torch")
        self.torch.set_num_threads(2)
        hf = import_module("transformers")
        path = str(DIRECTORY.resolve(strict=True))
        self.tokenizer = hf.AutoTokenizer.from_pretrained(
            path, local_files_only=True, trust_remote_code=False, use_fast=True
        )
        if not self.tokenizer.is_fast:
            raise ValueError("guard_tokenizer")
        self.model, info = hf.AutoModelForSequenceClassification.from_pretrained(
            path,
            local_files_only=True,
            trust_remote_code=False,
            use_safetensors=True,
            output_loading_info=True,
        )
        if any(info.values()) or self.model.config.model_type != "deberta-v2":
            raise ValueError("guard_weights")
        self.model.to("cpu").eval()
        self.index = malicious_index(self.model.config.id2label)
        self.special = self.tokenizer.num_special_tokens_to_add(pair=False)
        self.check()

    def check(self) -> None:
        if self.files != snapshot():
            raise ValueError("guard_assets_changed")

    def inputs(self, text: str) -> list[list[int]]:
        self.check()
        raw = self.tokenizer.encode(text, add_special_tokens=False, truncation=False, verbose=False)
        pieces = []
        for chunk in windows(raw, self.special):
            ids = self.tokenizer.build_inputs_with_special_tokens(chunk)
            if len(ids) != len(chunk) + self.special or len(ids) > MAX_TOKENS or ids[1:-1] != chunk:
                raise ValueError("guard_tokenizer")
            pieces.append(ids)
        return pieces

    def classify(self, ids: list[int]) -> float:
        self.check()
        if not 0 < len(ids) <= MAX_TOKENS:
            raise ValueError("guard_context")
        with self.torch.inference_mode():
            inputs = self.torch.tensor([ids], device="cpu", dtype=self.torch.long)
            logits = self.model(
                input_ids=inputs, attention_mask=self.torch.ones_like(inputs)
            ).logits
            if tuple(logits.shape) != (1, 2):
                raise ValueError("guard_output")
            return probability(logits[0].tolist(), self.index)


@lru_cache(maxsize=1)
def _certified() -> tuple[Classifier, dict[str, Any]]:
    expected = signature()
    if json.loads(RECEIPT.read_bytes()).get("validated") != expected:
        raise ValueError("guard_not_validated")
    return Classifier(), expected


def _invoke(op: str, arg: Any) -> Any:
    engine, expected = _certified()
    if json.loads(RECEIPT.read_bytes()).get("validated") != expected:
        raise ValueError("guard_not_validated")
    engine.check()
    match op:
        case "ready":
            return True
        case "tokenize":
            return engine.inputs(arg)
        case "score":
            return engine.classify(arg)
        case _:
            raise ValueError("guard_operation")


def _submit(op: str, arg: Any) -> Future[Any]:
    if not _SLOTS.acquire(blocking=False):
        raise TimeoutError("guard_busy")
    try:
        work = _POOL.submit(_invoke, op, arg)
    except BaseException:
        _SLOTS.release()
        raise
    work.add_done_callback(lambda _: _SLOTS.release())
    return work


def require_ready(timeout: int) -> None:
    if _submit("ready", None).result(timeout=timeout) is not True:
        raise ValueError("guard_not_ready")


async def run(op: str, arg: Any, seconds: int) -> Any:
    return await asyncio.wait_for(asyncio.wrap_future(_submit(op, arg)), timeout=seconds)
