"""Bảo mật: băm mật khẩu (PBKDF2), mã hoá token khi lưu DB (encrypt-then-MAC
bằng HMAC-SHA256, chỉ dùng thư viện chuẩn), phiên đăng nhập phía server."""
import base64
import hashlib
import hmac
import os
import secrets

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _secret_key() -> bytes:
    env = os.environ.get("PANCAKE_AUTO_CARE_SECRET")
    if env:
        return hashlib.sha256(env.encode()).digest()
    path = os.environ.get("PANCAKE_AUTO_CARE_SECRET_FILE") or os.path.join(BASE_DIR, ".secret")
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    if os.path.exists(path):
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).digest()
    raw = secrets.token_bytes(32)
    with open(path, "wb") as f:
        f.write(raw)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return hashlib.sha256(raw).digest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return "pbkdf2$%s$%s" % (base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, dk_b64 = stored.split("$")
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
    except Exception:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return hmac.compare_digest(dk, expected)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = b""
    counter = 0
    while len(out) < length:
        out += hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        counter += 1
    return out[:length]


def encrypt_secret(plain: str) -> str:
    """Mã hoá token trước khi lưu DB. Định dạng: enc1:<nonce>:<cipher>:<mac> (base64)."""
    if not plain:
        return ""
    key = _secret_key()
    nonce = secrets.token_bytes(16)
    data = plain.encode()
    cipher = bytes(a ^ b for a, b in zip(data, _keystream(key, nonce, len(data))))
    mac = hmac.new(key, b"mac" + nonce + cipher, hashlib.sha256).digest()
    enc = lambda b: base64.b64encode(b).decode()
    return "enc1:%s:%s:%s" % (enc(nonce), enc(cipher), enc(mac))


def decrypt_secret(stored: str) -> str:
    if not stored:
        return ""
    if not stored.startswith("enc1:"):
        return stored  # dữ liệu cũ chưa mã hoá (không nên xảy ra)
    try:
        _, nonce_b64, cipher_b64, mac_b64 = stored.split(":")
        nonce = base64.b64decode(nonce_b64)
        cipher = base64.b64decode(cipher_b64)
        mac = base64.b64decode(mac_b64)
    except Exception:
        return ""
    key = _secret_key()
    expected = hmac.new(key, b"mac" + nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected):
        return ""
    plain = bytes(a ^ b for a, b in zip(cipher, _keystream(key, nonce, len(cipher))))
    return plain.decode(errors="replace")


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "••••"
    return value[:4] + "••••" + value[-4:]


def new_session_token() -> str:
    return secrets.token_urlsafe(32)
