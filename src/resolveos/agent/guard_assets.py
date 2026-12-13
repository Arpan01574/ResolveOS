"""Offline trust anchors for the official Meta checkpoint. Download only on explicit request."""

import hashlib
import os
import tempfile
from pathlib import Path

import httpx

MODEL = "meta-llama/Llama-Prompt-Guard-2-86M"
REVISION = "a8ded8e697ce7c355e395a0df51f94adb4a2fd27"
DIRECTORY = (
    Path(os.environ.get("RESOLVEOS_PROMPT_GUARD_CACHE", ".resolve_cache/prompt_guard")) / REVISION
)
# Official repository blob IDs for small files and SHA-256 for LFS payloads.
FILES = {
    "config.json": (871, "523fd77f2094749c94c3cec5f1230508c54d71d5"),
    "tokenizer_config.json": (19674, "58c511edbc1ccdea19453c3a8ecd838fd42bc917"),
    "special_tokens_map.json": (286, "2c9cb07c8fdeeb5ac3ceafb170592e990b204dcd"),
    "tokenizer.json": (
        16351353,
        "3e7e96867c2acdd575f0862c74822e05d1d15b93d9d9a4a2144b1ce83ae3339f",
    ),
    "model.safetensors": (
        1115268200,
        "e72017dbbe89c1232dcbc4a74ce0c389db5b468c42afd05850347b2a8c5f6b09",
    ),
}


def verify(path: Path, name: str) -> None:
    size, expected = FILES[name]
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        raise ValueError("guard_asset_size")
    h = hashlib.sha256() if len(expected) == 64 else hashlib.sha1(f"blob {size}\0".encode())
    with path.open("rb") as src:
        while data := src.read(1024 * 1024):
            h.update(data)
    if h.hexdigest() != expected:
        raise ValueError("guard_asset_integrity")


def prepare() -> None:
    from dotenv import dotenv_values
    from huggingface_hub import get_token

    token = get_token() or dotenv_values(".env", interpolate=False).get("HF_TOKEN")
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=90, trust_env=False, follow_redirects=False) as client:
        for name, (size, _) in FILES.items():
            target = DIRECTORY / name
            if target.exists():
                verify(target, name)
                continue
            if not token:
                raise SystemExit("Use hf auth login with approved Meta model access.")
            # Never forward the gated credential to a redirected storage host.
            url = httpx.URL(f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}")
            temp: Path | None = None
            try:
                for _ in range(6):
                    if url.scheme != "https" or not (
                        url.host == "huggingface.co"
                        or url.host.endswith((".huggingface.co", ".hf.co"))
                    ):
                        raise ValueError("untrusted_redirect")
                    headers = (
                        {"Authorization": "Bearer " + token} if url.host == "huggingface.co" else {}
                    )
                    with client.stream("GET", url, headers=headers) as response:
                        if response.is_redirect:
                            url = url.join(response.headers["location"])
                            continue
                        if (
                            response.status_code in {401, 403}
                            and response.headers.get("x-error-code") == "GatedRepo"
                        ):
                            raise SystemExit(
                                f"HTTP {response.status_code} GatedRepo. Confirm access for the token's account at https://huggingface.co/{MODEL}"
                            )
                        if response.status_code != 200:
                            raise SystemExit(
                                f"Model access failed with HTTP {response.status_code} for {name}"
                            )
                        with tempfile.NamedTemporaryFile(dir=DIRECTORY, delete=False) as dst:
                            temp = Path(dst.name)
                            for part in response.iter_bytes(1024 * 1024):
                                if dst.tell() + len(part) > size:
                                    raise ValueError("guard_asset_size")
                                dst.write(part)
                    verify(temp, name)
                    os.replace(temp, target)
                    print("Verified", name, size, flush=True)
                    break
                else:
                    raise ValueError("redirect_limit")
            finally:
                if temp:
                    temp.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        prepare()
    except Exception as error:
        raise SystemExit(f"Prompt Guard preparation failed ({type(error).__name__})") from None
