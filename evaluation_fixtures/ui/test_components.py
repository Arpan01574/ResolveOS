"""Explicit optional-NiceGUI checks. Browser journeys run separately."""

import httpx
import pytest

from resolveos.ui.client import Broker, Problem
from resolveos.ui.engineering import lines
from resolveos.ui.parts import human, tint
from resolveos.ui.security import allowed_frame


@pytest.mark.parametrize(
    "value,ok",
    [
        ('42["event",{"client_id":"a"}]', True),
        ('42["event",{"client_id":"b"}]', False),
        ('42["handshake",{"client_id":"b"}]', False),
        ('42["log",{"client_id":"a"}]', False),
        ('42["event",{}]', False),
        ("3", True),
    ],
)
def test_frames(value, ok):
    assert allowed_frame(value, "a") == ok


def test_diff():
    rows = lines("@@ -8,2 +8,2 @@\n-a\n+<script>\n keep")
    assert rows[1][0] == "remove" and rows[2][0] == "add"
    assert rows[2][1].endswith("+<script>") and rows[3][1].split() == ["9", "9", "keep"]
    assert tint("INFRASTRUCTURE_ERROR") != "good" and human("TIMED_OUT") == "Timed out"


async def test_uncertain_write_is_never_replayed():
    count = 0

    def transport(req):
        nonlocal count
        count += 1
        raise httpx.ReadTimeout("sensitive")

    b = Broker(transport=httpx.MockTransport(transport))
    async with b.http:
        with pytest.raises(Problem) as exc:
            await b.login("user@example.org", "irrelevant")
        assert count == 1 and "sensitive" not in exc.value.message
        with pytest.raises(ValueError):
            await b.request("bad", "https://example.org")
