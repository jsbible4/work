# Burp-Proxy 개발 스펙

## 목표
Burp Suite처럼 HTTP/HTTPS 패킷을 캡처하는 개인 프록시 서버.
대상 사이트: `http://cis.cywellsystem.com`

---

## 프로젝트 구조

```
burp-proxy/
├── main.py                    # 진입점 (uv run main.py)
├── pyproject.toml             # uv 프로젝트 설정
├── test_proxy.py              # Phase 2 동작 검증 테스트
├── test_keepalive.py          # keep-alive 수정 검증 테스트
├── spec/
│   └── overview.md            # 이 문서
├── captures/                  # 캡처된 패킷 JSON 저장소
├── certs/                     # CA 인증서 (ca.crt, ca.key + 도메인별 인증서)
└── src/
    ├── proxy/
    │   ├── server.py          # HTTP/HTTPS 프록시 서버
    │   ├── capture.py         # 패킷 파싱 & JSON 저장
    │   └── certs.py           # CA / 도메인 인증서 동적 발급
    └── viewer/
        ├── app.py             # FastAPI 웹 뷰어 API
        └── static/
            └── index.html     # 뷰어 UI (Phase 5)
```

---

## 의존성

| 패키지 | 버전 | 용도 |
|--------|------|------|
| fastapi | >=0.129.0 | 웹 뷰어 API 서버 |
| uvicorn | >=0.41.0 | ASGI 서버 |
| cryptography | >=46.0.5 | CA 인증서 생성 |

---

## 실행 방법

```powershell
cd E:\Cywell\BurpSuite개발\burp-proxy

# 프록시 서버 실행 (포트 8888)
uv run main.py

# 웹 뷰어 실행 (포트 9000)
uv run src/viewer/app.py

# 프록시 강제 종료 (다른 PowerShell에서)
Get-Process python | Stop-Process -Force
```

**브라우저 프록시 설정**
```
Windows 설정 → 네트워크 및 인터넷 → 프록시 → 수동 프록시
주소: 127.0.0.1  /  포트: 8888
```

---

## Phase별 구현 현황

### ✅ Phase 1 - 환경 구축 (완료)
- uv 설치 및 프로젝트 초기화 (`burp-proxy/`)
- 의존성 설치: fastapi, uvicorn, cryptography
- 디렉터리 구조 생성

---

### ✅ Phase 2 - 기본 HTTP 프록시 (완료)

**구현 내용 (server.py)**
- TCP 소켓으로 브라우저 요청 수신 (포트 8888)
- 프록시 형식 요청 재작성: `GET http://host/path` → `GET /path`
- threading으로 동시 요청 처리 (CIS 페이지 로드 시 API 병렬 호출 대응)
- 응답을 브라우저에 스트리밍 포워딩
- 서버 연결 실패 시 502 응답

**동작 확인 (test_proxy.py)**
- example.com HTTP 200 ✅
- cis.cywellsystem.com/home HTTP 200 ✅
- 동시 3개 API 요청 처리 ✅

---

### ✅ Phase 2 버그 - keep-alive 누락 (수정 완료)

**원인**
- Chrome은 TCP 연결 하나를 재사용해 여러 요청을 연속 전송 (HTTP/1.1 keep-alive)
- 수정 전 코드는 요청 1개 처리 후 연결 종료 → 2번째 이후 요청 전부 누락
- 결과: `/menu` 등 keep-alive 재사용 요청이 captures에 미포함

**수정 내용 (server.py)**
- `handle_client` → `while True` 루프로 변경 (같은 연결의 모든 요청 처리)
- 서버로 포워딩 시 `Connection: close` 강제 (응답 끝 감지 단순화)
- `Proxy-Connection` 헤더 제거
- 30초 타임아웃 또는 `Connection: close` 수신 시 루프 종료

**검증 (test_keepalive.py)**
```
TCP 연결 1개 → 요청 3개 연속 전송
  요청 1: GET /home          → HTTP 200 ✅
  요청 2: GET /organization  → HTTP 401 ✅
  요청 3: GET /common/menu   → HTTP 401 ✅ (수정 전엔 누락)
```
Chrome에서 CIS 접속 시 `/menu` 캡처 확인 ✅

---

### ✅ Phase 3 - 패킷 캡처 & JSON 저장 (완료)

