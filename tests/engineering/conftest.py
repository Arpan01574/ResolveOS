import pytest

from resolveos.sandbox.workspace import digest, snapshot
from tests.memory.conftest import stores as stores


@pytest.fixture
def enrolled(stores, tmp_path, monkeypatch):
    store = stores()
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path))
    monkeypatch.setenv("RESOLVEOS_ENGINEERING_ORG", str(store.organization_id))
    monkeypatch.setenv("RESOLVEOS_ENGINEERING_BASELINE", digest(snapshot()))
    monkeypatch.setenv("RESOLVEOS_GITHUB_ENABLED", "false")
    monkeypatch.setenv("RESOLVEOS_GITHUB_DRY_RUN", "true")
    return store
