"""Regenerate docs/api/openapi-v1.json from the lite FastAPI app."""

from __future__ import annotations

import json
from types import SimpleNamespace
from pathlib import Path

from mkb_core.api.app import create_app

services = SimpleNamespace()
app = create_app(services, install_token="openapi-snapshot")  # type: ignore[arg-type]
spec = app.openapi()
target = Path("docs/api/openapi-v1.json")
target.write_text(
    json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    encoding="utf-8",
    newline="\n",
)
print("paths:", len(spec.get("paths", {})))
