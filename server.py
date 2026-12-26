#!/usr/bin/env python3
"""P-Care Auto — máy chủ web (chỉ dùng thư viện chuẩn của Python).

Chạy:  python3 server.py            (mặc định http://localhost:5070)
Biến môi trường: PORT, HOST, PANCAKE_AUTO_CARE_SECRET, PANCAKE_AUTO_CARE_DB
"""
import csv
import io
import gzip
import hashlib
import json
import os
import re
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from app import db, engine, license as lic, security, updater
from app.pancake import PancakeClient, PancakeError

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
PORT = int(os.environ.get("PORT", "5070"))
HOST = os.environ.get("HOST", "0.0.0.0")

# Phân quyền theo từng tính năng. Quản trị viên (admin) có toàn quyền;
# tài khoản thường chỉ dùng được tính năng được cấp trong danh sách này.
ALL_PERMISSIONS = [
    "dashboard.view",
    "customers.view", "customers.manage",
    "automation.view",
    "campaigns.view", "campaigns.manage",
    "templates.view", "templates.manage",
    "schedule.view", "schedule.manage",
    "history.view", "history.export",
    "reports.view",
    "pancake.view", "pancake.manage",
    "settings.view", "settings.manage",
    "users.manage",
    "engine.run",
]


def user_permissions(user):
    if user.get("role") in ("admin", "owner"):
        return list(ALL_PERMISSIONS)
    try:
        perms = json.loads(user.get("permissions") or "[]")
    except ValueError:
        perms = []
    return [p for p in perms if p in ALL_PERMISSIONS]


def has_perm(user, perm):
    return perm in user_permissions(user)


def required_permission(method, path):
    """Quyền cần có cho từng API. None = chỉ cần đăng nhập."""
    if path == "/api/dashboard":
        return "dashboard.view"
    if re.match(r"^/api/customers/\d+", path):
        return "customers.view" if method == "GET" else "customers.manage"
    if path == "/api/customers":
        return "customers.view"
    if path.startswith("/api/campaigns"):
        return "campaigns.view" if method == "GET" else "campaigns.manage"
    if path.startswith("/api/templates"):
        return "templates.view" if method == "GET" else "templates.manage"
    if path.startswith("/api/products"):
        return "pancake.view" if method == "GET" else "pancake.manage"
    if path.startswith("/api/brands"):
        return "pancake.view" if method == "GET" else "pancake.manage"
    if path.startswith("/api/pages"):
        return "pancake.view" if method == "GET" else "pancake.manage"
    if re.match(r"^/api/scheduled/\d+/cancel$", path):
        return "schedule.manage"
    if path == "/api/scheduled":
        return "schedule.view"
    if path == "/api/history/export.csv":
        return "history.export"
    if path == "/api/history":
        return "history.view"
    if path == "/api/reports":
        return "reports.view"
    if path == "/api/settings":
        return "settings.view" if method == "GET" else "settings.manage"
    if path.startswith("/api/update"):
        return None  # mọi tài khoản đều cập nhật được, không cần quyền quản trị
    if path == "/api/engine/run":
        return "engine.run"
    if path.startswith("/api/users") or path == "/api/audit":
        return "users.manage"
    return None


# ------------------------------------------------------------------ tiện ích
def public_customer(c):
    c = dict(c)
    page = db.query_one("SELECT id,name,mode FROM pages WHERE id=?", (c["page_ref"],)) \
        if c.get("page_ref") else None
    c["page_name"] = page["name"] if page else ""
    c["page_mode"] = page["mode"] if page else ""
    expires = engine.window_expires_at(c)
    c["window_expires_at"] = db.iso(expires) if expires else None
    ok, reason = engine.eligibility(c, engine.campaign_for(c), check_hours=False)
    c["eligible"] = ok
    c["eligibility_reason"] = reason
    return c


