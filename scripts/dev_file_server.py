"""临时联调后端：新版 /v1/sources/{id}/file 走本文件，其余 /v1/* 透传给运行中的正式服务。"""
from __future__ import annotations

import sys
from pathlib import Path

import httpx
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.sources import SourceService

DATA_ROOT = Path(r"C:/Users/asus/AppData/Roaming/com.mkb.desktop")
UPSTREAM = "http://127.0.0.1:7490"
INSTALL_TOKEN = (DATA_ROOT / "private" / "install-token").read_text(encoding="utf-8").strip()

database = ApplicationDatabase.open(DATA_ROOT / "database" / "mkb.db", DATA_ROOT / "backups")
catalog = Catalog(database)
sources = SourceService(catalog, DATA_ROOT / "indexes")

app = FastAPI()


def authorize(
    request: Request,
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> None:
    expected = f"Bearer {INSTALL_TOKEN}"
    if authorization == expected or token == INSTALL_TOKEN:
        return
    raise HTTPException(status_code=401, detail="unauthorized")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/sources/{document_id}/file")
def source_file(
    document_id: str,
    _: None = Depends(authorize),
) -> FileResponse:
    path, media_type = sources.document_file(document_id)
    safe_name = path.name.encode("ascii", "ignore").decode() or "file"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )


@app.api_route("/v1/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def passthrough(rest: str, request: Request) -> Response:
    upstream = await request.body()
    proxied = httpx.request(
        request.method,
        f"{UPSTREAM}/v1/{rest}",
        params=request.query_params,
        content=upstream,
        headers={k: v for k, v in request.headers.items() if k.lower() != "host"},
        timeout=30,
    )
    return Response(
        content=proxied.content,
        status_code=proxied.status_code,
        media_type=proxied.headers.get("content-type"),
    )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=7491, log_level="warning")
