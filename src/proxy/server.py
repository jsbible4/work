"""
HTTP/HTTPS 프록시 서버
- HTTP : TCP 소켓으로 요청 포워딩 + 캡처
- HTTPS: CONNECT 터널링 → TLS MITM → 복호화 캡처
"""
import socket
import ssl
import threading
import logging
from proxy.capture import save_packet
from proxy.certs import init_ca, get_domain_cert_files

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("proxy")

PROXY_HOST = "127.0.0.1"
PROXY_PORT = 8888
BUFFER_SIZE = 65536

# 캡처할 도메인 목록 (빈 set이면 전체 캡처)
CAPTURE_HOSTS: set[str] = {
    "cis.cywellsystem.com",
}

def _should_capture(host: str) -> bool:
    return not CAPTURE_HOSTS or host in CAPTURE_HOSTS


# ── 진입점 ──────────────────────────────────────────────

def main() -> None:
    init_ca()  # CA 없으면 생성, 있으면 로드

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((PROXY_HOST, PROXY_PORT))
    server.listen(100)
    log.info(f"Proxy listening on {PROXY_HOST}:{PROXY_PORT}")
    log.info(f"Browser proxy -> 127.0.0.1:{PROXY_PORT}")

    try:
        while True:
            client_sock, addr = server.accept()
            threading.Thread(
                target=handle_client,
                args=(client_sock, addr),
                daemon=True,
            ).start()
    except KeyboardInterrupt:
        log.info("Proxy stopped.")
    finally:
        server.close()


# ── 클라이언트 처리 ──────────────────────────────────────

def handle_client(client_sock: socket.socket, addr: tuple) -> None:
    """
    첫 요청을 보고 HTTP / HTTPS(CONNECT) 분기.
    HTTP : keep-alive 루프로 모든 요청 캡처
    HTTPS: CONNECT 처리 후 TLS MITM 루프
    """
    try:
        raw = _recv_full_request(client_sock)
        if not raw:
            return

        method, path, host, port = _parse_request_line(raw)

        if method == "CONNECT":
            log.info(f"{addr[0]} -> CONNECT {host}:{port}")
            _handle_connect(client_sock, host, port)
        else:
            log.info(f"{addr[0]} -> {method} http://{host}{path}")
            _http_loop(client_sock, addr, raw, method, path, host, port)

    except Exception as e:
        log.warning(f"handle_client error ({addr[0]}): {e}")
    finally:
        client_sock.close()


def _http_loop(client_sock, addr, first_raw, method, path, host, port):
    """HTTP keep-alive 루프 (첫 요청은 이미 수신된 상태로 진입)"""
    raw = first_raw
    while True:
        rewritten = _rewrite_request(raw, method, path)
        res_raw = _forward_http(client_sock, rewritten, host, port)
        if res_raw and _should_capture(host):
            fpath = save_packet(raw, res_raw)
            log.info(f"  [captured] {fpath.name}")

        if _browser_wants_close(raw):
            break

        # 다음 요청 대기
        raw = _recv_full_request(client_sock)
        if not raw:
            break
        method, path, host, port = _parse_request_line(raw)
        log.info(f"{addr[0]} -> {method} http://{host}{path}")


# ── HTTPS MITM ───────────────────────────────────────────

def _handle_connect(client_sock: socket.socket, host: str, port: int) -> None:
    """
    HTTPS MITM 처리:
    1. 브라우저에 200 응답
    2. 도메인 인증서로 브라우저와 TLS 핸드셰이크
    3. 실제 서버와 TLS 연결
    4. 복호화된 패킷 캡처
    """
    # 1. 브라우저에 터널 수립 알림
    try:
        client_sock.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
    except Exception as e:
        log.warning(f"  [HTTPS] 200 전송 실패: {e}")
        return

    # 2. 도메인 인증서 가져오기 (없으면 CA로 동적 발급)
    try:
        cert_path, key_path = get_domain_cert_files(host)
    except Exception as e:
        log.warning(f"  [HTTPS] 인증서 발급 실패 {host}: {e}")
        return

    # 3. 브라우저와 TLS 핸드셰이크
    ctx_srv = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx_srv.load_cert_chain(str(cert_path), str(key_path))
    try:
        ssl_client = ctx_srv.wrap_socket(client_sock, server_side=True)
    except ssl.SSLError as e:
        log.warning(f"  [HTTPS] TLS handshake 실패 {host}: {e}")
        return

    log.info(f"  [HTTPS] TLS 수립 완료: {host}:{port}")

    # 4. 복호화된 요청/응답 루프
    try:
        while True:
            raw = _recv_full_request(ssl_client)
            if not raw:
                break

            method, path, _, _ = _parse_request_line(raw)
            log.info(f"  [HTTPS] {method} https://{host}{path}")

            rewritten = _rewrite_request(raw, method, path)
            res_raw = _forward_https(ssl_client, rewritten, host, port)

            if res_raw and _should_capture(host):
                # 캡처용: 요청 첫 줄을 https:// 전체 URL로 재구성
                capture_raw = _inject_https_url(raw, host, path)
                fpath = save_packet(capture_raw, res_raw)
                log.info(f"  [captured] {fpath.name}")

            if _browser_wants_close(raw):
                break

    except Exception as e:
        log.warning(f"  [HTTPS] loop error {host}: {e}")
    finally:
        try:
            ssl_client.close()
        except Exception:
            pass


