"""Kích hoạt bản quyền PANCAKE AUTO CARE.
Mã kích hoạt do chủ sản phẩm ký bằng khoá riêng (RSA-2048); app chỉ chứa
khoá công khai để kiểm chứng, không thể tự tạo mã giả từ app."""
import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone

from . import db

_PUBLIC_N = int("26618317117013472225634006428086934597076985086553099783135760507840240544980977348254300722033759955154731290007503128583590058954964759474615695117633505985657999642422642529230280852995546848798036582998001062651021171613359886629744887161056837134705941445740743041371003720556148579860673345136511452268113235665435117291596908319594388122255044064830836344258711876399613822909218238714535278986239563932008186004838016425854826359634727675852074769569173253348295160306714862827901895212859535197929201997062288291739982881489467221490388428269877108435993183426385202531375510317072520337523652054165951045867")
_PUBLIC_E = 65537
TRIAL_DAYS = 5


def _b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_key(key):
    """Trả về payload {email, plan, expires} nếu mã hợp lệ, ngược lại None."""
    try:
        prefix, payload_b64, sig_b64 = (key or "").strip().split(".")
        if prefix != "PAC1":
            return None
        payload = _b64d(payload_b64)
        sig = int.from_bytes(_b64d(sig_b64), "big")
        digest = hashlib.sha256(payload).digest()
        # RSA PKCS#1 v1.5 verify
        k = (_PUBLIC_N.bit_length() + 7) // 8
        em = pow(sig, _PUBLIC_E, _PUBLIC_N).to_bytes(k, "big")
        prefix_der = bytes.fromhex("3031300d060960864801650304020105000420")
        expected = b"\x00\x01" + b"\xff" * (k - len(prefix_der) - len(digest) - 3) + b"\x00" + prefix_der + digest
        if em != expected:
            return None
        return json.loads(payload.decode())
    except Exception:
        return None


def status():
    """Trạng thái bản quyền: licensed | trial | expired."""
    key = db.get_setting("license_key", "")
    payload = verify_key(key) if key else None
    now = datetime.now(timezone.utc)
    if payload:
        expires = payload.get("expires") or ""
        if not expires or expires >= now.strftime("%Y-%m-%d"):
            return {"state": "licensed", "email": payload.get("email", ""),
                     "plan": payload.get("plan", ""), "expires": expires}
        return {"state": "expired", "email": payload.get("email", ""),
                 "plan": payload.get("plan", ""), "expires": expires}
    first = db.get_setting("first_seen_at", "")
    if not first:
        first = db.iso(now)
        db.set_setting("first_seen_at", first)
    start = db.parse_iso(first) or now
    left = TRIAL_DAYS - (now - start).days
    if left > 0:
        return {"state": "trial", "days_left": left,
                 "expires": (start + timedelta(days=TRIAL_DAYS)).strftime("%Y-%m-%d")}
    return {"state": "expired", "days_left": 0}


def activate(key):
    payload = verify_key(key)
    if not payload:
        return None
    db.set_setting("license_key", key.strip())
    return payload


# Phân tầng tính năng: basic (miễn phí/cơ bản) và pro (trả phí hoặc được cấp mã)
PRO_FEATURES = {
    "multi_page": "Kết nối nhiều Page",
    "ai_messages": "Tin nhắn AI tự động",
    "time_range_campaigns": "Chiến dịch theo khoảng thời gian khách nhắn",
    "unlimited_window": "Chăm sóc khách cũ không giới hạn thời gian",
    "export": "Xuất báo cáo CSV",
    "reports": "Báo cáo nâng cao",
}


def plan():
    """Gói hiện tại: pro khi dùng thử hoặc mã pro/vĩnh viễn; basic khi hết hạn/chưa mua."""
    st = status()
    if st["state"] == "trial":
        return "pro"
    if st["state"] == "licensed":
        return "pro" if st.get("plan", "").startswith(("pro", "vinh-vien")) else "basic"
    return "basic"


def has_feature(feature):
    return plan() == "pro"


def features():
    return {k: has_feature(k) for k in PRO_FEATURES}


def is_owner():
    """Chủ sản phẩm: mã vĩnh viễn. Chỉ chủ mới thấy địa chỉ kiểm tra cập nhật."""
    st = status()
    return st["state"] == "licensed" and st.get("plan") == "vinh-vien"
