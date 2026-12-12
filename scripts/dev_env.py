"""Create development configuration once without printing credentials."""

import secrets
from pathlib import Path

template = Path(".env.example").read_text(encoding="utf-8")
template = template.replace("ENVIRONMENT=\n", "ENVIRONMENT=development\n").replace(
    "JWT_MINUTES=\n", "JWT_MINUTES=15\n"
)
for key in ("POSTGRES_PASSWORD", "APP_DB_PASSWORD", "TEST_DB_PASSWORD", "JWT_SECRET"):
    secret = secrets.token_hex(32)
    template = template.replace(key + "=\n", key + "=" + secret + "\n")
    if key == "APP_DB_PASSWORD":
        template = template.replace(
            "DATABASE_URL=\n",
            f"DATABASE_URL=postgresql+asyncpg://resolveos_app:{secret}@127.0.0.1:5432/resolveos\n",
        )
with Path(".env").open("x", encoding="utf-8") as file:
    file.write(template)
Path(".env").chmod(0o600)
