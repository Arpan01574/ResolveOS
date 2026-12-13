"""Typed delivery-only HTTP observation inside the candidate's isolated network."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .docker import Docker, Infrastructure


class ReportScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    start: date
    end: date
    agent_id: UUID | None = None

    @model_validator(mode="after")
    def ordered(self) -> "ReportScope":
        if self.start >= self.end:
            raise ValueError("empty_window")
        return self


class Reading(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    scope: ReportScope
    request_id: UUID
    amount_minor: int = Field(strict=True, ge=0, lt=2**63)
    count: int = Field(strict=True, ge=0, lt=2**63)


# Only the approved report parameters cross this boundary. The measurement container
# receives no target values, repository mount, database credential or host access.
_PROBE = """
import json,os,httpx
from uuid import UUID
scope=json.loads(os.environ["REPORT_SCOPE"])
with httpx.Client(timeout=4,trust_env=False,follow_redirects=False) as client:
    with client.stream("GET","http://candidate:8100/api/v1/dashboard/collections",params=scope,headers={"X-CRM-Key":os.environ["CRM_API_KEY"],"Accept-Encoding":"identity"}) as response:
        if response.status_code!=200 or response.headers.get('content-encoding','identity')!='identity':
            raise ValueError("invalid response")
        data=bytearray()
        for part in response.iter_raw(4096):
            data.extend(part)
            if len(data)>32768:
                raise ValueError("oversized")
        row=json.loads(data)
        print(json.dumps(dict(scope=scope,request_id=str(UUID(response.headers["X-Request-ID"])),amount_minor=row["amount_minor"],count=row["count"])))
"""


def observe(docker: Docker, runner: str, key: str, scope: ReportScope) -> Reading:
    result = docker.restricted(
        "outcome",
        runner,
        network=True,
        env={"CRM_API_KEY": key, "REPORT_SCOPE": scope.model_dump_json(exclude_none=True)},
        command=("python", "-I", "-c", _PROBE),
    )
    if result.code or result.stdout_truncated or result.stderr_truncated:
        raise Infrastructure("missing_business_observation")
    try:
        reading = Reading.model_validate_json(result.stdout, strict=True)
    except ValidationError:
        raise Infrastructure("invalid_business_observation") from None
    if reading.scope != scope:
        raise Infrastructure("wrong_business_scope")
    return reading
