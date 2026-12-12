import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime

correlation: ContextVar[str | None] = ContextVar("request", default=None)


def configure(level: str) -> logging.Logger:
    logger = logging.getLogger("resolveos.requests")
    logger.setLevel(level)
    logger.propagate = False
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler())
    ops = logging.getLogger("resolveos.memory")
    ops.setLevel(level)
    ops.propagate = False
    if not ops.handlers:
        ops.addHandler(logging.StreamHandler())
    return logger


def record(logger: logging.Logger, status: int, **fields: object) -> None:
    level = logging.ERROR if status >= 500 else logging.INFO
    logger.log(
        level,
        json.dumps(
            dict(
                timestamp=datetime.now(UTC).isoformat(),
                level=logging.getLevelName(level),
                status=status,
                **fields,
            )
        ),
    )