def public_page(p):
    p = dict(p)
    token = security.decrypt_secret(p.pop("token_enc", ""))
    p["has_token"] = bool(token)
    p["token_masked"] = security.mask_secret(token)
    p["customer_count"] = db.query_one(
        "SELECT COUNT(*) n FROM customers WHERE page_ref=?", (p["id"],))["n"]
    return p


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # không log token/query nhạy cảm
        pass

    # ---- hạ tầng
    def send_json(self, data, status=200, extra_headers=None):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if len(body) > 2048 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body = gzip.compress(body, 6)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode() or "{}")
        except ValueError:
            return {}

    def current_user(self):
        # Hỗ trợ từ xa: mã một lần do chủ app bật trong Cài đặt, tắt là hết hiệu lực
        remote = self.headers.get("X-Remote-Code") or ""
        expires = db.get_setting("remote_support_expires", "")
        if (remote and db.get_setting("remote_support_enabled", "0") == "1"
                and expires and expires > db.iso(db.now_utc())):
            import hashlib as _h, hmac as _hm
            stored = db.get_setting("remote_support_code_hash", "")
            digest = _h.sha256(remote.encode()).hexdigest()
            if stored and _hm.compare_digest(stored, digest):
                admin = db.query_one("SELECT * FROM users WHERE role IN ('admin','owner') AND active=1 ORDER BY id LIMIT 1")
                if admin:
                    admin.pop("password_hash", None)
                    return admin
        cookie = self.headers.get("Cookie") or ""
        m = re.search(r"pac_session=([^;]+)", cookie)
        if not m:
            return None
        row = db.query_one(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token=? AND s.expires_at>? AND u.active=1",
            (m.group(1), db.iso(db.now_utc())),
        )
        if row:
            row.pop("password_hash", None)
        return row

    def require_user(self, admin=False):
        user = self.current_user()
        if not user:
            self.send_json({"error": "Chưa đăng nhập"}, 401)
            return None
        if admin and user["role"] not in ("admin", "owner"):
            self.send_json({"error": "Chỉ quản trị viên mới có quyền này"}, 403)
            return None
        return user

    # ---- định tuyến
    def do_GET(self):
        parsed = urlparse(self.path)
        path, qs = parsed.path, {k: v[0] for k, v in parse_qs(parsed.query).items()}
        try:
            self.route("GET", path, qs, {})
        except Exception as e:
            self.send_json({"error": f"Lỗi máy chủ: {e}"}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            self.route("POST", parsed.path, {}, self.read_json())
        except Exception as e:
            self.send_json({"error": f"Lỗi máy chủ: {e}"}, 500)

    def do_PUT(self):
        parsed = urlparse(self.path)
        try:
            self.route("PUT", parsed.path, {}, self.read_json())
        except Exception as e:
            self.send_json({"error": f"Lỗi máy chủ: {e}"}, 500)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        try:
            self.route("DELETE", parsed.path, {}, {})
        except Exception as e:
            self.send_json({"error": f"Lỗi máy chủ: {e}"}, 500)

    def route(self, method, path, qs, body):
        # Trang tĩnh
        if method == "GET" and (path == "/" or path.startswith("/static/")):
            return self.serve_static("index.html" if path == "/" else path[len("/static/"):])

        # Webhook Pancake (cần Pancake Support bật + endpoint HTTPS công khai)
        if method == "POST" and path == "/webhook/pancake":
            return self.webhook(body)

        if method == "GET" and path == "/api/license":
            return self.send_json({**lic.status(), "plan_tier": lic.plan(),
                                   "features": lic.features()})
        if method == "POST" and path == "/api/license/activate":
            payload = lic.activate((body or {}).get("key", ""))
            if not payload:
                return self.send_json({"error": "Mã kích hoạt không hợp lệ. "
                                       "Hãy kiểm tra lại hoặc liên hệ nơi bán để được cấp mã."}, 400)
            return self.send_json({"ok": True, **lic.status()})
        if method == "GET" and path == "/api/setup-status":
            return self.send_json({"needs_setup": db.query_one("SELECT id FROM users LIMIT 1") is None})
        if method == "POST" and path == "/api/setup":
            return self.setup_account(body)
        if method == "POST" and path == "/api/login":
            return self.login(body)
        if method == "POST" and path == "/api/register":
            return self.register(body)
        if method == "POST" and path == "/api/logout":
            return self.logout()

        user = self.require_user()
        if not user:
            return
        if path in ("/api/history/export.csv", "/api/reports") and not lic.has_feature("export"):
            return self.send_json({"error": "Tính năng này thuộc gói Nâng cao. "
                                   "Hãy mua gói hoặc liên hệ quản trị viên để được cấp mã kích hoạt."}, 403)
        perm = required_permission(method, path)
        if perm and not has_perm(user, perm):
            return self.send_json(
                {"error": "Tài khoản của bạn chưa được cấp quyền dùng tính năng này. "
                          "Hãy liên hệ quản trị viên."}, 403)
        if path.startswith("/api/users"):
            return self.user_routes(method, path, body, user)

        m = re.match(r"^/api/customers/(\d+)(?:/([a-z-]+))?$", path)
        if m:
            return self.customer_routes(method, int(m.group(1)), m.group(2), body, user)
        if method == "GET" and path == "/api/tags":
            tags = set()
            for r in db.query("SELECT tags FROM customers WHERE tags IS NOT NULL AND tags<>'[]'"):
                try:
                    tags.update(json.loads(r["tags"]))
                except ValueError:
                    pass
            return self.send_json({"tags": sorted(tags)})
        if path == "/api/promotions" or re.match(r"^/api/promotions/\d+(/toggle)?$", path):
            return self.promotion_routes(method, path, body, user)
        if method == "POST" and path == "/api/ai-lab/test":
            question = (body.get("question") or "").strip()
            if not question:
                return self.send_json({"error": "Hãy nhập câu hỏi mẫu."}, 400)
            brand_id = body.get("brand_id")
            page = {"brand_id": brand_id} if brand_id else None
            sample = {"name": body.get("customer_name") or "Khách mẫu", "gender": ""}
            intent = engine.classify_intent(question)
            reply = engine.personalize_message(
                engine.generate_auto_reply(sample, question, page), sample, 0)
            escalate = intent in ("complaint", "refund_return", "human_support")
            return self.send_json({"intent": intent, "reply": reply,
                                   "decision": "ESCALATE_TO_HUMAN" if escalate else "AUTO_REPLY"})
        if path == "/api/order-drafts" or re.match(r"^/api/order-drafts/\d+/(confirm|cancel)$", path):
            return self.order_draft_routes(method, path, body, user)
        if path == "/api/ai-drafts" or re.match(r"^/api/ai-drafts/\d+/(approve|reject)$", path):
            return self.ai_draft_routes(method, path, body, user)
        if path == "/api/products" or re.match(r"^/api/products/\d+$", path):
            return self.product_routes(method, path, body, user)
        if path == "/api/brands" or re.match(r"^/api/brands/\d+$", path):
            return self.brand_routes(method, path, body, user)
        m = re.match(r"^/api/(campaigns|templates|pages)(?:/(\d+))?(?:/([a-z-]+))?$", path)
        if m:
            return self.crud_routes(method, m.group(1), m.group(2), m.group(3), body, user)
        m = re.match(r"^/api/scheduled/(\d+)/cancel$", path)
        if m and method == "POST":
            db.execute("UPDATE scheduled SET status='cancelled', cancel_reason='manual' "
                       "WHERE id=? AND status='pending'", (int(m.group(1)),))
            return self.send_json({"ok": True})

        if method == "GET" and path == "/api/me":
            user = dict(user)
            user["permissions"] = user_permissions(user)
            return self.send_json({"user": user, "version": updater.current_version(),
                                   "desktop": os.environ.get("PAC_DESKTOP") == "1"})
        if method == "POST" and path == "/api/shutdown":
            if os.environ.get("PAC_DESKTOP") != "1":
                return self.send_json({"error": "Chỉ dùng trong bản app desktop"}, 400)
            if user["role"] not in ("admin", "owner"):
                return self.send_json({"error": "Chỉ quản trị viên mới tắt được ứng dụng"}, 403)
            db.audit(user["id"], "shutdown_app")
            self.send_json({"ok": True})
            threading.Timer(0.5, lambda: os._exit(0)).start()
            return
        if method == "POST" and path == "/api/change-password":
            return self.change_password(body, user)
        if method == "GET" and path == "/api/notifications":
            return self.notifications(user)
        if method == "GET" and path == "/api/dashboard":
            return self.dashboard(qs)
        if method == "GET" and path == "/api/customers":
            return self.list_customers(qs)
        if method == "POST" and path == "/api/remote-support":
            if user["role"] not in ("admin", "owner"):
                return self.send_json({"error": "Chỉ quản trị viên mới bật hỗ trợ từ xa"}, 403)
            if body.get("enabled"):
                import secrets as _sec, hashlib as _h
                code = _sec.token_urlsafe(24)
                db.set_setting("remote_support_enabled", "1")
                db.set_setting("remote_support_code_hash", _h.sha256(code.encode()).hexdigest())
                # Mã tự hết hạn sau 2 giờ để khách quên tắt cũng an toàn
                db.set_setting("remote_support_expires",
                               db.iso(db.now_utc() + timedelta(hours=2)))
                address = _start_remote_tunnel()
                return self.send_json({"enabled": True, "code": code, "address": address,
                    "note": "Gửi địa chỉ và mã này cho người hỗ trợ. Mã tự hết hạn sau 2 giờ, bấm tắt là đóng ngay."})
            db.set_setting("remote_support_enabled", "0")
            db.set_setting("remote_support_code_hash", "")
            db.set_setting("remote_support_expires", "")
            _stop_remote_tunnel()
            return self.send_json({"enabled": False})
        if method == "GET" and path == "/api/today":
            rows = db.query(
                "SELECT * FROM customers WHERE blocked=0 AND opted_out=0 "
                "ORDER BY last_customer_at DESC LIMIT 200")
            for r in rows:
                r.update(engine.lead_score(r))
                r["best_hour"] = engine.best_send_hour(r["id"])
            rows.sort(key=lambda r: -r["score"])
            return self.send_json({"today": rows[:30]})
        if method == "GET" and path == "/api/scheduled":
            rows = db.query(
                "SELECT s.*, c.name customer_name, c.product, cp.name campaign_name "
                "FROM scheduled s JOIN customers c ON c.id=s.customer_id "
                "LEFT JOIN campaigns cp ON cp.id=s.campaign_id "
                "ORDER BY CASE s.status WHEN 'pending' THEN 0 ELSE 1 END, s.scheduled_at DESC LIMIT 300")
            return self.send_json({"scheduled": rows})
        if method == "GET" and path == "/api/history":
            return self.history(qs)
        if method == "GET" and path == "/api/history/export.csv":
            return self.history_csv(qs)
        if method == "GET" and path == "/api/reports":
            return self.reports(qs)
        if method == "GET" and path == "/api/backup/download":
            if not has_perm(user, "settings.manage"):
                return self.send_json({"error": "Chỉ quản trị viên mới sao lưu được dữ liệu."}, 403)
            import sqlite3 as _sq, tempfile as _tf, os as _os
            tmp = _tf.NamedTemporaryFile(delete=False, suffix=".db")
            tmp.close()
            src = _sq.connect(db.DB_PATH)
            dst = _sq.connect(tmp.name)
            src.backup(dst)
            dst.close(); src.close()
            data = open(tmp.name, "rb").read()
            _os.unlink(tmp.name)
            db.audit(user["id"], "backup_download", f"{len(data)} bytes")
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition",
                             'attachment; filename="pancake-auto-care-backup.db"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if method == "GET" and path == "/api/settings":
            return self.get_settings()
        if method == "PUT" and path == "/api/settings":
            return self.put_settings(body, user)
        if method == "GET" and path == "/api/update/check":
            try:
                return self.send_json(updater.check_update(db.get_setting("update_url") or "https://raw.githubusercontent.com/duckayvo/pancake-auto-care/main/update.json"))
            except Exception as e:
                return self.send_json({"error": f"Không kiểm tra được cập nhật: {e}"}, 400)
        if method == "POST" and path == "/api/update/apply":
            try:
                result = updater.apply_update(db.get_setting("update_url") or "https://raw.githubusercontent.com/duckayvo/pancake-auto-care/main/update.json")
            except Exception as e:
                return self.send_json({"error": f"Cập nhật thất bại: {e}"}, 400)
            db.audit(user["id"], "apply_update", json.dumps(result, ensure_ascii=False))
            return self.send_json(result)
        if method == "POST" and path == "/api/engine/run":
            summary = engine.run_tick()
            db.audit(user["id"], "engine_run", json.dumps(summary, ensure_ascii=False))
            return self.send_json({"ok": True, "summary": summary})
        if method == "GET" and path == "/api/audit":
            rows = db.query("SELECT a.*, u.username FROM audit_log a "
                            "LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 200")
            return self.send_json({"audit": rows})
        return self.send_json({"error": "Không tìm thấy"}, 404)

    def serve_static(self, name):
        name = os.path.basename(name)
        full = os.path.join(STATIC_DIR, name)
        if not os.path.isfile(full):
            return self.send_json({"error": "Không tìm thấy file"}, 404)
        types = {".html": "text/html", ".js": "application/javascript",
                 ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml"}
        ext = os.path.splitext(name)[1]
        with open(full, "rb") as f:
            data = f.read()
        etag = '"' + hashlib.sha256(data).hexdigest()[:16] + '"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", types.get(ext, "application/octet-stream") + "; charset=utf-8")
        if ext in (".js", ".css", ".html") and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            data = gzip.compress(data, 6)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ---- xác thực
    def setup_account(self, body):
        """Đăng ký tài khoản chủ app lần đầu (máy mới cài, chưa có tài khoản nào)."""
        if db.query_one("SELECT id FROM users LIMIT 1"):
            return self.send_json({"error": "App đã có tài khoản chủ. Hãy đăng nhập hoặc đăng ký tài khoản nhân viên chờ duyệt."}, 400)
        username = (body.get("username") or "").strip()
        display_name = (body.get("display_name") or "").strip() or username
        password = body.get("password") or ""
        if not re.match(r"^[A-Za-z0-9_.@+-]{3,60}$", username):
            return self.send_json({"error": "Tên đăng nhập là email hoặc số điện thoại, 3-60 ký tự"}, 400)
        if len(password) < 8:
            return self.send_json({"error": "Mật khẩu cần ít nhất 8 ký tự"}, 400)
        uid = db.execute(
            "INSERT INTO users(username,password_hash,display_name,role,permissions,active,"
            "must_change_password,created_at) VALUES(?,?,?,'admin','[]',1,0,?)",
            (username, security.hash_password(password), display_name, db.iso(db.now_utc())))
        db.audit(uid, "setup_owner_account", username)
        return self.login({"username": username, "password": password})

    def login(self, body):
        row = db.query_one("SELECT * FROM users WHERE username=?", (body.get("username", ""),))
        if not row or not security.verify_password(body.get("password", ""), row["password_hash"]):
            return self.send_json({"error": "Sai tên đăng nhập hoặc mật khẩu"}, 401)
        if not row.get("active", 1):
            return self.send_json(
                {"error": "Tài khoản đang chờ quản trị viên duyệt hoặc đã bị khoá. "
                          "Hãy liên hệ quản trị viên."}, 403)
        token = security.new_session_token()
        now = db.now_utc()
        db.execute("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)",
                   (token, row["id"], db.iso(now), db.iso(now + timedelta(days=7))))
        db.audit(row["id"], "login", row["username"])
        user = {k: row[k] for k in ("id", "username", "display_name", "role", "must_change_password")}
        user["permissions"] = user_permissions(row)
        return self.send_json({"user": user}, extra_headers={
            "Set-Cookie": f"pac_session={token}; HttpOnly; Path=/; Max-Age=604800; SameSite=Lax"})

    def register(self, body):
        """Tự đăng ký: tài khoản tạo ở trạng thái chờ duyệt, chưa có quyền nào.
        Quản trị viên duyệt + cấp quyền trong mục Tài khoản."""
        username = (body.get("username") or "").strip()
        display_name = (body.get("display_name") or "").strip() or username
        password = body.get("password") or ""
        if not re.match(r"^[A-Za-z0-9_.-]{3,40}$", username):
            return self.send_json(
                {"error": "Tên đăng nhập cần 3-40 ký tự, chỉ gồm chữ, số, dấu . _ -"}, 400)
        if len(password) < 8:
            return self.send_json({"error": "Mật khẩu cần ít nhất 8 ký tự"}, 400)
        if db.query_one("SELECT id FROM users WHERE username=?", (username,)):
            return self.send_json({"error": "Tên đăng nhập đã tồn tại"}, 400)
        uid = db.execute(
            "INSERT INTO users(username,password_hash,display_name,role,permissions,active,"
            "must_change_password,created_at) VALUES(?,?,?,'staff','[]',0,0,?)",
            (username, security.hash_password(password), display_name, db.iso(db.now_utc())))
        db.audit(uid, "register_pending", username)
        return self.send_json(
            {"ok": True,
             "message": "Đăng ký thành công. Tài khoản đang chờ quản trị viên duyệt "
                        "và cấp quyền sử dụng."})

    def user_routes(self, method, path, body, user):
        if method == "GET" and path == "/api/users":
            rows = db.query(
                "SELECT id,username,display_name,role,permissions,active,"
                "must_change_password,created_at FROM users ORDER BY active, id")
            for r in rows:
                r["permissions"] = user_permissions(r)
            return self.send_json({"users": rows, "all_permissions": ALL_PERMISSIONS})
        now = db.iso(db.now_utc())
        if method == "POST" and path == "/api/users":
            username = (body.get("username") or "").strip()
            password = body.get("password") or ""
            if not re.match(r"^[A-Za-z0-9_.-]{3,40}$", username):
                return self.send_json({"error": "Tên đăng nhập không hợp lệ (3-40 ký tự)"}, 400)
            if len(password) < 8:
                return self.send_json({"error": "Mật khẩu cần ít nhất 8 ký tự"}, 400)
            if db.query_one("SELECT id FROM users WHERE username=?", (username,)):
                return self.send_json({"error": "Tên đăng nhập đã tồn tại"}, 400)
            perms = [p for p in body.get("permissions", []) if p in ALL_PERMISSIONS]
            uid = db.execute(
                "INSERT INTO users(username,password_hash,display_name,role,permissions,active,"
                "must_change_password,created_at) VALUES(?,?,?,?,?,?,1,?)",
                (username, security.hash_password(password),
                 (body.get("display_name") or username).strip(),
                 "admin" if body.get("role") == "admin" else "staff",
                 json.dumps(perms), 1 if body.get("active", True) else 0, now))
            db.audit(user["id"], "create_user", username)
            return self.send_json({"id": uid})
        m = re.match(r"^/api/users/(\d+)$", path)
        if not m:
            return self.send_json({"error": "Không tìm thấy"}, 404)
        uid = int(m.group(1))
        target = db.query_one("SELECT * FROM users WHERE id=?", (uid,))
        if not target:
            return self.send_json({"error": "Không tìm thấy tài khoản"}, 404)
        if method == "PUT":
            if target["role"] == "owner" and user["role"] != "owner":
                return self.send_json(
                    {"error": "Chỉ chủ sở hữu mới sửa được tài khoản chủ sở hữu"}, 403)
            role = body.get("role", target["role"])
            if role not in ("owner", "admin", "staff"):
                role = "staff"
            if role == "owner" and user["role"] != "owner":
                return self.send_json(
                    {"error": "Chỉ chủ sở hữu mới cấp quyền chủ sở hữu"}, 403)
            active = 1 if body.get("active", target["active"]) else 0
            if uid == user["id"] and (not active or role != target["role"]):
                return self.send_json(
                    {"error": "Không thể tự khoá hoặc tự hạ quyền tài khoản của chính bạn"}, 400)
            perms = [p for p in body.get("permissions",
                    json.loads(target.get("permissions") or "[]")) if p in ALL_PERMISSIONS]
            db.execute(
                "UPDATE users SET display_name=?, role=?, permissions=?, active=? WHERE id=?",
                ((body.get("display_name") or target["display_name"]).strip(),
                 role, json.dumps(perms), active, uid))
            if body.get("password"):
                if len(body["password"]) < 8:
                    return self.send_json({"error": "Mật khẩu cần ít nhất 8 ký tự"}, 400)
                db.execute("UPDATE users SET password_hash=?, must_change_password=1 WHERE id=?",
                           (security.hash_password(body["password"]), uid))
            if not active:
                db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            db.audit(user["id"], "update_user",
                     f"{target['username']} role={role} active={active} perms={len(perms)}")
            return self.send_json({"ok": True})
        if method == "DELETE":
            if target["role"] == "owner":
                return self.send_json(
                    {"error": "Không thể xoá tài khoản chủ sở hữu"}, 403)
            if uid == user["id"]:
                return self.send_json({"error": "Không thể xoá tài khoản của chính bạn"}, 400)
            if target["role"] == "admin" and user["role"] != "owner":
                admins = db.query_one(
                    "SELECT COUNT(*) n FROM users WHERE role IN ('admin','owner') AND active=1")["n"]
                if admins <= 1:
                    return self.send_json(
                        {"error": "Không thể xoá quản trị viên duy nhất còn lại"}, 400)
            db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            db.execute("DELETE FROM users WHERE id=?", (uid,))
            db.audit(user["id"], "delete_user", target["username"])
            return self.send_json({"ok": True})
        return self.send_json({"error": "Không hỗ trợ"}, 405)

    def logout(self):
        cookie = self.headers.get("Cookie") or ""
        m = re.search(r"pac_session=([^;]+)", cookie)
        if m:
            db.execute("DELETE FROM sessions WHERE token=?", (m.group(1),))
        return self.send_json({"ok": True}, extra_headers={
            "Set-Cookie": "pac_session=; HttpOnly; Path=/; Max-Age=0"})

    def change_password(self, body, user):
        row = db.query_one("SELECT * FROM users WHERE id=?", (user["id"],))
        if not security.verify_password(body.get("current_password", ""), row["password_hash"]):
            return self.send_json({"error": "Mật khẩu hiện tại không đúng"}, 400)
        new = body.get("new_password", "")
        if len(new) < 8:
            return self.send_json({"error": "Mật khẩu mới cần ít nhất 8 ký tự"}, 400)
        db.execute("UPDATE users SET password_hash=?, must_change_password=0 WHERE id=?",
                   (security.hash_password(new), user["id"]))
        db.audit(user["id"], "change_password")
        return self.send_json({"ok": True})

    def webhook(self, body):
        secret = security.decrypt_secret(db.get_setting("webhook_secret_enc"))
        provided = self.headers.get("X-Webhook-Secret") or body.get("secret") or ""
        if secret and provided != secret:
            return self.send_json({"error": "Sai webhook secret"}, 403)
        event_id = str(body.get("event_id") or body.get("id") or "")
        if event_id:
            if db.query_one("SELECT event_id FROM webhook_events WHERE event_id=?", (event_id,)):
                return self.send_json({"ok": True, "duplicate": True})
            db.execute("INSERT INTO webhook_events(event_id,received_at,payload) VALUES(?,?,?)",
                       (event_id, db.iso(db.now_utc()), json.dumps(body)[:4000]))
        # Sự kiện tin nhắn khách (nếu Pancake gửi kèm đủ thông tin hội thoại)
        conv_id = str(body.get("conversation_id") or "")
        page_id = str(body.get("page_id") or "")
        text = body.get("message") or ""
        if conv_id and text:
            page = db.query_one("SELECT * FROM pages WHERE page_id=?", (page_id,))
            cust = db.query_one(
                "SELECT * FROM customers WHERE conversation_id=? AND page_ref=?",
                (conv_id, page["id"] if page else None))
            if cust:
                engine.record_customer_message(cust["id"], text, event_id or None)
        return self.send_json({"ok": True})

    def notifications(self, user):
        """Trung tâm thông báo: việc cần chú ý, lọc theo quyền của tài khoản."""
        engine.refresh_statuses()
        items = []
        if has_perm(user, "customers.view"):
            due = db.query_one(
                "SELECT COUNT(*) n FROM customers WHERE status='due'")["n"]
            if due:
                items.append({"type": "due", "count": due, "view": "customers",
                              "time": db.iso(db.now_utc())})
        if has_perm(user, "users.manage"):
            pending = db.query_one(
                "SELECT COUNT(*) n FROM users WHERE active=0")["n"]
            if pending:
                items.append({"type": "pending_users", "count": pending,
                              "view": "users", "time": db.iso(db.now_utc())})
        if has_perm(user, "pancake.view"):
            for p in db.query("SELECT name,last_error FROM pages WHERE status='error'"):
                items.append({"type": "page_error", "count": 1, "view": "pancake",
                              "detail": p["name"], "time": db.iso(db.now_utc())})
        if has_perm(user, "history.view"):
            for h in db.query(
                    "SELECT h.status,h.content,h.sent_at,c.name customer_name "
                    "FROM history h LEFT JOIN customers c ON c.id=h.customer_id "
                    "WHERE h.status IN ('replied','converted','failed') "
                    "ORDER BY h.id DESC LIMIT 10"):
                items.append({"type": h["status"], "count": 1, "view": "history",
                              "detail": h["customer_name"] or h["content"],
                              "time": h["sent_at"]})
        return self.send_json({"notifications": items, "total": len(items)})

    # ---- tổng quan / báo cáo
    def _local_bounds(self, date_from, date_to):
        """Ngày địa phương (theo timezone_offset_hours, mặc định VN +7)
        -> khoảng UTC ISO để so với sent_at/created_at lưu dạng UTC."""
        from datetime import datetime, timezone
        try:
            off = float(db.get_setting("timezone_offset_hours", "7"))
        except (TypeError, ValueError):
            off = 7.0
        start = datetime.fromisoformat(f"{date_from}T00:00:00").replace(tzinfo=timezone.utc) - timedelta(hours=off)
        end = datetime.fromisoformat(f"{date_to}T23:59:59").replace(tzinfo=timezone.utc) - timedelta(hours=off)
        return db.iso(start), db.iso(end)

    def dashboard(self, qs):
        engine.refresh_statuses()
        days = int(qs.get("days", 7))
        page_ref = qs.get("page_id")
        date_from, date_to = qs.get("from"), qs.get("to")
        where, params = "", []
        if page_ref:
            where, params = "WHERE page_ref=?", [int(page_ref)]
        def count(sql, p=()):
            return db.query_one(sql, p)["n"]
        today_start, _today_end = self._local_bounds(engine.local_now().strftime("%Y-%m-%d"), engine.local_now().strftime("%Y-%m-%d"))
        since = db.iso(db.now_utc() - timedelta(days=days))
        until = db.iso(db.now_utc() + timedelta(days=1))
        if date_from and date_to:
            since, until = self._local_bounds(date_from, date_to)
        kpi = {
            "total": count(f"SELECT COUNT(*) n FROM customers {where}", params),
            "waiting": count(f"SELECT COUNT(*) n FROM customers {where} "
                             f"{'AND' if where else 'WHERE'} status IN ('waiting','new_consulted')", params),
            "due": count(f"SELECT COUNT(*) n FROM customers {where} "
                         f"{'AND' if where else 'WHERE'} status='due'", params),
            "sent_today": count("SELECT COUNT(*) n FROM history WHERE status='success' AND sent_at>=?",
                                (today_start,)),
            "sent_success": count("SELECT COUNT(*) n FROM history WHERE status='success' AND sent_at BETWEEN ? AND ?",
                                  (since, until)),
            "replied": count("SELECT COUNT(*) n FROM history WHERE status='replied' AND sent_at BETWEEN ? AND ?",
                             (since, until)),
            "converted": count("SELECT COUNT(*) n FROM history WHERE status='converted' AND sent_at BETWEEN ? AND ?",
                               (since, until)),
        }
        kpi["conversion_rate"] = round(100 * kpi["converted"] / kpi["sent_success"], 1) \
            if kpi["sent_success"] else 0
        kpi["response_rate"] = round(100 * kpi["replied"] / kpi["sent_success"], 1) \
            if kpi["sent_success"] else 0

        daily = []
        if date_from and date_to:
            from datetime import date as _date
            start_day = _date.fromisoformat(date_from)
            end_day = _date.fromisoformat(date_to)
            span = max(0, min((end_day - start_day).days, 366))
            day_list = [start_day + timedelta(days=i) for i in range(span + 1)]
        else:
            day_list = [(engine.local_now() - timedelta(days=d)).date() for d in range(days - 1, -1, -1)]
        for day in day_list:
            start, end = self._local_bounds(str(day), str(day))
            daily.append({
                "date": str(day),
                "sent": count("SELECT COUNT(*) n FROM history WHERE status='success' AND sent_at BETWEEN ? AND ?", (start, end)),
                "replied": count("SELECT COUNT(*) n FROM history WHERE status='replied' AND sent_at BETWEEN ? AND ?", (start, end)),
                "converted": count("SELECT COUNT(*) n FROM history WHERE status='converted' AND sent_at BETWEEN ? AND ?", (start, end)),
            })
        status_dist = db.query(f"SELECT status, COUNT(*) n FROM customers {where} GROUP BY status", params)
        by_campaign = db.query(
            "SELECT cp.name, "
            "SUM(CASE WHEN h.status='success' THEN 1 ELSE 0 END) sent, "
            "SUM(CASE WHEN h.status='replied' THEN 1 ELSE 0 END) replied, "
            "SUM(CASE WHEN h.status='converted' THEN 1 ELSE 0 END) converted "
            "FROM history h LEFT JOIN campaigns cp ON cp.id=h.campaign_id "
            "WHERE h.sent_at BETWEEN ? AND ? GROUP BY cp.name", (since, until))
        by_page = db.query(
            "SELECT p.name, COUNT(*) total, "
            "SUM(CASE WHEN c.status='purchased' THEN 1 ELSE 0 END) purchased, "
            "SUM(CASE WHEN c.status='replied' THEN 1 ELSE 0 END) replied "
            "FROM customers c LEFT JOIN pages p ON p.id=c.page_ref GROUP BY p.name")
        pages = [public_page(p) for p in db.query("SELECT * FROM pages ORDER BY id")]
        return self.send_json({"kpi": kpi, "daily": daily, "status_dist": status_dist,
                               "by_campaign": by_campaign, "by_page": by_page, "pages": pages})

    def reports(self, qs):
        days = int(qs.get("days", 30))
        date_from, date_to = qs.get("from"), qs.get("to")
        since = db.iso(db.now_utc() - timedelta(days=days))
        until = db.iso(db.now_utc() + timedelta(days=1))
        if date_from and date_to:
            since, until = self._local_bounds(date_from, date_to)
        rows = db.query(
            "SELECT cp.name campaign, h.step, "
            "SUM(CASE WHEN h.status='success' THEN 1 ELSE 0 END) sent, "
            "SUM(CASE WHEN h.status='failed' THEN 1 ELSE 0 END) failed, "
            "SUM(CASE WHEN h.status='replied' THEN 1 ELSE 0 END) replied, "
            "SUM(CASE WHEN h.status='converted' THEN 1 ELSE 0 END) converted, "
            "SUM(CASE WHEN h.status='stopped' THEN 1 ELSE 0 END) stopped "
            "FROM history h LEFT JOIN campaigns cp ON cp.id=h.campaign_id "
            "WHERE h.created_at BETWEEN ? AND ? GROUP BY cp.name, h.step ORDER BY cp.name, h.step", (since, until))
        return self.send_json({"rows": rows, "days": days})

    # ---- khách hàng
    def list_customers(self, qs):
        sql = "SELECT * FROM customers WHERE 1=1"
        params = []
        if qs.get("search"):
            sql += " AND (name LIKE ? OR product LIKE ? OR conversation_id LIKE ?)"
            params += [f"%{qs['search']}%"] * 3
        if qs.get("status"):
            sql += " AND status=?"
            params.append(qs["status"])
        if qs.get("page_id"):
            sql += " AND page_ref=?"
            params.append(int(qs["page_id"]))
        if qs.get("from"):
            sql += " AND substr(last_customer_at,1,10)>=?"
            params.append(qs["from"])
        if qs.get("to"):
            sql += " AND substr(last_customer_at,1,10)<=?"
            params.append(qs["to"])
        sort = qs.get("sort", "next_followup_at")
        if sort not in ("next_followup_at", "last_customer_at", "last_staff_at", "name", "followups_sent"):
            sort = "next_followup_at"
        try:
            limit = max(1, min(1000, int(qs.get("limit") or 200)))
        except (TypeError, ValueError):
            limit = 200
        sql += f" ORDER BY updated_at DESC LIMIT {limit}"
        rows = [public_customer(c) for c in db.query(sql, params)]
        return self.send_json({"customers": rows})

    def customer_routes(self, method, cid, action, body, user):
        cust = db.query_one("SELECT * FROM customers WHERE id=?", (cid,))
        if not cust:
            return self.send_json({"error": "Không tìm thấy khách hàng"}, 404)
        if method == "GET" and not action:
            data = public_customer(cust)
            data["messages"] = db.query(
                "SELECT * FROM messages WHERE customer_id=? ORDER BY id", (cid,))
            data["history"] = db.query(
                "SELECT * FROM history WHERE customer_id=? ORDER BY id DESC LIMIT 100", (cid,))
            data["scheduled"] = db.query(
                "SELECT * FROM scheduled WHERE customer_id=? ORDER BY id DESC LIMIT 20", (cid,))
            return self.send_json({"customer": data})
        if method != "POST":
            return self.send_json({"error": "Không hỗ trợ"}, 405)
        now = db.iso(db.now_utc())
        if action == "pause":
            db.execute("UPDATE customers SET paused=1, updated_at=? WHERE id=?", (now, cid))
            db.execute("UPDATE scheduled SET status='cancelled', cancel_reason='paused' "
                       "WHERE customer_id=? AND status='pending'", (cid,))
        elif action == "resume":
            db.execute("UPDATE customers SET paused=0, updated_at=? WHERE id=?", (now, cid))
            engine.refresh_statuses()
        elif action == "exclude":
            db.execute("UPDATE customers SET excluded=1, updated_at=? WHERE id=?", (now, cid))
            engine.stop_sequence(cid, "excluded", cust["status"])
        elif action == "include":
            db.execute("UPDATE customers SET excluded=0, stop_reason='', updated_at=? WHERE id=?",
                       (now, cid))
            engine.refresh_statuses()
        elif action == "mark-order":
            db.execute("UPDATE customers SET order_status='ordered' WHERE id=?", (cid,))
            engine.stop_sequence(cid, "purchased", "purchased")
            db.execute("INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
                       " VALUES(?,?,0,'Khách đã chuyển đổi thành đơn hàng (đánh dấu thủ công)',?,'converted',?)",
                       (cid, cust.get("campaign_id"), now, now))
        elif action == "mark-resolved":
            db.execute("UPDATE customers SET resolved=1 WHERE id=?", (cid,))
            engine.stop_sequence(cid, "resolved", "stopped")
        elif action == "set-gender":
            g = (body or {}).get("gender", "")
            if g in ("male", "female", ""):
                db.execute("UPDATE customers SET gender=?, updated_at=? WHERE id=?", (g, now, cid))
        elif action == "mark-blocked":
            db.execute("UPDATE customers SET blocked=1, updated_at=? WHERE id=?", (now, cid))
            engine.stop_sequence(cid, "blocked", "stopped")
        elif action == "unblock":
            db.execute("UPDATE customers SET blocked=0, stop_reason='', status='waiting', updated_at=? WHERE id=?", (now, cid))
        elif action == "opt-out":
            db.execute("UPDATE customers SET opted_out=1 WHERE id=?", (cid,))
            engine.stop_sequence(cid, "opt_out", "stopped")
        elif action == "simulate":
            page = db.query_one("SELECT * FROM pages WHERE id=?", (cust["page_ref"],))
            if not page or page["mode"] != "sandbox":
                return self.send_json({"error": "Mô phỏng chỉ dùng cho Page sandbox"}, 400)
            kind = body.get("type")
            if kind == "reply":
                engine.record_customer_message(cid, body.get("text") or "Dạ mình xem rồi, shop tư vấn thêm giúp mình nhé")
            elif kind == "order":
                engine.record_customer_message(cid, "Shop ơi mình chốt đơn, đặt hàng giúp mình nhé")
            elif kind == "optout":
                engine.record_customer_message(cid, "Đừng nhắn nữa nhé shop")
            elif kind == "staff":
                engine.record_staff_message(cid, body.get("text") or "Dạ em tư vấn tiếp cho mình đây ạ")
            else:
                return self.send_json({"error": "Loại mô phỏng không hợp lệ"}, 400)
        elif action == "ai-message":
            page = db.query_one("SELECT * FROM pages WHERE id=?", (cust["page_ref"],))
            page_name = page["name"].replace(" (Sandbox)", "") if page else ""
            text = engine.generate_ai_message(
                cust, page_name, body.get("style", "friendly"),
                int(body.get("step", cust["followups_sent"] + 1)))
            return self.send_json({"text": text})
        elif action == "send-now":
            campaign = engine.campaign_for(cust)
            if not campaign:
                return self.send_json({"error": "Chưa có chiến dịch đang hoạt động"}, 400)
            sched = engine.ensure_schedule(cust, campaign)
            if not sched:
                return self.send_json({"error": "Khách đã hết số lần chăm sóc của chiến dịch"}, 400)
            if sched["status"] != "pending":
                return self.send_json({"error": "Lịch chăm sóc này đã được xử lý"}, 400)
            result = engine.send_followup(sched, manual=True)
            db.audit(user["id"], "send_now", f"customer={cid} result={result.get('sent')}")
            return self.send_json(result)
        elif action == "update":
            allowed = {"name", "product", "salesperson", "campaign_id"}
            sets = {k: body[k] for k in allowed if k in body}
            if sets:
                clause = ", ".join(f"{k}=?" for k in sets)
                db.execute(f"UPDATE customers SET {clause}, updated_at=? WHERE id=?",
                           (*sets.values(), now, cid))
        else:
            return self.send_json({"error": "Hành động không hợp lệ"}, 400)
        db.audit(user["id"], f"customer_{action}", f"customer={cid}")
        return self.send_json({"customer": public_customer(
            db.query_one("SELECT * FROM customers WHERE id=?", (cid,)))})

    # ---- CRUD chiến dịch / mẫu tin / Page
    def promotion_routes(self, method, path, body, user):
        now = db.iso(db.now_utc())
        m = re.match(r"^/api/promotions/(\d+)(/toggle)?$", path)
        if method == "GET":
            rows = db.query(
                "SELECT p.*, b.name AS brand_name FROM promotions p "
                "LEFT JOIN brands b ON b.id=p.brand_id ORDER BY p.active DESC, p.id DESC")
            return self.send_json({"promotions": rows})
        if method == "POST" and not m:
            if not (body.get("name") or "").strip():
                return self.send_json({"error": "Hãy nhập tên chương trình ưu đãi."}, 400)
            rid = db.execute(
                "INSERT INTO promotions(brand_id,name,content,active,created_at) VALUES(?,?,?,1,?)",
                (body.get("brand_id") or None, body["name"].strip(),
                 body.get("content", ""), now))
            return self.send_json({"ok": True, "id": rid})
        if m and method == "POST" and m.group(2):
            row = db.query_one("SELECT * FROM promotions WHERE id=?", (int(m.group(1)),))
            if not row:
                return self.send_json({"error": "Không tìm thấy chương trình."}, 404)
            new_active = 0 if row["active"] else 1
            db.execute("UPDATE promotions SET active=? WHERE id=?", (new_active, row["id"]))
            return self.send_json({"ok": True, "active": new_active})
        if m and method == "DELETE":
            db.execute("DELETE FROM promotions WHERE id=?", (int(m.group(1)),))
            return self.send_json({"ok": True})
        return self.send_json({"error": "Không hỗ trợ thao tác này."}, 405)

    def order_draft_routes(self, method, path, body, user):
        if method == "GET":
            rows = db.query(
                "SELECT o.*, c.name AS customer_name FROM order_drafts o "
                "JOIN customers c ON c.id=o.customer_id ORDER BY o.id DESC LIMIT 200")
            return self.send_json({"order_drafts": rows})
        m = re.match(r"^/api/order-drafts/(\d+)/(confirm|cancel)$", path)
        if m and method == "POST":
            status = "confirmed" if m.group(2) == "confirm" else "cancelled"
            db.execute("UPDATE order_drafts SET status=? WHERE id=? AND status='pending'",
                       (status, int(m.group(1))))
            return self.send_json({"ok": True, "status": status})
        return self.send_json({"error": "Không hỗ trợ thao tác này."}, 405)

    def ai_draft_routes(self, method, path, body, user):
        if method == "GET":
            rows = db.query(
                "SELECT d.*, c.name AS customer_name FROM ai_drafts d "
                "JOIN customers c ON c.id=d.customer_id WHERE d.status='pending' "
                "ORDER BY d.id DESC LIMIT 100")
            return self.send_json({"drafts": rows})
        m = re.match(r"^/api/ai-drafts/(\d+)/(approve|reject)$", path)
        if m and method == "POST":
            draft = db.query_one("SELECT * FROM ai_drafts WHERE id=?", (int(m.group(1)),))
            if not draft or draft["status"] != "pending":
                return self.send_json({"error": "Nháp không còn chờ duyệt."}, 404)
            if m.group(2) == "reject":
                db.execute("UPDATE ai_drafts SET status='rejected' WHERE id=?", (draft["id"],))
                return self.send_json({"ok": True})
            cust = db.query_one("SELECT * FROM customers WHERE id=?", (draft["customer_id"],))
            page = db.query_one("SELECT * FROM pages WHERE id=?", (cust["page_ref"],)) if cust else None
            content = (body.get("content") or draft["draft"]).strip()
            dry_run = db.get_setting("dry_run", "1") == "1"
            status = "dry_run" if dry_run else "success"
            try:
                if not dry_run and page and page.get("mode") == "live":
                    from app.pancake import PancakeClient
                    token = security.decrypt_secret(page["token_enc"])
                    PancakeClient(page["page_id"], token).send_inbox_message(
                        cust["conversation_id"], content)
            except Exception as e:
                return self.send_json({"error": f"Gửi thất bại: {e}"}, 502)
            db.execute("UPDATE ai_drafts SET status='approved', draft=? WHERE id=?",
                       (content, draft["id"]))
            db.execute(
                "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
                " VALUES(?,NULL,0,?,?,?,?)",
                (cust["id"], content, db.iso(db.now_utc()), status, db.iso(db.now_utc())))
            return self.send_json({"ok": True, "status": status})
        return self.send_json({"error": "Không hỗ trợ thao tác này."}, 405)

    def product_routes(self, method, path, body, user):
        now = db.iso(db.now_utc())
        m = re.match(r"^/api/products/(\d+)$", path)
        if method == "GET":
            rows = db.query(
                "SELECT p.*, b.name AS brand_name FROM products p "
                "LEFT JOIN brands b ON b.id=p.brand_id ORDER BY p.id")
            return self.send_json({"products": rows})
        if method == "POST" and not m:
            if not (body.get("name") or "").strip():
                return self.send_json({"error": "Hãy nhập tên sản phẩm."}, 400)
            rid = db.execute(
                "INSERT INTO products(brand_id,name,sku,description,usage,price_retail,"
                "price_wholesale,price_promo,active,category,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (body.get("brand_id") or None, body["name"].strip(), body.get("sku", ""),
                 body.get("description", ""), body.get("usage", ""),
                 int(body.get("price_retail") or 0), int(body.get("price_wholesale") or 0),
                 int(body.get("price_promo") or 0), 1 if body.get("active", True) else 0,
                 body.get("category", ""), now))
            return self.send_json({"ok": True, "id": rid})
        if m and method == "PUT":
            rid = int(m.group(1))
            row = db.query_one("SELECT * FROM products WHERE id=?", (rid,))
            if not row:
                return self.send_json({"error": "Không tìm thấy sản phẩm."}, 404)
            db.execute(
                "UPDATE products SET brand_id=?,name=?,sku=?,description=?,usage=?,"
                "price_retail=?,price_wholesale=?,price_promo=?,active=?,category=?,"
                "image_data=?,extra_images=? WHERE id=?",
                (body.get("brand_id", row["brand_id"]) or None,
                 body.get("name", row["name"]), body.get("sku", row["sku"]),
                 body.get("description", row["description"]), body.get("usage", row["usage"]),
                 int(body.get("price_retail", row["price_retail"]) or 0),
                 int(body.get("price_wholesale", row["price_wholesale"]) or 0),
                 int(body.get("price_promo", row["price_promo"]) or 0),
                 1 if body.get("active", row["active"]) else 0,
                 body.get("category", row.get("category", "")),
                 body.get("image_data", row.get("image_data", "")),
                 body.get("extra_images", row.get("extra_images", "[]")), rid))
            return self.send_json({"ok": True})
        if m and method == "DELETE":
            db.execute("DELETE FROM products WHERE id=?", (int(m.group(1)),))
            return self.send_json({"ok": True})
        return self.send_json({"error": "Không hỗ trợ thao tác này."}, 405)

    def brand_routes(self, method, path, body, user):
        now = db.iso(db.now_utc())
        m = re.match(r"^/api/brands/(\d+)$", path)
        if method == "GET":
            brands = db.query("SELECT * FROM brands ORDER BY id")
            for b in brands:
                b["pages"] = db.query(
                    "SELECT id,name,page_id,mode,status FROM pages WHERE brand_id=?", (b["id"],))
            unassigned = db.query(
                "SELECT id,name,page_id,mode,status FROM pages WHERE brand_id IS NULL")
            return self.send_json({"brands": brands, "unassigned_pages": unassigned})
        if method == "POST" and not m:
            name = (body.get("name") or "").strip()
            if not name:
                return self.send_json({"error": "Hãy nhập tên thương hiệu."}, 400)
            rid = db.execute(
                "INSERT INTO brands(name,knowledge,voice,created_at) VALUES(?,?,?,?)",
                (name, body.get("knowledge", ""), body.get("voice", "friendly"), now))
            return self.send_json({"ok": True, "id": rid})
        if m and method == "PUT":
            rid = int(m.group(1))
            row = db.query_one("SELECT * FROM brands WHERE id=?", (rid,))
            if not row:
                return self.send_json({"error": "Không tìm thấy thương hiệu."}, 404)
            db.execute("UPDATE brands SET name=?,knowledge=?,voice=? WHERE id=?",
                       (body.get("name", row["name"]), body.get("knowledge", row["knowledge"]),
                        body.get("voice", row["voice"]), rid))
            return self.send_json({"ok": True})
        if m and method == "DELETE":
            rid = int(m.group(1))
            db.execute("UPDATE pages SET brand_id=NULL WHERE brand_id=?", (rid,))
            db.execute("DELETE FROM brands WHERE id=?", (rid,))
            return self.send_json({"ok": True})
        return self.send_json({"error": "Không hỗ trợ thao tác này."}, 405)

    def crud_routes(self, method, kind, rid, action, body, user):
        table = {"campaigns": "campaigns", "templates": "templates", "pages": "pages"}[kind]
        if method == "GET" and not rid:
            rows = db.query(f"SELECT * FROM {table} ORDER BY id")
            if kind == "pages":
                rows = [public_page(r) for r in rows]
            if kind == "campaigns":
                all_customers = db.query("SELECT * FROM customers")
                for r in rows:
                    try:
                        page_ids = json.loads(r.get("page_ids") or "[]")
                    except ValueError:
                        page_ids = []
                    total = 0
                    for cust in all_customers:
                        if page_ids and cust.get("page_ref") not in page_ids:
                            continue
                        if not engine.campaign_matches_time(cust, r):
                            continue
                        try:
                            cust_tags = {engine._norm_tag(x) for x in json.loads(cust.get("tags") or "[]")}
                            include = {engine._norm_tag(x) for x in json.loads(r.get("include_tags") or "[]")}
                            exclude = {engine._norm_tag(x) for x in json.loads(r.get("exclude_tags") or "[]")}
                        except ValueError:
                            cust_tags, include, exclude = set(), set(), set()
                        if include and not (cust_tags & include):
                            continue
                        if exclude and (cust_tags & exclude):
                            continue
                        total += 1
                    sent_ok = db.query_one(
                        "SELECT COUNT(DISTINCT customer_id) n FROM history WHERE campaign_id=? "
                        "AND status IN ('success','dry_run')", (r["id"],))["n"]
                    failed = db.query_one(
                        "SELECT COUNT(DISTINCT customer_id) n FROM history WHERE campaign_id=? "
                        "AND status='failed'", (r["id"],))["n"]
                    pending = db.query_one(
                        "SELECT COUNT(DISTINCT customer_id) n FROM scheduled WHERE campaign_id=? "
                        "AND status='pending'", (r["id"],))["n"]
                    r["progress"] = {
                        "total": total, "sent_ok": sent_ok, "failed": failed,
                        "pending": pending,
                        "percent": round(100 * sent_ok / total, 1) if total else 0,
                    }
                    stats = db.query_one(
                        "SELECT SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) sent, "
                        "SUM(CASE WHEN status='replied' THEN 1 ELSE 0 END) replied, "
                        "SUM(CASE WHEN status='converted' THEN 1 ELSE 0 END) converted "
                        "FROM history WHERE campaign_id=?", (r["id"],))
                    r.update({k: (v or 0) for k, v in stats.items()})
            return self.send_json({kind: rows})
        # Quyền sửa đã kiểm tra ở tầng định tuyến (campaigns.manage /
        # templates.manage / pancake.manage)
        now = db.iso(db.now_utc())
        if method == "POST" and not rid:
            return self.create_row(kind, body, user, now)
        if not rid:
            return self.send_json({"error": "Thiếu mã bản ghi"}, 400)
        rid = int(rid)
        row = db.query_one(f"SELECT * FROM {table} WHERE id=?", (rid,))
        if not row:
            return self.send_json({"error": "Không tìm thấy bản ghi"}, 404)
        if method == "POST" and kind == "pages" and action in ("test", "sync"):
            return self.page_action(row, action, user)
        if method == "PUT":
            return self.update_row(kind, row, body, user, now)
        if method == "DELETE":
            if kind == "pages":
                db.execute("UPDATE customers SET page_ref=NULL WHERE page_ref=?", (rid,))
            db.execute(f"DELETE FROM {table} WHERE id=?", (rid,))
            db.audit(user["id"], f"delete_{kind}", str(rid))
            return self.send_json({"ok": True})
        return self.send_json({"error": "Không hỗ trợ"}, 405)

    def create_row(self, kind, body, user, now):
        if False and kind == "pages" and not lic.has_feature("multi_page"):  # bản test: không giới hạn Page
            live = db.query_one("SELECT COUNT(*) c FROM pages WHERE mode='live'")["c"]
            if live >= 1:
                return self.send_json({"error": "Gói Cơ bản chỉ kết nối được 1 Page. "
                                       "Hãy nâng cấp gói Nâng cao để kết nối thêm Page."}, 403)
        if kind == "campaigns" and not lic.has_feature("ai_messages"):
            if (body.get("use_ai") in (1, "1", True)) or (body.get("target_mode") or "all") != "all":
                return self.send_json({"error": "Tin nhắn AI và chiến dịch theo khoảng thời gian "
                                       "thuộc gói Nâng cao. Hãy mua gói hoặc liên hệ quản trị viên "
                                       "để được cấp mã kích hoạt."}, 403)
        if kind == "templates":
            if not body.get("name") or not body.get("body"):
                return self.send_json({"error": "Cần tên và nội dung mẫu tin"}, 400)
            rid = db.execute(
                "INSERT INTO templates(name,category,style,body,image_data,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (body["name"], body.get("category", "general"), body.get("style", "friendly"),
                 body["body"], body.get("image_data", ""), now, now))
        elif kind == "campaigns":
            if not body.get("name"):
                return self.send_json({"error": "Cần tên chiến dịch"}, 400)
            rid = db.execute(
                "INSERT INTO campaigns(name,page_ids,customer_group,steps,max_followups,send_start,"
                "send_end,work_days,ai_style,use_ai,active,created_at,target_mode,target_days_min,"
                "target_days_max,target_from,target_to,target_basis,include_tags,exclude_tags) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (body["name"], json.dumps(body.get("page_ids", [])),
                 body.get("customer_group", "all"), json.dumps(body.get("steps", [])),
                 int(body.get("max_followups", 3)), body.get("send_start", "07:00"),
                 body.get("send_end", "22:00"), json.dumps(body.get("work_days", list(range(7)))),
                 body.get("ai_style", "friendly"), 1 if body.get("use_ai") else 0,
                 1 if body.get("active", True) else 0, now,
                 body.get("target_mode", "all"), body.get("target_days_min"),
                 body.get("target_days_max"), body.get("target_from", ""),
                 body.get("target_to", ""), body.get("target_basis", "last"),
                 json.dumps(body.get("include_tags", []), ensure_ascii=False),
                 json.dumps(body.get("exclude_tags", []), ensure_ascii=False)))
        else:  # pages
            if not body.get("page_id") or not body.get("name"):
                return self.send_json({"error": "Cần Page ID và tên Page"}, 400)
            mode = body.get("mode", "live")
            token = body.get("token", "")
            if mode == "live" and not token:
                return self.send_json(
                    {"error": "Page thật cần Page Access Token (lấy trong Pancake: "
                              "chọn Page → Cài đặt → Công cụ → Pancake API)"}, 400)
            rid = db.execute(
                "INSERT INTO pages(page_id,name,token_enc,mode,status,created_at) VALUES(?,?,?,?,?,?)",
                (str(body["page_id"]), body["name"], security.encrypt_secret(token), mode,
                 "sandbox" if mode == "sandbox" else "disconnected", now))
        db.audit(user["id"], f"create_{kind}", str(rid))
        return self.send_json({"id": rid})

    def update_row(self, kind, row, body, user, now):
        rid = row["id"]
        if kind == "templates":
            db.execute("UPDATE templates SET name=?,category=?,style=?,body=?,image_data=?,updated_at=? WHERE id=?",
                       (body.get("name", row["name"]), body.get("category", row["category"]),
                        body.get("style", row["style"]), body.get("body", row["body"]),
                        body.get("image_data", row.get("image_data", "")), now, rid))
        elif kind == "campaigns":
            db.execute(
                "UPDATE campaigns SET name=?,page_ids=?,customer_group=?,steps=?,max_followups=?,"
                "send_start=?,send_end=?,work_days=?,ai_style=?,use_ai=?,active=?,target_mode=?,"
                "target_days_min=?,target_days_max=?,target_from=?,target_to=?,target_basis=?,include_tags=?,exclude_tags=? WHERE id=?",
                (body.get("name", row["name"]),
                 json.dumps(body.get("page_ids", json.loads(row["page_ids"] or "[]"))),
                 body.get("customer_group", row["customer_group"]),
                 json.dumps(body.get("steps", json.loads(row["steps"] or "[]"))),
                 int(body.get("max_followups", row["max_followups"])),
                 body.get("send_start", row["send_start"]), body.get("send_end", row["send_end"]),
                 json.dumps(body.get("work_days", json.loads(row["work_days"] or "[]"))),
                 body.get("ai_style", row["ai_style"]),
                 1 if body.get("use_ai", row["use_ai"]) else 0,
                 1 if body.get("active", row["active"]) else 0,
                 body.get("target_mode", row.get("target_mode", "all")),
                 body.get("target_days_min", row.get("target_days_min")),
                 body.get("target_days_max", row.get("target_days_max")),
                 body.get("target_from", row.get("target_from", "")),
                 body.get("target_to", row.get("target_to", "")),
                 body.get("target_basis", row.get("target_basis", "last")),
                 json.dumps(body.get("include_tags", json.loads(row.get("include_tags") or "[]")), ensure_ascii=False),
                 json.dumps(body.get("exclude_tags", json.loads(row.get("exclude_tags") or "[]")), ensure_ascii=False), rid))
        else:
            token_enc = row["token_enc"]
            if body.get("token"):
                token_enc = security.encrypt_secret(body["token"])
            db.execute("UPDATE pages SET page_id=?,name=?,token_enc=?,mode=?,brand_id=? WHERE id=?",
                       (str(body.get("page_id", row["page_id"])), body.get("name", row["name"]),
                        token_enc, body.get("mode", row["mode"]),
                        body.get("brand_id", row.get("brand_id")) or None, rid))
        db.audit(user["id"], f"update_{kind}", str(rid))
        return self.send_json({"ok": True})

    def page_action(self, page, action, user):
        if page["mode"] != "live":
            return self.send_json(
                {"error": "Đây là Page sandbox (dữ liệu mô phỏng). Hãy thêm Page thật "
                          "kèm Page Access Token để kết nối Pancake."}, 400)
        token = security.decrypt_secret(page["token_enc"])
        client = PancakeClient(page["page_id"], token)
        try:
            if action == "test":
                result = client.test_connection()
                db.execute("UPDATE pages SET status='connected', last_error='' WHERE id=?",
                           (page["id"],))
                db.audit(user["id"], "page_test_ok", page["name"])
                return self.send_json({"ok": True, **result})
            result = engine.sync_page(page)
            db.audit(user["id"], "page_sync", page["name"])
            return self.send_json({"ok": True, **result})
        except PancakeError as e:
            db.execute("UPDATE pages SET status='error', last_error=? WHERE id=?",
                       (str(e)[:400], page["id"]))
            return self.send_json({"error": f"Kết nối Pancake thất bại: {e}"}, 502)

    # ---- lịch sử / cài đặt
    def history(self, qs):
        sql = ("SELECT h.*, c.name customer_name, cp.name campaign_name FROM history h "
               "LEFT JOIN customers c ON c.id=h.customer_id "
               "LEFT JOIN campaigns cp ON cp.id=h.campaign_id WHERE 1=1")
        params = []
        if qs.get("status"):
            sql += " AND h.status=?"
            params.append(qs["status"])
        if qs.get("search"):
            sql += " AND (c.name LIKE ? OR h.content LIKE ?)"
            params += [f"%{qs['search']}%"] * 2
        sql += " ORDER BY h.id DESC LIMIT 500"
        return self.send_json({"history": db.query(sql, params)})

    def history_csv(self, qs):
        rows = db.query(
            "SELECT h.id, c.name customer_name, c.conversation_id, cp.name campaign_name, h.step, "
            "h.content, h.scheduled_at, h.sent_at, h.status, h.fail_reason, h.stop_reason, h.retry_count "
            "FROM history h LEFT JOIN customers c ON c.id=h.customer_id "
            "LEFT JOIN campaigns cp ON cp.id=h.campaign_id ORDER BY h.id DESC LIMIT 5000")
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["ID", "Khách hàng", "Mã hội thoại", "Chiến dịch", "Bước", "Nội dung",
                         "Giờ lên lịch", "Giờ gửi", "Trạng thái", "Lý do lỗi", "Lý do dừng", "Số lần thử lại"])
        for r in rows:
            writer.writerow([r[k] for k in ("id", "customer_name", "conversation_id", "campaign_name",
                                            "step", "content", "scheduled_at", "sent_at", "status",
                                            "fail_reason", "stop_reason", "retry_count")])
        data = ("﻿" + buf.getvalue()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", "attachment; filename=lich-su-cham-soc.csv")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def get_settings(self):
        keys = ["language", "dry_run", "update_url", "timezone_offset_hours", "messaging_window_hours",
                "poll_interval_seconds", "max_sends_per_tick", "send_gap_seconds", "vary_icons", "care_all_customers", "ai_provider", "ai_base_url", "ai_model",
                "data_retention_days", "optout_keywords", "order_keywords", "auto_reply_enabled", "auto_reply_knowledge", "auto_reply_mode", "quiet_start", "quiet_end", "daily_limit_per_page", "silence_care_enabled", "silence_care_days"]
        out = {k: db.get_setting(k) for k in keys}
        out["ai_api_key_set"] = bool(security.decrypt_secret(db.get_setting("ai_api_key_enc")))
        out["webhook_secret_set"] = bool(security.decrypt_secret(db.get_setting("webhook_secret_enc")))
        out["is_owner"] = lic.is_owner()
        if not out["is_owner"]:
            out["update_url"] = ""  # địa chỉ cập nhật chỉ chủ sản phẩm được thấy
        return self.send_json({"settings": out})

    def put_settings(self, body, user):
        allowed = ["language", "dry_run", "update_url", "timezone_offset_hours", "messaging_window_hours",
                   "poll_interval_seconds", "max_sends_per_tick", "send_gap_seconds", "vary_icons", "care_all_customers", "ai_provider", "ai_base_url", "ai_model",
                   "data_retention_days", "optout_keywords", "order_keywords", "auto_reply_enabled", "auto_reply_knowledge", "auto_reply_mode", "quiet_start", "quiet_end", "daily_limit_per_page", "silence_care_enabled", "silence_care_days"]
        for k in allowed:
            if k in body:
                if k == "update_url" and not lic.is_owner():
                    continue  # người dùng thường không sửa được địa chỉ cập nhật
                db.set_setting(k, body[k])
        if body.get("ai_api_key"):
            db.set_setting("ai_api_key_enc", security.encrypt_secret(body["ai_api_key"]))
        if body.get("webhook_secret"):
            db.set_setting("webhook_secret_enc", security.encrypt_secret(body["webhook_secret"]))
        db.audit(user["id"], "update_settings")
        return self.get_settings()


def scheduler_loop():
    while True:
        try:
            engine.run_tick()  # đồng bộ ngay khi mở app, rồi lặp theo chu kỳ
        except Exception:
            pass  # lỗi một vòng không được làm chết bộ lập lịch
        try:
            interval = max(15, int(db.get_setting("poll_interval_seconds", "30")))
        except ValueError:
            interval = 30
        time.sleep(interval)


_tunnel_proc = None

# Địa chỉ đường hầm hỗ trợ từ xa do hai nhà cung cấp cấp phát:
# - localhost.run: https://<mã>.lhr.life (đường chính, dùng ssh có sẵn trên
#   Windows 10/11 nên khách không phải tải thêm gì)
# - Cloudflare quick tunnel: https://<mã>.trycloudflare.com (đường dự phòng;
#   ngày 25/12/2026 phía người hỗ trợ bị Cloudflare chặn "request was blocked"
#   nên không còn dùng làm đường chính)
_TUNNEL_URL_RE = re.compile(
    r"https://[a-z0-9-]+\.(?:lhr\.life|localhost\.run|trycloudflare\.com)")


def _parse_tunnel_address(line):
    m = _TUNNEL_URL_RE.search(line or "")
    return m.group(0) if m else ""


def _ssh_tunnel_command(port, ssh_exe="ssh"):
    """Lệnh mở đường hầm một chạm: khách chỉ bấm Cho phép, không gõ lệnh nào."""
    null_file = "NUL" if os.name == "nt" else "/dev/null"
    return [ssh_exe,
            "-o", "StrictHostKeyChecking=no",
            "-o", f"UserKnownHostsFile={null_file}",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=30",
            "-o", "ConnectTimeout=10",
            "-R", f"80:127.0.0.1:{port}",
            "nokey@localhost.run"]


def _find_ssh():
    import shutil
    exe = shutil.which("ssh")
    if exe:
        return exe
    if os.name == "nt":
        candidate = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                 "System32", "OpenSSH", "ssh.exe")
        if os.path.exists(candidate):
            return candidate
    return ""