def _forward_https(client_sock: ssl.SSLSocket, raw: bytes, host: str, port: int) -> bytes:
    """실제 HTTPS 서버로 포워딩 (TLS 연결)"""
    ctx = ssl.create_default_context()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw_sock:
            raw_sock.settimeout(15.0)
            raw_sock.connect((host, port))
            with ctx.wrap_socket(raw_sock, server_hostname=host) as srv:
                srv.sendall(raw)
                res_raw = b""
                try:
                    while True:
                        chunk = srv.recv(BUFFER_SIZE)
                        if not chunk:
                            break
                        res_raw += chunk
                        client_sock.sendall(chunk)
                except socket.timeout:
                    pass
                log.info(f"  [HTTPS] <- {len(res_raw)} bytes from {host}")
                return res_raw
    except Exception as e:
        log.warning(f"  [HTTPS] forward error {host}: {e}")
        return b""


def _inject_https_url(raw: bytes, host: str, path: str) -> bytes:
    """캡처용: 상대 경로 → https:// 전체 URL로 첫 줄 재구성"""
    lines = raw.split(b"\r\n")
    parts = lines[0].decode("utf-8", errors="replace").split(" ")
    method   = parts[0]
    http_ver = parts[2] if len(parts) > 2 else "HTTP/1.1"
    lines[0] = f"{method} https://{host}{path} {http_ver}".encode()
    return b"\r\n".join(lines)


# ── HTTP 포워딩 ──────────────────────────────────────────

def _forward_http(client_sock: socket.socket, raw: bytes, host: str, port: int) -> bytes:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            srv.settimeout(15.0)
            srv.connect((host, port))
            srv.sendall(raw)
            res_raw = b""
            try:
                while True:
                    chunk = srv.recv(BUFFER_SIZE)
                    if not chunk:
                        break
                    res_raw += chunk
                    client_sock.sendall(chunk)
            except socket.timeout:
                pass
            log.info(f"  <- {len(res_raw)} bytes from {host}")
            return res_raw
    except ConnectionRefusedError:
        log.warning(f"  x Connection refused: {host}:{port}")
        _send_502(client_sock)
        return b""
    except socket.gaierror:
        log.warning(f"  x DNS lookup failed: {host}")
        _send_502(client_sock)
        return b""
    except (BrokenPipeError, OSError):
        return b""


def _send_502(client_sock) -> None:
    body = b"<h1>502 Bad Gateway</h1>"
    try:
        client_sock.sendall(
            b"HTTP/1.1 502 Bad Gateway\r\n"
            b"Content-Type: text/html\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\n"
            b"Connection: close\r\n\r\n" + body
        )
    except Exception:
        pass


# ── 수신 / 파싱 / 재작성 유틸 ────────────────────────────

def _recv_full_request(sock) -> bytes:
    sock.settimeout(30.0)
    data = b""
    try:
        while True:
            chunk = sock.recv(BUFFER_SIZE)
            if not chunk:
                return b""
            data += chunk
            if b"\r\n\r\n" in data:
                break
    except (socket.timeout, ssl.SSLError):
        return b""

    header_part, _, body_so_far = data.partition(b"\r\n\r\n")
    content_length = _get_content_length(header_part)
    if content_length > 0:
        remaining = content_length - len(body_so_far)
        sock.settimeout(10.0)
        try:
            while remaining > 0:
                chunk = sock.recv(min(BUFFER_SIZE, remaining))
                if not chunk:
                    break
                data += chunk
                remaining -= len(chunk)
        except (socket.timeout, ssl.SSLError):
            pass
    return data


def _get_content_length(header_bytes: bytes) -> int:
    for line in header_bytes.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            try:
                return int(line[15:].strip())
            except ValueError:
                pass
    return 0


def _parse_request_line(raw: bytes) -> tuple[str, str, str, int]:
    first_line = raw.split(b"\r\n")[0].decode("utf-8", errors="replace")
    parts = first_line.split(" ")
    method = parts[0]
    url    = parts[1] if len(parts) > 1 else "/"

    if url.startswith("http://"):
        url_body = url[7:]
        host_part, _, path = url_body.partition("/")
        path = "/" + path if path else "/"
    elif method == "CONNECT":
        host_part = url
        path = "/"
    else:
        host_part = _extract_host_header(raw)
        path = url

    if ":" in host_part:
        host, port_str = host_part.rsplit(":", 1)
        port = int(port_str)
    else:
        host, port = host_part, 80

    return method, path, host, port


def _extract_host_header(raw: bytes) -> str:
    for line in raw.split(b"\r\n")[1:]:
        if line.lower().startswith(b"host:"):
            return line[5:].strip().decode("utf-8", errors="replace")
    return "localhost"


def _rewrite_request(raw: bytes, method: str, path: str) -> bytes:
    lines = raw.split(b"\r\n")
    first_parts = lines[0].decode("utf-8", errors="replace").split(" ")
    if len(first_parts) >= 2 and (
        first_parts[1].startswith("http://") or first_parts[1].startswith("https://")
    ):
        http_ver = first_parts[2] if len(first_parts) > 2 else "HTTP/1.1"
        lines[0] = f"{method} {path} {http_ver}".encode()

    new_lines = []
    for line in lines:
        low = line.lower()
        if low.startswith(b"proxy-connection:"):
            continue
        if low.startswith(b"connection:"):
            new_lines.append(b"Connection: close")
        else:
            new_lines.append(line)
    return b"\r\n".join(new_lines)


def _browser_wants_close(raw: bytes) -> bool:
    header_part = raw.split(b"\r\n\r\n")[0]
    for line in header_part.split(b"\r\n"):
        if line.lower().startswith(b"connection:"):
            return line.split(b":", 1)[1].strip().lower() == b"close"
    return "HTTP/1.0" in raw.split(b"\r\n")[0].decode("utf-8", errors="replace")


if __name__ == "__main__":
    main()
