class Failure(Exception):
    """An application error with a public, fixed code."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def category(code: str, status: int) -> str:
    """Stable coarse categories alongside the original public domain codes."""
    if "unknown_outcome" in code or "outcome_unknown" in code:
        return "UNKNOWN_OUTCOME"
    if "stale" in code or code in {"lost_lease", "authority_changed", "ownership_changed"}:
        return "STALE_VERSION"
    if "budget" in code or "quota" in code:
        return "BUDGET_EXHAUSTED"
    if "timeout" in code or status in {408, 504}:
        return "TIMEOUT"
    if "cancel" in code:
        return "CANCELLED"
    if code == "verification_failed":
        return "VERIFICATION_FAILED"
    if code == "provider_unavailable":
        return "PROVIDER_UNAVAILABLE"
    return {
        401: "AUTHENTICATION_ERROR",
        403: "PERMISSION_DENIED",
        404: "RESOURCE_NOT_FOUND",
        409: "CONFLICT",
        429: "RATE_LIMITED",
        502: "INFRASTRUCTURE_ERROR",
        503: "INFRASTRUCTURE_ERROR",
    }.get(status, "INTERNAL_ERROR" if status >= 500 else "VALIDATION_ERROR")
