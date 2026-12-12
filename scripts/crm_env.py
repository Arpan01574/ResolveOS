"""Generate independent local demonstration credentials once."""

import os
import secrets
from pathlib import Path

config = Path(".env.crm")
with os.fdopen(os.open(config, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as output:
    for field in ("OWNER_PASSWORD", "API_PASSWORD", "DIAGNOSTIC_PASSWORD", "API_KEY"):
        print(f"CRM_{field}={secrets.token_hex(32)}", file=output)
