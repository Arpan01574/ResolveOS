"""Docker CLI transport with bounded pipe readers and scoped teardown."""

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import BinaryIO
from uuid import UUID

CAP = 256 * 1024
LABEL = "dev.resolveos.execution"


@dataclass(frozen=True)
class Output:
    code: int
    stdout: str
    stderr: str
    stdout_truncated: bool = False
    stderr_truncated: bool = False


class Infrastructure(Exception):
    """Only supply a fixed diagnostic category."""


def _read(stream: BinaryIO, data: bytearray) -> None:
    with stream:
        while chunk := stream.read(16384):
            data.extend(chunk[: max(0, CAP + 1 - len(data))])


def capture(argv: list[str], timeout: float, env: dict[str, str]) -> Output:
    process = subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env
    )
    buffers = [bytearray(), bytearray()]
    readers = []
    for stream, buf in zip((process.stdout, process.stderr), buffers, strict=True):
        thread = threading.Thread(target=_read, args=(stream, buf), daemon=True)
        thread.start()
        readers.append(thread)
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        raise TimeoutError from None
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        for reader in readers:
            reader.join(timeout=2)
    a, b = buffers
    return Output(
        process.returncode,
        a[:CAP].decode(errors="replace"),
        b[:CAP].decode(errors="replace"),
        len(a) > CAP,
        len(b) > CAP,
    )


class Docker:
    def __init__(self, execution: UUID, timeout: int):
        self.label = f"{LABEL}={execution}"
        self.network = "ros-" + execution.hex
        self.deadline = time.monotonic() + timeout
        self.started = False
        self.probe_running = False

    def command(self, *args: str, env: dict[str, str] | None = None, strict: bool = True) -> Output:
        docker = shutil.which("docker")
        if not docker:
            raise Infrastructure("docker_cli_missing")
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        output = capture([docker, *args], remaining, dict(os.environ) | (env or {}))
        if strict and output.code:
            raise Infrastructure("docker_" + args[0] + "_failed")
        return output

    def start(self) -> None:
        self.command("info", "--format", "{{.ServerVersion}}")
        self.started = True

    def restricted(
        self,
        name: str,
        image: str,
        *,
        network: bool,
        env: dict[str, str] | None = None,
        options: tuple[str, ...] = (),
        command: tuple[str, ...] = (),
        strict: bool = True,
    ) -> Output:
        return self.command(
            "run",
            "--pull=never",
            "--label",
            self.label,
            "--name",
            self.network + "-" + name,
            "--network",
            self.network if network else "none",
            "--user",
            "10001:10001",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,noexec,size=64m",
            "--cap-drop=ALL",
            "--security-opt",
            "no-new-privileges",
            "--cpus=1",
            "--memory=512m",
            "--memory-swap=512m",
            "--pids-limit=128",
            "--log-driver=none",
            # Override proxy defaults that a Docker client config may inject.
            *(
                f"--env={name}="
                for name in (
                    "HTTP_PROXY",
                    "HTTPS_PROXY",
                    "ALL_PROXY",
                    "FTP_PROXY",
                    "NO_PROXY",
                    "http_proxy",
                    "https_proxy",
                    "all_proxy",
                    "ftp_proxy",
                    "no_proxy",
                )
            ),
            *(f"--env={k}" for k in (env or {})),
            *options,
            image,
            *command,
            env=env,
            strict=strict,
        )

    def resources(self, network: bool) -> list[str]:
        prefix = ("network", "ls", "--no-trunc", "-q") if network else ("ps", "--no-trunc", "-aq")
        out = self.command(*prefix, "--filter", "label=" + self.label)
        ids = out.stdout.split()
        if out.stdout_truncated or any(not re.fullmatch(r"[a-f0-9]{64}", i) for i in ids):
            raise Infrastructure("invalid_inventory")
        return ids

    def cleanup(self) -> bool:
        self.deadline = time.monotonic() + 25
        try:
            for network in (False, True):
                ids = self.resources(network)
                if ids:
                    self.command(*(("network", "rm") if network else ("rm", "-fv")), *ids)
                if self.resources(network):
                    return False
        except (OSError, Infrastructure, subprocess.SubprocessError):
            return False
        return True
