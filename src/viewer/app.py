"""
Phase 5: 웹 뷰어
captures/ 디렉터리의 JSON 파일을 읽어 브라우저에서 보기 편하게 시각화.
실행: uv run src/viewer/app.py  (포트 9000)
"""
import json
import os
import sys
from pathlib import Path
from typing import List
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

CAPTURES_DIR = Path(__file__).parents[2] / "captures"
STATIC_DIR   = Path(__file__).parent / "static"

app = FastAPI(title="BurpProxy Viewer")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ── API ─────────────────────────────────────────────────

@app.get("/api/packets")
def list_packets():
    """캡처 파일 목록 반환 (최신순)"""
    files = sorted(CAPTURES_DIR.glob("*.json"), reverse=True)
    result = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            req  = data.get("request", {})
            res  = data.get("response", {})
            result.append({
                "id":          data.get("id"),
                "timestamp":   data.get("timestamp", ""),
                "method":      req.get("method", ""),
                "url":         req.get("url", ""),
                "path":        req.get("path", ""),
                "status_code": res.get("status_code", 0),
                "body_size":   res.get("body_size", 0),
                "filename":    f.name,
            })
        except Exception:
            continue
    return result


@app.get("/api/packets/{filename:path}")
def get_packet(filename: str):
    """특정 패킷 상세 반환"""
    fpath = CAPTURES_DIR / filename
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return json.loads(fpath.read_text(encoding="utf-8"))


class DeleteRequest(BaseModel):
    filenames: List[str]


@app.delete("/api/packets")
def delete_packets(body: DeleteRequest):
    """선택된 패킷 파일 삭제"""
    captures_resolved = CAPTURES_DIR.resolve()
    deleted = []
    not_found = []
    for filename in body.filenames:
        fpath = (CAPTURES_DIR / filename).resolve()
        # 경로 탈출 방지: captures/ 하위만 허용
        try:
            fpath.relative_to(captures_resolved)
        except ValueError:
            continue
        if fpath.exists() and fpath.suffix == ".json":
            fpath.unlink()
            deleted.append(filename)
        else:
            not_found.append(filename)
    return {"deleted": deleted, "not_found": not_found}


@app.get("/", response_class=HTMLResponse)
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


def main():
    uvicorn.run("viewer.app:app", host="127.0.0.1", port=9000, reload=False)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
    uvicorn.run(app, host="127.0.0.1", port=9000)
