"""
Phase 2 동작 검증 테스트
프록시를 통해 실제 HTTP 요청을 보내고 응답을 확인합니다.
실행: uv run test_proxy.py
"""
import socket
import sys
import time
import threading
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))
from proxy.server import main as proxy_main

PROXY_PORT = 8888


def start_proxy_thread():
    t = threading.Thread(target=proxy_main, daemon=True)
    t.start()
    time.sleep(0.5)  # 서버 기동 대기


def test_direct_http(host: str, path: str) -> tuple[int, int]:
    """프록시를 통해 HTTP GET 요청, (status_code, body_length) 반환"""
    request = (
        f"GET http://{host}{path} HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(10.0)
        s.connect(("127.0.0.1", PROXY_PORT))
        s.sendall(request)

        response = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            response += chunk

    if not response:
        return 0, 0

    status_line = response.split(b"\r\n")[0].decode("utf-8", errors="replace")
    status_code = int(status_line.split(" ")[1]) if len(status_line.split(" ")) > 1 else 0
    body = response.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in response else b""
    return status_code, len(body)


def run_tests():
    print("=" * 50)
    print("Phase 2 프록시 동작 테스트")
    print("=" * 50)

    print("\n[1] 프록시 서버 기동...")
    start_proxy_thread()
    print("    OK - 127.0.0.1:8888 listening")

    print("\n[2] example.com GET 요청 (외부 HTTP 테스트)...")
    try:
        status, length = test_direct_http("example.com", "/")
        if status in (200, 301, 302):
            print(f"    OK - HTTP {status}, {length} bytes")
        else:
            print(f"    WARN - HTTP {status}, {length} bytes")
    except Exception as e:
        print(f"    FAIL - {e}")

    print("\n[3] cis.cywellsystem.com GET 요청...")
    try:
        status, length = test_direct_http("cis.cywellsystem.com", "/home")
        if status > 0:
            print(f"    OK - HTTP {status}, {length} bytes")
        else:
            print(f"    FAIL - 응답 없음")
    except Exception as e:
        print(f"    FAIL - {e}")

    print("\n[4] 동시 요청 3개 (CIS API 패턴 재현)...")
    results = {}
    paths = [
        "/api/v2/common/code/all-member?cond=%5B%22152%22%5D",
        "/api/v2/organization?t=1",
        "/home",
    ]

    def fetch(path):
        try:
            status, length = test_direct_http("cis.cywellsystem.com", path)
            results[path] = (status, length)
        except Exception as e:
            results[path] = (0, str(e))

    threads = [threading.Thread(target=fetch, args=(p,)) for p in paths]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    for path, (status, length) in results.items():
        short_path = path[:50] + "..." if len(path) > 50 else path
        print(f"    HTTP {status} | {length} bytes | {short_path}")

    print("\n" + "=" * 50)
    print("테스트 완료")
    print("=" * 50)


if __name__ == "__main__":
    run_tests()
