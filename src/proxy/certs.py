"""
Phase 4: CA 인증서 생성 & 도메인별 인증서 동적 발급
- 최초 실행 시 루트 CA (ca.crt, ca.key) 생성
- CONNECT 요청마다 해당 도메인 인증서를 CA로 서명해서 발급
- 도메인 인증서는 메모리 캐시 (재시작 시 재생성, 파일은 재사용)
"""
import datetime
import ipaddress
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.x509 import load_pem_x509_certificate
from cryptography.x509.oid import NameOID

CERTS_DIR = Path(__file__).parents[2] / "certs"
CERTS_DIR.mkdir(exist_ok=True)

CA_CERT_PATH = CERTS_DIR / "ca.crt"
CA_KEY_PATH  = CERTS_DIR / "ca.key"

_ca_key  = None
_ca_cert = None
_cache: dict[str, tuple[Path, Path]] = {}   # host → (cert_path, key_path)
_lock = threading.Lock()


# ── CA 초기화 ────────────────────────────────────────────

def init_ca() -> None:
    """서버 시작 시 1회 호출. CA가 없으면 생성, 있으면 로드."""
    global _ca_key, _ca_cert
    if CA_CERT_PATH.exists() and CA_KEY_PATH.exists():
        _ca_key  = load_pem_private_key(CA_KEY_PATH.read_bytes(), password=None)
        _ca_cert = load_pem_x509_certificate(CA_CERT_PATH.read_bytes())
        print(f"[certs] CA 로드: {CA_CERT_PATH}")
    else:
        _ca_key, _ca_cert = _generate_ca()
        CA_KEY_PATH.write_bytes(
            _ca_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption(),
            )
        )
        CA_CERT_PATH.write_bytes(_ca_cert.public_bytes(serialization.Encoding.PEM))
        print(f"[certs] CA 생성 완료 → {CA_CERT_PATH.resolve()}")
        print("[certs] ★ 브라우저 신뢰 등록 필요 (아래 명령어 1회 실행):")
        print(f"[certs]   certutil -addstore -user Root \"{CA_CERT_PATH.resolve()}\"")


def _generate_ca():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME,       "BurpProxy CA"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Cywell Dev"),
        x509.NameAttribute(NameOID.COUNTRY_NAME,      "KR"),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, key_cert_sign=True, crl_sign=True,
                content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False,
                encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    return key, cert


# ── 도메인 인증서 발급 ────────────────────────────────────

def get_domain_cert_files(host: str) -> tuple[Path, Path]:
    """
    host에 대한 (cert_path, key_path) 반환.
    캐시/파일에 없으면 CA로 서명해서 새로 생성.
    """
    with _lock:
        if host in _cache:
            return _cache[host]

        safe = host.replace("*", "wildcard").replace(":", "_")
        cert_path = CERTS_DIR / f"{safe}.crt"
        key_path  = CERTS_DIR / f"{safe}.key"

        if not cert_path.exists():
            _issue_cert(host, cert_path, key_path)

        _cache[host] = (cert_path, key_path)
        return cert_path, key_path


def _issue_cert(host: str, cert_path: Path, key_path: Path) -> None:
    """CA로 서명된 도메인 인증서 생성"""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.datetime.now(datetime.timezone.utc)

    # SAN 설정 (IP / DNS / 와일드카드)
    san: list[x509.GeneralName] = []
    try:
        san.append(x509.IPAddress(ipaddress.ip_address(host)))
    except ValueError:
        san.append(x509.DNSName(host))
        parts = host.split(".")
        if len(parts) > 2:
            san.append(x509.DNSName("*." + ".".join(parts[1:])))

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(_ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(_ca_key, hashes.SHA256())
    )

    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