**구현 내용 (capture.py)**
- 요청/응답 raw bytes → 구조화된 JSON 파싱
- gzip / deflate 응답 자동 디코딩
- URL 인코딩된 쿼리 파라미터 자동 디코딩
  - `%7B%22Dept%22...` → `{"Dept":["싸이웰그룹>..."]}`
- JSON 응답 body를 object로 파싱 (문자열이 아닌 구조체로 저장)
- `captures/` 디렉터리에 파일 저장

**저장 파일명 형식**
```
0001_GET_cis.cywellsystem.com_home.json
0047_GET_cis.cywellsystem.com_api_v2_schedule_calendar.json
```

**저장 JSON 구조**
```json
{
  "id": 4,
  "timestamp": "2026-02-19T10:24:06.985",
  "request": {
    "method": "GET",
    "url": "http://cis.cywellsystem.com/api/v2/schedule/calendar?...",
    "path": "/api/v2/schedule/calendar",
    "query": { "cond": "{\"Dept\":[\"싸이웰그룹>싸이웰에스앤비>보안기술팀\"]}" },
    "headers": { "Host": "...", "Cookie": "cis_session=eyJ..." },
    "body": ""
  },
  "response": {
    "status_code": 200,
    "status_text": "OK",
    "headers": { "Content-Type": "application/json" },
    "body": { ... },
    "body_size": 1234
  }
}
```

**Chrome 브라우저 연동 확인**
- 수동 프록시 설정(127.0.0.1:8888) 후 CIS 접속 시 API 요청 캡처 ✅
- `/api/v2/schedule/calendar`, `/api/v2/common/menu` 등 확인 ✅

---

### ✅ Phase 3 부가기능 - 도메인 필터 (완료)

**배경**
- Chrome의 모든 트래픽(Google, Microsoft 등)이 프록시를 통과
- 관련 없는 패킷이 대량 캡처 → 터미널 과부하 & 파일 폭증

**구현 (server.py)**
```python
# 캡처할 도메인 목록 (빈 set이면 전체 캡처)
CAPTURE_HOSTS: set[str] = {
    "cis.cywellsystem.com",
}
```
- 포워딩은 모든 도메인 정상 처리 (브라우저 사용 방해 없음)
- `CAPTURE_HOSTS`에 없는 도메인은 저장만 안 함

---

### ✅ Phase 4 - HTTPS MITM (완료)

**구현 내용**

| 파일 | 역할 |
|------|------|
| `certs.py` | 루트 CA 생성/로드, 도메인별 인증서 동적 발급 |
| `server.py` | CONNECT 메서드 처리, TLS 핸드셰이크, 복호화 캡처 |

**HTTPS 처리 흐름**
```
Browser → CONNECT host:443 HTTP/1.1
Proxy   → 200 Connection Established
Browser → TLS Handshake (프록시의 도메인 인증서)
Proxy   → 실제 서버와 TLS 연결
          복호화된 패킷 캡처 후 저장
Proxy   → 응답 브라우저에 스트리밍
```

**CA 인증서 등록 (1회 완료)**
```powershell
certutil -addstore -user Root certs\ca.crt
# → BurpProxy CA 저장소 등록 완료
```

**검증 결과**
- `CONNECT httpbin.org:443` → `200 Connection Established` ✅
- HTTPS GET 요청 복호화 & 캡처 ✅
- Chrome에서 Google Docs, ssl.gstatic.com 등 HTTPS 캡처 확인 ✅
- CIS는 HTTP 사이트이므로 HTTPS MITM 대상 아님 (HTTP 경로로 처리)

---

### ✅ Phase 5 - 웹 뷰어 (완료)

**구현 내용**

| 파일 | 역할 |
|------|------|
| `src/viewer/app.py` | FastAPI API 서버 (포트 9000) |
| `src/viewer/static/index.html` | 단일 페이지 뷰어 UI |

**API 엔드포인트**
- `GET /api/packets` - 캡처 목록 반환 (최신순, id/method/url/status/size)
- `GET /api/packets/{filename}` - 패킷 상세 반환
- `DELETE /api/packets` - 선택 파일 삭제 (body: `{"filenames": [...]}`)
- `GET /` - index.html 서빙

