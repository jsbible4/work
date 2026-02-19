"""
Phase 3: 패킷 캡처 & JSON 저장
- 요청/응답을 파싱해 captures/ 디렉터리에 JSON으로 저장
- gzip / deflate 응답 자동 디코딩
- URL 쿼리 파라미터 디코딩해서 보기 좋게 저장
"""
import json
import gzip
import zlib
import datetime
import threading
from pathlib import Path
from urllib.parse import unquote, urlparse, parse_qs

CAPTURES_DIR = Path(__file__).parents[2] / "captures"
CAPTURES_DIR.mkdir(exist_ok=True)

_counter_lock = threading.Lock()

def _init_counter() -> int:
    """기존 captures/ 파일에서 최대 ID를 읽어 이어서 시작"""
    existing = list(CAPTURES_DIR.glob("*.json"))
    if not existing:
        return 0
    ids = []
    for f in existing:
        try:
            ids.append(int(f.name.split("_")[0]))
        except ValueError:
            pass
    return max(ids) if ids else 0

_counter = _init_counter()

def _next_id() -> int:
    global _counter
    with _counter_lock:
        _counter += 1
        return _counter


# ── 파싱 ────────────────────────────────────────────────

def _parse_headers(raw_header_bytes: bytes) -> dict[str, str]:
    headers = {}
    for line in raw_header_bytes.split(b"\r\n")[1:]:
        if b":" in line:
            k, _, v = line.partition(b":")
            headers[k.strip().decode("utf-8", errors="replace")] = \
                v.strip().decode("utf-8", errors="replace")
    return headers


def _decode_body(body: bytes, encoding: str) -> str:
    """Content-Encoding 압축 해제 → utf-8 텍스트, 바이너리면 크기만 기록"""
    if not body:
        return ""
    try:
        enc = encoding.lower().strip()
        if enc == "gzip":
            body = gzip.decompress(body)
        elif enc in ("deflate", "zlib"):
            body = zlib.decompress(body)
    except Exception:
        pass
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return f"[binary {len(body)} bytes]"


def parse_request(raw: bytes) -> dict:
    header_part, _, body_bytes = raw.partition(b"\r\n\r\n")
    first_line = header_part.split(b"\r\n")[0].decode("utf-8", errors="replace")
    parts = first_line.split(" ")

    method = parts[0]
    url    = parts[1] if len(parts) > 1 else "/"

    parsed = urlparse(url if url.startswith("http") else f"http://placeholder{url}")
    query_params = {k: (v[0] if len(v) == 1 else v)
                    for k, v in parse_qs(parsed.query).items()}

    headers = _parse_headers(header_part)
    body_text = _decode_body(body_bytes, headers.get("Content-Encoding", ""))

    return {
        "method":       method,
        "url":          url,
        "path":         unquote(parsed.path),
        "query":        query_params,
        "headers":      headers,
        "body":         body_text,
    }


def parse_response(raw: bytes) -> dict:
    if not raw:
        return {"status_code": 0, "status_text": "", "headers": {}, "body": "", "body_size": 0}

    header_part, _, body_bytes = raw.partition(b"\r\n\r\n")
    first_line = header_part.split(b"\r\n")[0].decode("utf-8", errors="replace")
    parts = first_line.split(" ", 2)

    status_code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    status_text = parts[2] if len(parts) > 2 else ""
    headers = _parse_headers(header_part)

    decoded = _decode_body(body_bytes, headers.get("Content-Encoding", ""))

    # JSON 응답이면 파싱해서 object로 저장 (뷰어에서 예쁘게 보임)
    body_out = decoded
    if "application/json" in headers.get("Content-Type", ""):
        try:
            body_out = json.loads(decoded)
        except Exception:
            pass

    return {
        "status_code": status_code,
        "status_text": status_text,
        "headers":     headers,
        "body":        body_out,
        "body_size":   len(body_bytes),
    }


# ── 저장 ────────────────────────────────────────────────

def save_packet(req_raw: bytes, res_raw: bytes) -> Path:
    """
    요청/응답 raw 바이트 → JSON 파일 저장
    파일명: 0001_GET_cis.cywellsystem.com_api_v2_org.json
    """
    req = parse_request(req_raw)
    res = parse_response(res_raw)

    packet_id = _next_id()
    record = {
        "id":        packet_id,
        "timestamp": datetime.datetime.now().isoformat(timespec="milliseconds"),
        "request":   req,
        "response":  res,
    }

    host      = req["headers"].get("Host", "unknown").replace(":", "_")
    path_slug = req["path"].replace("/", "_").strip("_")[:40]
    fname     = f"{packet_id:04d}_{req['method']}_{host}_{path_slug}.json"
    fpath     = CAPTURES_DIR / fname

    fpath.write_text(
        json.dumps(record, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return fpath
