import json
from pathlib import Path
from uuid import uuid4

import pytest

from resolveos.sandbox.workspace import PATCH_LIMIT, Workspace, bounded, digest, root, snapshot


def test_default_artifact_store(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RESOLVEOS_ARTIFACTS", raising=False)
    assert root() == tmp_path / ".local-tools/artifacts"
    assert root().is_dir()
    assert not (tmp_path / "sandbox_artifacts").exists()


def test_existing_store_and_explicit_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RESOLVEOS_ARTIFACTS", raising=False)
    previous = tmp_path / "sandbox_artifacts"
    previous.mkdir()
    assert root() == previous
    assert not (tmp_path / ".local-tools").exists()
    custom = tmp_path / "operator"
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(custom))
    assert root() == custom


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path))
    return Workspace.create(uuid4())


def test_snapshot(ws):
    assert ws.metadata()["baseline_digest"] == digest(snapshot())
    assert ws.inspect("files")["files"] == sorted(snapshot())
    assert all(
        "evaluation" not in name and ".git" not in name and ".env" not in name for name in ws.files
    )
    assert "SETTLED" in ws.inspect("read", "business_docs/operations.md")["text"]
    assert ws.inspect("search", "collections")["hits"]
    assert ws.inspect("search", "e")["truncated"]
    ws.discard()
    assert json.loads((ws.folder / "workspace.json").read_text())["baseline_digest"] == digest(
        snapshot()
    )
    with pytest.raises(ValueError):
        Workspace.load(ws.id)


@pytest.mark.parametrize(
    "fixture", ["reference_patches/001", "reference_patches/002", "failed_patch_examples/partial"]
)
def test_independent(ws, fixture):
    before = snapshot()
    peer = Workspace.create()
    ws.apply(Path("evaluation_fixtures/crm/" + fixture + ".json").read_bytes())
    assert Workspace.load(ws.id).files != before
    assert "analytics.py" in ws.inspect("diff")["text"]
    assert Workspace.load(peer.id).files == snapshot() == before
    ws.discard()
    assert Workspace.create().files == before


@pytest.mark.parametrize(
    "name",
    [
        "../pyproject.toml",
        "/etc/passwd",
        "C:/Windows/file",
        "..\\bad",
        "collection_crm/../config.py",
        ".env",
        "tests/test_window.py",
        "collection_crm/config.py",
        "Dockerfile",
        "evaluation_fixtures/crm/verifier.py",
    ],
)
def test_denied(ws, name):
    with pytest.raises(ValueError):
        ws.inspect("read", name) if name not in ws.files else ws.inspect("read", "../" + name)
    with pytest.raises(ValueError):
        ws.apply(json.dumps(dict(edits=[dict(path=name, before="a", after="b")])).encode())


def test_atomic(ws):
    change = dict(path="collection_crm/analytics.py", before="class Window", after="class Other")
    for data in (
        b"x" * (PATCH_LIMIT + 1),
        b"\x00",
        b"{}",
        json.dumps(dict(edits=[change, change])).encode(),
        json.dumps(dict(edits=[change | dict(after="\x00")])).encode(),
    ):
        with pytest.raises(ValueError):
            ws.apply(data)
        assert Workspace.load(ws.id).files == snapshot()
    ws.apply(json.dumps(dict(edits=[change | dict(after="x" * 13000)])).encode())
    assert ws.inspect("read", change["path"])["truncated"]


def test_link(ws, tmp_path):
    import os

    target = ws.folder / "workspace.json"
    link = tmp_path / "link"
    try:
        link.symlink_to(target)
    except OSError:
        os.link(target, link)
    with pytest.raises(ValueError):
        bounded(link, 1000000)