**UI 구성**
```
┌─ 툴바 ──────────────────────────────────────────────────────┐
│ BurpProxy Viewer  [필터창]  [전체 선택]  [새로고침]  [삭제(N)]  102개 │
├─ 목록(440px) ──┬─ 상세 패널 ─────────────────────────────── ┤
│☐ # Method Status│ [Pretty] [Raw Req] [Raw Res]               │
│☐ 1  GET   200   │                                            │
│☐ 2  POST  401   │  REQUEST        RESPONSE                   │
│☐ 3  GET   200   │  URL/Headers    Status Badge               │
│ ...             │  Query Params   Headers                    │
│                 │  Body           Body (JSON HL)             │
└─────────────────┴────────────────────────────────────────────┘
```

**주요 기능**
- Method별 색상 구분 (GET=청록, POST=노랑, DELETE=빨강)
- 상태코드 색상 배지 (2xx=초록, 3xx=노랑, 4xx/5xx=빨강)
- JSON 응답 구문 하이라이팅
- URL / Method / 상태코드 실시간 필터링
- 5초마다 자동 갱신 (체크 선택 상태 보존)
- Pretty / Raw Request / Raw Response 탭 전환

**검증 결과**
- API `GET /api/packets` → 102개 패킷 반환 ✅
- HTML `GET /` → 200 OK ✅
- 뷰어 접속: `http://127.0.0.1:9000` ✅

---

---

### ✅ 부가기능 - 캡처 파일 삭제 & 덮어쓰기 방지 (완료)

**삭제 기능 (app.py + index.html)**

| 요소 | 동작 |
|------|------|
| 헤더 체크박스 (`☐`) | 클릭 시 현재 필터 목록 전체 선택/해제, indeterminate 상태 지원 |
| 각 행 체크박스 | 개별 선택. 행 클릭(우측 패널 표시)과 독립 동작 |
| `전체 선택` 버튼 | 전체 선택 ↔ 전체 해제 토글 |
| `삭제 (N)` 버튼 | N개 선택 시 활성화, 확인 다이얼로그 후 파일 삭제 |
| 자동 갱신 연동 | 5초 갱신 시 체크 상태 보존, 삭제된 파일만 선택에서 제거 |
| 경로 탈출 방지 | `captures/` 하위 `.json` 파일만 삭제 허용 |

```python
# DELETE /api/packets  body: {"filenames": ["0001_GET_...", ...]}
@app.delete("/api/packets")
def delete_packets(body: DeleteRequest):
    # captures/ 하위만 허용, .json 확장자 검증 후 unlink
```

**덮어쓰기 방지 (capture.py)**
- 재시작 시 `_init_counter()`가 기존 파일의 최대 ID를 읽어 카운터를 이어서 시작
- ID는 항상 증가(스레드 락 보장)하므로 파일명이 겹치는 경우가 원천 불가
- 0071이 마지막이면 다음 캡처는 무조건 0072부터 순차 증가
```python
def _init_counter() -> int:
    existing = list(CAPTURES_DIR.glob("*.json"))
    ids = [int(f.name.split("_")[0]) for f in existing if f.name.split("_")[0].isdigit()]
    return max(ids) if ids else 0

_counter = _init_counter()  # 프록시 시작 시 1회 실행
```

---

## 전체 완료 현황

| 작업 | 상태 |
|------|------|
| ~~Phase 1 환경 구축~~ | ✅ 완료 |
| ~~Phase 2 HTTP 프록시~~ | ✅ 완료 |
| ~~keep-alive 버그 수정~~ | ✅ 완료 |
| ~~Phase 3 패킷 캡처 & JSON 저장~~ | ✅ 완료 |
| ~~도메인 필터 (CAPTURE_HOSTS)~~ | ✅ 완료 |
| ~~Phase 4 HTTPS MITM~~ | ✅ 완료 |
| ~~Phase 5 웹 뷰어~~ | ✅ 완료 |
| ~~캡처 카운터 재시작 버그 수정~~ | ✅ 완료 |
| ~~뷰어 삭제 기능 (체크박스/전체선택/삭제)~~ | ✅ 완료 |
| ~~파일 덮어쓰기 방지 (suffix 자동 추가)~~ | ✅ 완료 |

**최종 업데이트: 2026-02-19**