def _spawn_tunnel(cmd):
    """Chạy lệnh đường hầm, chờ địa chỉ công khai hiện ra (tối đa ~25 giây)."""
    import subprocess
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, **kwargs)
    address = ""
    deadline = time.time() + 25
    # Đọc theo luồng riêng để không kẹt khi tiến trình không in gì
    lines = []
    def _reader():
        try:
            for line in proc.stdout:
                lines.append(line)
        except Exception:
            pass
    threading.Thread(target=_reader, daemon=True).start()
    while time.time() < deadline:
        for line in list(lines):
            address = _parse_tunnel_address(line)
            if address:
                return proc, address
        if proc.poll() is not None:
            break
        time.sleep(0.3)
    try:
        proc.terminate()
    except Exception:
        pass
    return None, ""


def _start_remote_tunnel():
    """Tự mở đường hầm bảo mật, khách chỉ cần bấm Cho phép kết nối.

    Đường chính dùng ssh có sẵn trên máy (không tải file lạ, không bị
    Cloudflare chặn phía người hỗ trợ); nếu máy không có ssh hoặc đường
    chính lỗi thì tự chuyển sang Cloudflare như bản cũ.
    """
    global _tunnel_proc
    import urllib.request
    if _tunnel_proc and _tunnel_proc.poll() is None:
        return db.get_setting("remote_support_address", "")
    address = ""
    ssh_exe = _find_ssh()
    if ssh_exe:
        _tunnel_proc, address = _spawn_tunnel(_ssh_tunnel_command(PORT, ssh_exe))
    if not address:
        folder = os.path.join(os.path.dirname(db.DB_PATH), "ho-tro-tu-xa")
        os.makedirs(folder, exist_ok=True)
        exe = os.path.join(folder, "cloudflared.exe" if os.name == "nt" else "cloudflared")
        if not os.path.exists(exe):
            url = ("https://github.com/cloudflare/cloudflared/releases/latest/download/"
                   + ("cloudflared-windows-amd64.exe" if os.name == "nt" else "cloudflared-linux-amd64"))
            urllib.request.urlretrieve(url, exe)
            if os.name != "nt":
                os.chmod(exe, 0o755)
        _tunnel_proc, address = _spawn_tunnel(
            [exe, "tunnel", "--url", f"http://127.0.0.1:{PORT}"])
    db.set_setting("remote_support_address", address)
    return address


def _stop_remote_tunnel():
    global _tunnel_proc
    if _tunnel_proc and _tunnel_proc.poll() is None:
        _tunnel_proc.terminate()
    _tunnel_proc = None
    db.set_setting("remote_support_address", "")

def main():
    db.init_db()
    threading.Thread(target=scheduler_loop, daemon=True).start()
    host = "127.0.0.1" if os.environ.get("PAC_DESKTOP") == "1" else HOST
    server = ThreadingHTTPServer((host, PORT), Handler)
    print(f"P-Care Auto đang chạy tại http://localhost:{PORT}")
    print("Đăng nhập lần đầu: admin / admin123 (hệ thống sẽ yêu cầu đổi mật khẩu)")
    if os.environ.get("PAC_DESKTOP") == "1" and os.environ.get("PAC_NO_BROWSER") != "1":
        def _open_browser():
            time.sleep(1.0)
            try:
                import webbrowser
                webbrowser.open(f"http://localhost:{PORT}")
            except Exception:
                pass
        threading.Thread(target=_open_browser, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
