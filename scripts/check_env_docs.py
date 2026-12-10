"""Fail if a backend setting is missing from docs/reference/ENVIRONMENT.md or Compose passes an unknown one.

Run from the backend directory:  uv run python ../scripts/check_env_docs.py
"""

from __future__ import annotations

import pathlib
import re
import sys

root = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "backend"))

from app.core.config import Settings  # noqa: E402

doc = (root / "docs/reference/ENVIRONMENT.md").read_text()
known = {f"SENTINEL_{name.upper()}" for name in Settings.model_fields}

missing = sorted(v for v in known if f"`{v}`" not in doc)

# SENTINEL_* names Compose hands to backend containers must be real settings (typos are silently ignored).
backend_extra = {
    "SENTINEL_APP_DB_USER",
    "SENTINEL_APP_DB_PASSWORD",
    "SENTINEL_TENANT",
    "SENTINEL_DEPLOY_WEBHOOK_URL",
    "SENTINEL_DEPLOY_WEBHOOK_TOKEN",
    "SENTINEL_DOMAIN",
}
unknown: set[str] = set()
for f in ("docker-compose.yml", "docker-compose.prod.yml"):
    for name in re.findall(r"^\s+(SENTINEL_[A-Z0-9_]+):", (root / f).read_text(), flags=re.M):
        if name not in known and name not in backend_extra:
            unknown.add(f"{f}: {name}")

for v in missing:
    print(f"undocumented setting: {v}")
for u in sorted(unknown):
    print(f"compose passes unknown setting: {u}")
sys.exit(1 if missing or unknown else 0)
