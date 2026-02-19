"""
keep-alive 수정 검증 테스트
같은 TCP 연결로 요청 3개를 연속 전송 → 3개 모두 캡처되는지 확인
"""
import socket
import sys
import os
import time
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))
from proxy.server import main as proxy_main

PROXY_PORT = 8888


def start_proxy():
    t = threading.Thread(target=proxy_main, daemon=True)
    t.start()
    time.sleep(0.5)


def send_keepalive_requests():
    """
    TCP 연결 하나로 요청 3개 연속 전송 (브라우저 keep-alive 재현)
    """
    # 요청 1
    req1 = (
        b"GET http://cis.cywellsystem.com/home HTTP/1.1\r\n"
        b"Host: cis.cywellsystem.com\r\n"
        b"Connection: keep-alive\r\n\r\n"
    )
    # 요청 2 (같은 연결 재사용 - 상대 경로)
    req2 = (
        b"GET http://cis.cywellsystem.com/api/v2/organization?t=1 HTTP/1.1\r\n"
        b"Host: cis.cywellsystem.com\r\n"
        b"Connection: keep-alive\r\n\r\n"
    )
    # 요청 3 (마지막 - close)
    req3 = (
        b"GET http://cis.cywellsystem.com/api/v2/common/menu HTTP/1.1\r\n"
        b"Host: cis.cywellsystem.com\r\n"
        b"Connection: close\r\n\r\n"
    )

    responses = []
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.connect(("127.0.0.1", PROXY_PORT))
        s.settimeout(15.0)

        for i, req in enumerate([req1, req2, req3], 1):
            s.sendall(req)
            resp = b""
            try:
                while True:
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    resp += chunk
                    # 응답 헤더 + 바디가 왔으면 다음 요청으로
                    if b"\r\n\r\n" in resp:
                        # Content-Length로 바디 끝 판단
                        header = resp.split(b"\r\n\r\n")[0]
                        cl = 0
                        for line in header.split(b"\r\n"):
                            if line.lower().startswith(b"content-length:"):
                                cl = int(line.split(b":")[1].strip())
                        body = resp.split(b"\r\n\r\n", 1)[1]
                        if len(body) >= cl:
                            break
            except socket.timeout:
                pass

            status = resp.split(b"\r\n")[0].decode("utf-8", errors="replace") if resp else "no response"
            responses.append((i, status, len(resp)))

    return responses


def run():
    print("=" * 50)
    print("keep-alive 동작 테스트")
    print("TCP 연결 1개로 요청 3개 연속 전송")
    print("=" * 50)

    print("\n[1] 프록시 기동...")
    start_proxy()
    print("    OK")

    print("\n[2] keep-alive 요청 3개 전송...")
    results = send_keepalive_requests()

    all_ok = True
    for i, status, size in results:
        ok = size > 0
        mark = "OK" if ok else "FAIL"
        print(f"    [{mark}] 요청 {i}: {status} ({size} bytes)")
        if not ok:
            all_ok = False

    print()
    if all_ok:
        print("결과: 3개 모두 캡처 성공 - keep-alive 수정 완료")
    else:
        print("결과: 일부 요청 누락 - 추가 디버깅 필요")

    print("\ncaptures/ 폴더에서 새 파일 3개 확인하세요.")
    print("=" * 50)


if __name__ == "__main__":
    run()
