"""Verify actual restricted container streams without disclosing their content."""

from uuid import uuid4

from resolveos.sandbox.docker import CAP, Docker
from resolveos.sandbox.profiles import RUNNER

PROBE = """import os,sys
assert not {'GROQ_API_KEY','GITHUB_TOKEN','JWT_SECRET','DATABASE_URL'}.intersection(os.environ)
sys.stdout.write('A'*400000)
sys.stderr.write('B'*400000)
"""


def main():
    identity = uuid4()
    docker = Docker(identity, 30)
    docker.start()
    try:
        streams = docker.restricted(
            "bounded", RUNNER, network=False, command=("python", "-I", "-c", PROBE)
        )
        assert streams.stdout_truncated and streams.stderr_truncated
        assert streams.stdout == "A" * CAP and streams.stderr == "B" * CAP
    finally:
        assert docker.cleanup()
    print(identity, "retained bytes per stream", CAP, "scoped cleanup confirmed")


if __name__ == "__main__":
    main()
