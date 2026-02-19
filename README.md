# **Burp Suite 프로그램 만들기** 



2/19 환경구축

Burp Suite 같이 패킷 캡쳐하는 프로그램 구현 



산출물 (파이썬 프록시)

* 사용 언어 : 파이썬 \*uv로 구축
* CIS(http://cis.cywellsystem.com/home)를 내 프록시로 접속
* CIS 를 지나가는 모든 패킷을 캡쳐해서 따로 개인 파일에 저장 

(보기 좋은 형태로 받아오기 --> 따로 파일 생성한 걸 웹 사이트에서 보기 편하게 할까)

* 코드 검토는 git으로





--> Spec-Driven Development : 스펙 주도 개발 

* spec/ 아래에 지금까지 구현 내용과 앞으로 해야 할 일을 작성하면서 코드 짜기 





순서 

Phase 1: 환경 구축

&nbsp; └─ uv 프로젝트 초기화

&nbsp; └─ 의존성 결정 (직접 구현 ) - mitmproxy 라이브러리를 사용하는 건 굳이 proxy server를 만드는 의미가 없을 것 같아 직접 구현하기로 함.





Phase 2: 기본 HTTP 프록시

&nbsp; └─ TCP 소켓으로 요청 포워딩

&nbsp; └─ HTTP만 먼저 동작 확인



Phase 3: 패킷 캡처 \& 저장

&nbsp; └─ 요청/응답 파싱 \& JSON 저장

&nbsp; └─ gzip 디코딩 처리



Phase 4: HTTPS MITM

&nbsp; └─ 자체 CA 생성 (cryptography 라이브러리)

&nbsp; └─ 도메인별 인증서 동적 발급

&nbsp; └─ 브라우저 CA 신뢰 등록



Phase 5: 웹 뷰어

&nbsp; └─ FastAPI + 정적 HTML

&nbsp; └─ 캡처 파일 읽어서 표시

---

---

# 환경 세팅 가이드 (코드 다운로드 후 처음 실행하는 경우)

> 이 프로젝트는 **Python 3.11+** 및 **uv** 패키지 매니저 기반입니다.
> `certs/`(인증서)와 `captures/`(캡처 데이터)는 `.gitignore`에 포함되어 **레포에 없습니다.**
> 아래 순서대로 1회만 세팅하면 이후 실행은 바로 됩니다.

---

## Step 1 — uv 설치

```powershell
# PowerShell (관리자 불필요)
irm https://astral.sh/uv/install.ps1 | iex
```

설치 후 새 터미널 열기 (PATH 반영).
설치 확인:
```powershell
uv --version
```

---

## Step 2 — 의존성 설치

```powershell
cd burp-proxy
uv sync
```

`pyproject.toml`을 읽어 fastapi, uvicorn, cryptography 자동 설치됩니다.

---

## Step 3 — CA 인증서 자동 생성 & Windows 신뢰 등록

### 3-1. 프록시 최초 실행 (인증서 자동 생성)

```powershell
uv run main.py
```

`certs/` 디렉터리가 없으면 **자동으로 CA 인증서를 생성**합니다:

```
[certs] CA 생성 완료 → E:\...\burp-proxy\certs\ca.crt
[certs] ★ 브라우저 신뢰 등록 필요 (아래 명령어 1회 실행):
[certs]   certutil -addstore -user Root "E:\...\burp-proxy\certs\ca.crt"
```

생성되는 파일:

| 파일 | 내용 | 용도 |
|------|------|------|
| `certs/ca.crt` | 루트 CA 인증서 (공개) | Windows 신뢰 저장소 등록용 |
| `certs/ca.key` | CA 개인키 (비공개) | 도메인 인증서 서명용, **절대 외부 공유 금지** |

### 3-2. Windows 인증서 저장소에 CA 등록 (1회만)

터미널을 **Ctrl+C로 종료** 후, **같은 터미널**에서 실행:

```powershell
certutil -addstore -user Root certs\ca.crt
```

성공 메시지 확인:
```
루트
인증서 "BurpProxy CA"이(가) 저장소에 추가되었습니다.
CertUtil: -addstore 명령이 성공적으로 완료되었습니다.
```

> **왜 필요한가?**
> HTTPS를 복호화하려면 프록시가 자체 인증서를 실시간으로 발급합니다.
> 브라우저가 이 인증서를 신뢰하려면 발급자(CA)가 Windows 신뢰 저장소에 등록되어 있어야 합니다.
> 등록하지 않으면 Chrome에서 "NET::ERR_CERT_AUTHORITY_INVALID" 경고가 발생합니다.

---

## Step 4 — 브라우저 프록시 설정 (1회만)

```
Windows 설정 → 네트워크 및 인터넷 → 프록시 → 수동 프록시 설정 켜기
주소: 127.0.0.1
포트: 8888
```

또는 Chrome 실행 인수로 설정:
```powershell
chrome.exe --proxy-server="http://127.0.0.1:8888"
```

---

## Step 5 — 실행

**터미널 1** — 프록시 서버:
```powershell
cd burp-proxy
uv run main.py
```

**터미널 2** — 웹 뷰어:
```powershell
cd burp-proxy
uv run src/viewer/app.py
```

브라우저에서 `http://127.0.0.1:9000` 접속 → 캡처 목록 확인

---

## 세팅 체크리스트

| 항목 | 완료 여부 |
|------|-----------|
| uv 설치 및 PATH 반영 | ☐ |
| `uv sync` 의존성 설치 | ☐ |
| `uv run main.py` 최초 실행 (CA 자동 생성) | ☐ |
| `certutil -addstore -user Root certs\ca.crt` 실행 | ☐ |
| 브라우저 수동 프록시 127.0.0.1:8888 설정 | ☐ |
| `http://127.0.0.1:9000` 뷰어 접속 확인 | ☐ |

---

## 주의사항

| 항목 | 설명 |
|------|------|
| `certs/ca.key` | CA 개인키. 유출 시 타인이 HTTPS 위조 가능 → **절대 공유 금지** |
| `certs/ca.crt` | 공개 인증서. 팀 공유 시 각자 `certutil`로 등록 필요 |
| `captures/` | 세션 토큰, 쿠키 등 민감 정보 포함 → **공유 금지** |
| CA 유효기간 | 10년 (3650일). 만료 시 `certs/` 삭제 후 프록시 재실행하면 재생성 |

