"""Tự cập nhật trong app: kiểm tra bản mới từ một địa chỉ manifest JSON,
tải gói cập nhật nhỏ (chỉ mã nguồn giao diện/logic, không kèm runtime),
kiểm chứng SHA-256, sao lưu bản cũ rồi thay thế. Dữ liệu, token và cấu
hình nằm ngoài thư mục mã nguồn nên không bị đụng tới.

Manifest mẫu (đặt trên GitHub Releases, hosting riêng, v.v.):
{
  "version": "2.2.0",
  "url": "https://.../pancake-auto-care-update-2.2.0.zip",
  "sha256": "<sha256 của file zip>",
  "notes": "Mô tả thay đổi"
}
"""
import hashlib
import io
import json
import os
import shutil
import urllib.request
import zipfile
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED_PREFIXES = ("static/", "app/")
ALLOWED_FILES = {"server.py", "VERSION"}


def current_version():
    try:
        return open(os.path.join(BASE_DIR, "VERSION"), encoding="utf-8").read().strip()
    except OSError:
        return "0.0.0"


def _parse_version(v):
    parts = []
    for piece in str(v).strip().lstrip("v").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def is_newer(remote, local):
    return _parse_version(remote) > _parse_version(local)


def _fetch(url, timeout=30):
    # Chống bộ nhớ đệm CDN của GitHub (raw.githubusercontent.com cache ~5 phút,
    # từng khiến app báo "đang ở bản mới nhất" dù đã có bản mới)
    if "raw.githubusercontent.com" in url or "cdn.jsdelivr.net" in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}_t={int(datetime.now().timestamp())}"
    req = urllib.request.Request(url, headers={
        "User-Agent": "pancake-auto-care-updater",
        "Cache-Control": "no-cache", "Pragma": "no-cache"})
    # GitHub thỉnh thoảng trả 503 quá tải tạm thời: thử lại 4 lần cách nhau vài giây
    import time as _time
    last = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last = e
            if attempt < 3:
                _time.sleep(3 * (attempt + 1))
    raise last


def check_update(manifest_url):
    """Trả về thông tin bản mới hoặc None nếu đã mới nhất."""
    if not manifest_url:
        raise ValueError("Chưa cấu hình địa chỉ cập nhật (Cài đặt → Cập nhật phần mềm)")
    manifest = json.loads(_fetch(manifest_url).decode("utf-8"))
    remote = str(manifest.get("version", ""))
    local = current_version()
    return {
        "current_version": local,
        "latest_version": remote,
        "update_available": bool(remote) and is_newer(remote, local),
        "notes": manifest.get("notes", ""),
        "url": manifest.get("url", ""),
        "sha256": manifest.get("sha256", ""),
        "base_url": manifest.get("base_url", ""),
        "files": manifest.get("files", []),
    }


def _safe_members(zf):
    members = []
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if info.is_dir():
            continue
        if name.startswith("/") or ".." in name.split("/"):
            raise ValueError(f"Gói cập nhật chứa đường dẫn không an toàn: {name}")
        if name in ALLOWED_FILES or name.startswith(ALLOWED_PREFIXES):
            if name.endswith(".pyc") or "__pycache__" in name:
                continue
            members.append((info, name))
        else:
            raise ValueError(f"Gói cập nhật chứa file ngoài phạm vi cho phép: {name}")
    if not any(name == "VERSION" for _info, name in members):
        raise ValueError("Gói cập nhật thiếu file VERSION")
    return members


def apply_update(manifest_url):
    """Tải + kiểm chứng + sao lưu + áp dụng. Trả về kết quả; cần khởi động
    lại app để mã mới có hiệu lực."""
    info = check_update(manifest_url)
    if not info["update_available"]:
        return {"updated": False, "message": "Đã là phiên bản mới nhất",
                "current_version": info["current_version"]}
    if info.get("files"):
        return _apply_file_list(info)
    if not info["url"] or not info["sha256"]:
        raise ValueError("Manifest thiếu url hoặc sha256 của gói cập nhật")
    payload = _fetch(info["url"], timeout=120)
    digest = hashlib.sha256(payload).hexdigest()
    if digest.lower() != info["sha256"].strip().lower():
        raise ValueError("Gói cập nhật không khớp mã kiểm chứng SHA-256, đã huỷ cập nhật")
    zf = zipfile.ZipFile(io.BytesIO(payload))
    members = _safe_members(zf)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = os.path.join(BASE_DIR, f"backup-{info['current_version']}-{stamp}")
    for _info, name in members:
        src = os.path.join(BASE_DIR, name)
        if os.path.isfile(src):
            dst = os.path.join(backup_dir, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    for info_member, name in members:
        dst = os.path.join(BASE_DIR, name)
        os.makedirs(os.path.dirname(dst) or BASE_DIR, exist_ok=True)
        with open(dst, "wb") as f:
            f.write(zf.read(info_member))
    # Xoá bytecode cũ để Python nạp mã mới sau khi khởi động lại
    for root, dirs, _files in os.walk(os.path.join(BASE_DIR, "app")):
        if "__pycache__" in dirs:
            shutil.rmtree(os.path.join(root, "__pycache__"), ignore_errors=True)
    return {"updated": True, "from_version": info["current_version"],
            "to_version": info["latest_version"], "notes": info["notes"],
            "backup_dir": os.path.basename(backup_dir),
            "restart_required": True}


def _apply_file_list(info):
    """Cập nhật dạng danh sách file (GitHub repo): tải từng file mã nguồn,
    kiểm chứng SHA-256 từng file, sao lưu bản cũ rồi thay thế."""
    base = (info.get("base_url") or "").rstrip("/")
    if not base:
        raise ValueError("Manifest thiếu base_url")
    downloads = []
    for entry in info["files"]:
        name = str(entry.get("path", "")).replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/"):
            raise ValueError(f"Đường dẫn không an toàn trong manifest: {name}")
        if not (name in ALLOWED_FILES or name.startswith(ALLOWED_PREFIXES)):
            raise ValueError(f"File ngoài phạm vi cho phép: {name}")
        data = _fetch(f"{base}/{name}", timeout=60)
        if hashlib.sha256(data).hexdigest().lower() != str(entry.get("sha256", "")).lower():
            raise ValueError(f"File {name} không khớp mã kiểm chứng SHA-256, đã huỷ cập nhật")
        downloads.append((name, data))
    if not any(name == "VERSION" for name, _ in downloads):
        raise ValueError("Manifest thiếu file VERSION")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = os.path.join(BASE_DIR, f"backup-{info['current_version']}-{stamp}")
    for name, _data in downloads:
        src = os.path.join(BASE_DIR, name)
        if os.path.isfile(src):
            dst = os.path.join(backup_dir, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    for name, data in downloads:
        dst = os.path.join(BASE_DIR, name)
        os.makedirs(os.path.dirname(dst) or BASE_DIR, exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)
    for root, dirs, _files in os.walk(os.path.join(BASE_DIR, "app")):
        if "__pycache__" in dirs:
            shutil.rmtree(os.path.join(root, "__pycache__"), ignore_errors=True)
    return {"updated": True, "from_version": info["current_version"],
            "to_version": info["latest_version"], "notes": info["notes"],
            "backup_dir": os.path.basename(backup_dir),
            "restart_required": True}
