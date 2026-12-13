"""Operator-only GitHub configuration. Preview is the default."""

from uuid import UUID

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from resolveos.core.errors import Failure

from .models import Details


class Destination(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RESOLVEOS_GITHUB_",
        extra="ignore",
        hide_input_in_errors=True,
        env_ignore_empty=True,
    )
    enabled: bool = False
    dry_run: bool = True
    organization: UUID | None = None
    publisher: UUID | None = None
    owner: str = Field("", pattern="^$|^[a-zA-Z0-9][a-zA-Z0-9-]{0,38}$")
    repository: str = Field("", pattern="^$|^[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}$")
    base: str = Field("main", pattern="^[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}$")
    revision: str = Field("", pattern="^$|^[0-9a-f]{40}$")
    prefix: str = Field("resolveos", pattern="^[a-z][a-z0-9_-]{1,23}$")
    timeout: int = Field(10, ge=1, le=30)
    retries: int = Field(0, ge=0, le=2)
    token: SecretStr | None = Field(None, repr=False, exclude=True)

    def target(self, org: UUID, issue: UUID, attempt: UUID) -> Details:
        if self.enabled and (
            not self.owner
            or not self.repository
            or not self.revision
            or self.organization != org
            or not self.publisher
        ):
            raise Failure(403, "github_target_unavailable")
        return dict(
            mode="publish" if self.enabled and not self.dry_run else "preview",
            owner=self.owner,
            repository=self.repository,
            base=self.base,
            revision=self.revision,
            branch=f"{self.prefix}/fix-{issue.hex}-{attempt.hex}",
            publisher=str(self.publisher or ""),
        )


def destination() -> Destination:
    try:
        return Destination()
    except ValidationError:
        raise Failure(409, "invalid_github_config") from None
