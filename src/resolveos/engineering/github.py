"""Fixed-origin, append-only GitHub transport for dedicated CRM exports."""

import hashlib
import json
import re
from typing import Any

import httpx

from resolveos.core.errors import Failure
from resolveos.memory.contracts import safe
from resolveos.sandbox.workspace import EDITABLE, EXPORT, Files, Workspace

from .models import Details
from .target import Destination


class RetryLater(Failure):
    def __init__(self, delay: float):
        super().__init__(429, "github_rate_limit")
        self.delay = delay


def blobs(files: Files) -> dict[str, str]:
    def blob(text: str) -> str:
        data = text.encode()
        return hashlib.sha1(
            f"blob {len(data)}\0".encode() + data, usedforsecurity=False
        ).hexdigest()

    return {name: blob(data) for name, data in files.items()}


def oid(value: str) -> str:
    if not re.fullmatch("[a-f0-9]{40}", value):
        raise Failure(409, "invalid_remote_id")
    return value


class GitHub:
    def __init__(self, settings: Destination, transport: httpx.AsyncBaseTransport | None = None):
        if (
            not settings.enabled
            or settings.dry_run
            or not settings.token
            or not settings.token.get_secret_value().strip()
        ):
            raise Failure(403, "publication_disabled")
        self.cfg = settings
        self.slug = settings.owner + "/" + settings.repository
        self.transport = transport

    async def send(
        self,
        method: str,
        path: str,
        *,
        body: Details | None = None,
        missing: bool = False,
        params: Details | None = None,
    ) -> Any:
        assert self.cfg.token
        # A lost write response must go through reconciliation, never a retry loop.
        retries = self.cfg.retries if method == "GET" else 0
        async with httpx.AsyncClient(
            base_url=f"https://api.github.com/repos/{self.slug}/",
            transport=self.transport,
            timeout=self.cfg.timeout,
            follow_redirects=False,
            trust_env=False,
            headers={
                "Authorization": "Bearer " + self.cfg.token.get_secret_value(),
                "Accept": "application/vnd.github+json",
                "Accept-Encoding": "identity",
            },
        ) as client:
            for n in range(retries + 1):
                try:
                    async with client.stream(method, path, params=params, json=body) as response:
                        if response.status_code == 404 and missing:
                            return None
                        if response.status_code not in ((200,) if method == "GET" else (201,)):
                            if response.status_code >= 500 and n < retries:
                                continue
                            if (
                                method == "GET"
                                and response.status_code in (403, 429)
                                and response.headers.get("retry-after")
                            ):
                                from time import time

                                from resolveos.agent.quota import retry_after

                                raise RetryLater(
                                    retry_after(response.headers["retry-after"], time())
                                )
                            raise Failure(502, "github_status_" + str(response.status_code))
                        data = bytearray()
                        async for chunk in response.aiter_bytes():
                            if len(data) + len(chunk) > 512000:
                                raise Failure(502, "github_response_limit")
                            data.extend(chunk)
                        return json.loads(data)
                except (httpx.HTTPError, ValueError, RecursionError):
                    if n == retries:
                        raise Failure(502, "github_response_unknown") from None
        raise Failure(502, "github_unavailable")

    async def head(self, branch: str) -> str | None:
        ref = await self.send("GET", "git/ref/heads/" + branch, missing=True)
        if ref is None:
            return None
        if ref["ref"] != "refs/heads/" + branch or ref["object"]["type"] != "commit":
            raise Failure(409, "wrong_ref")
        return oid(ref["object"]["sha"])

    async def compare(self, sha: str, files: Files, *, parent: str | None = None) -> str:
        commit = await self.send("GET", "git/commits/" + oid(sha))
        if (
            commit["sha"] != sha
            or parent
            and [item["sha"] for item in commit["parents"]] != [parent]
        ):
            raise Failure(409, "wrong_commit")
        tree = oid(commit["tree"]["sha"])
        result = await self.send("GET", "git/trees/" + tree, params={"recursive": "1"})
        if result["sha"] != tree or result["truncated"] is not False:
            raise Failure(409, "invalid_tree")
        remote = {}
        for item in result["tree"]:
            if item["type"] == "tree" and item["mode"] == "040000":
                continue
            if item["type"] != "blob" or item["mode"] != "100644" or item["path"] in remote:
                raise Failure(409, "protected_tree")
            remote[item["path"]] = item["sha"]
        if set(files) != set(EXPORT) or remote != blobs(files):
            raise Failure(409, "remote_source_mismatch")
        return tree

    def pull(self, row: Details, branch: str, sha: str, *, created: bool = False) -> Details:
        n = row["number"]
        url = f"https://github.com/{self.slug}/pull/{n}"
        if (
            type(n) is not int
            or n <= 0
            or row["html_url"] != url
            or row["head"]["sha"] != sha
            or row["head"]["ref"] != branch
            or row["base"]["ref"] != self.cfg.base
            or row["base"].get("sha") != self.cfg.revision
            or (created and (row["draft"] is not True or row["state"] != "open"))
            or any(row[k]["repo"]["full_name"] != self.slug for k in ("head", "base"))
            or row["state"] not in ("open", "closed")
            or type(row["draft"]) is not bool
        ):
            raise Failure(409, "pull_mismatch")
        return dict(
            number=n, url=url, branch=branch, commit=sha, state=row["state"], draft=row["draft"]
        )

    async def publish(
        self, ws: Workspace, target: Details, preview: Details, *, reconcile: bool
    ) -> Details:
        branch = target["branch"]
        if (
            not re.fullmatch(self.cfg.prefix + r"/fix-[a-f0-9]{32}-[a-f0-9]{32}", branch)
            or branch == self.cfg.base
        ):
            raise Failure(403, "branch_not_allowed")
        parent = oid(self.cfg.revision)
        if await self.head(self.cfg.base) != parent:
            raise Failure(409, "remote_base_changed")
        base_tree = await self.compare(parent, ws.baseline)
        changes = sorted(k for k in ws.files if ws.files[k] != ws.baseline[k])
        if not changes or changes != preview["changed"] or not set(changes) <= set(EDITABLE):
            raise Failure(409, "invalid_change_set")
        safe(ws.diff())
        safe(json.dumps(preview))
        sha = await self.head(branch)
        existing = await self.send(
            "GET",
            "pulls",
            params=dict(
                state="all", head=self.cfg.owner + ":" + branch, base=self.cfg.base, per_page=2
            ),
        )
        if not isinstance(existing, list) or len(existing) > 1:
            raise Failure(409, "ambiguous_pull")
        if sha:
            await self.compare(sha, ws.files, parent=parent)
            if existing:
                return self.pull(existing[0], branch, sha)
            raise Failure(409, "branch_requires_reconciliation")
        if existing or reconcile:
            raise Failure(409, "outcome_unconfirmed")
        tree = await self.send(
            "POST",
            "git/trees",
            body=dict(
                base_tree=base_tree,
                tree=[
                    dict(path=p, type="blob", mode="100644", content=ws.files[p]) for p in changes
                ],
            ),
        )
        commit = await self.send(
            "POST",
            "git/commits",
            body=dict(
                message=preview["title"] + "\n\n" + branch, tree=oid(tree["sha"]), parents=[parent]
            ),
        )
        sha = oid(commit["sha"])
        await self.compare(sha, ws.files, parent=parent)
        if await self.head(self.cfg.base) != parent:
            raise Failure(409, "remote_base_changed")
        await self.send("POST", "git/refs", body=dict(ref="refs/heads/" + branch, sha=sha))
        if await self.head(branch) != sha or await self.head(self.cfg.base) != parent:
            raise Failure(409, "remote_changed")
        result = await self.send(
            "POST",
            "pulls",
            body=dict(
                head=branch,
                base=self.cfg.base,
                title=preview["title"],
                body=preview["body"],
                draft=True,
                maintainer_can_modify=False,
            ),
        )
        return self.pull(result, branch, sha, created=True)

    async def status(self, prior: Details) -> Details:
        path = "pulls/" + str(int(prior["number"]))
        row = await self.send("GET", path)
        result = self.pull(row, prior["branch"], oid(prior["commit"]))
        if result["number"] != prior["number"] or type(row["merged"]) is not bool:
            raise Failure(409, "pull_mismatch")
        result.update(merged=row["merged"])
        if "requested_reviewers" in row:
            result["review_requested"] = bool(row["requested_reviewers"])
        if row["merged"] and row.get("merge_commit_sha"):
            result["merge_commit"] = oid(row["merge_commit_sha"])
        reviews = await self.send("GET", path + "/reviews", params={"per_page": 100})
        result["reviews"] = [
            dict(
                id=int(x["id"]),
                reviewer=safe(x["user"]["login"])[:80],
                state=x["state"],
                current=x["commit_id"] == prior["commit"],
            )
            for x in reviews[:100]
            if x["state"] in {"APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING"}
        ]
        result["reviews_may_be_partial"] = len(reviews) >= 100
        try:
            checks = await self.send(
                "GET", "commits/" + prior["commit"] + "/check-runs", params={"per_page": 100}
            )
            result["checks"] = [
                dict(
                    id=int(x["id"]),
                    status=safe(x["status"])[:40],
                    conclusion=safe(x["conclusion"] or "")[:40],
                )
                for x in checks["check_runs"][:100]
            ]
            result["checks_may_be_partial"] = checks["total_count"] > len(result["checks"])
        except Failure as exc:
            if exc.code in ("github_rate_limit", "github_status_401", "github_status_429"):
                raise
            result["checks_unavailable"] = True
        return result
