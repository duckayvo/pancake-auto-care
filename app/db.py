"""Cơ sở dữ liệu SQLite (mặc định, chạy ngay không cần cài đặt).
Khi triển khai quy mô lớn có thể chuyển sang PostgreSQL — schema giữ nguyên
tên bảng/cột, xem DEPLOY.md. Mọi thời gian lưu dạng ISO-8601 UTC."""
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("PANCAKE_AUTO_CARE_DB", os.path.join(BASE_DIR, "data.db"))

_lock = threading.RLock()
_conn = None


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        try:
            return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except ValueError:
            return None


def conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA synchronous=NORMAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _conn.execute("PRAGMA busy_timeout=5000")
        _conn.execute("PRAGMA cache_size=-20000")  # ~20MB cache trang
    return _conn


def query(sql, params=()):
    with _lock:
        return [dict(r) for r in conn().execute(sql, params).fetchall()]


def query_one(sql, params=()):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=()):
    with _lock:
        cur = conn().execute(sql, params)
        conn().commit()
        return cur.lastrowid


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  display_name TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'staff',          -- admin | staff
  permissions TEXT NOT NULL DEFAULT '[]',      -- JSON danh sách quyền (admin = toàn quyền)
  active INTEGER NOT NULL DEFAULT 1,           -- 0 = chờ duyệt / đã khoá
  must_change_password INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  page_id TEXT NOT NULL,                        -- Facebook Page ID trên Pancake
  name TEXT NOT NULL,
  token_enc TEXT NOT NULL DEFAULT '',           -- Page Access Token (đã mã hoá)
  mode TEXT NOT NULL DEFAULT 'sandbox',         -- sandbox | live
  status TEXT NOT NULL DEFAULT 'sandbox',       -- sandbox | connected | error | disconnected
  last_error TEXT NOT NULL DEFAULT '',
  last_sync_at TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brands(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  knowledge TEXT NOT NULL DEFAULT '',
  voice TEXT NOT NULL DEFAULT 'friendly',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand_id INTEGER,
  name TEXT NOT NULL,
  sku TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  usage TEXT NOT NULL DEFAULT '',
  price_retail INTEGER NOT NULL DEFAULT 0,
  price_wholesale INTEGER NOT NULL DEFAULT 0,
  price_promo INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_drafts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL,
  question TEXT NOT NULL DEFAULT '',
  intent TEXT NOT NULL DEFAULT '',
  draft TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_drafts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL,
  product_name TEXT NOT NULL DEFAULT '',
  quantity INTEGER NOT NULL DEFAULT 1,
  unit_price INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0,
  phone TEXT NOT NULL DEFAULT '',
  address TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS promotions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brand_id INTEGER,
  name TEXT NOT NULL,
  content TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaigns(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  page_ids TEXT NOT NULL DEFAULT '[]',          -- JSON: danh sách pages.id áp dụng (rỗng = tất cả)
  customer_group TEXT NOT NULL DEFAULT 'all',   -- all | price | product | hesitation
  steps TEXT NOT NULL DEFAULT '[]',             -- JSON: [{delay_hours, template_id}]
  max_followups INTEGER NOT NULL DEFAULT 3,
  send_start TEXT NOT NULL DEFAULT '07:00',
  send_end TEXT NOT NULL DEFAULT '22:00',
  work_days TEXT NOT NULL DEFAULT '[0,1,2,3,4,5,6]',  -- 0=Thứ 2 ... 6=Chủ nhật
  target_mode TEXT NOT NULL DEFAULT 'all',      -- all | relative | custom (khoảng thời gian khách nhắn)
  target_days_min INTEGER,                      -- relative: khách nhắn cách đây từ X ngày
  target_days_max INTEGER,                      -- relative: đến Y ngày (NULL = không giới hạn)
  target_from TEXT NOT NULL DEFAULT '',         -- custom: từ ngày YYYY-MM-DD
  target_to TEXT NOT NULL DEFAULT '',           -- custom: đến ngày YYYY-MM-DD
  target_basis TEXT NOT NULL DEFAULT 'last',    -- last = lần nhắn gần nhất | first = lần nhắn đầu tiên
  ai_style TEXT NOT NULL DEFAULT 'friendly',    -- friendly | professional | sales
  use_ai INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS templates(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'general',
  style TEXT NOT NULL DEFAULT 'friendly',
  body TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS customers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  page_ref INTEGER REFERENCES pages(id),
  conversation_id TEXT NOT NULL DEFAULT '',
  psid TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  product TEXT NOT NULL DEFAULT '',
  salesperson TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'new_consulted',
  -- new_consulted|waiting|due|sent1|sent2|sent3|replied|purchased|stopped|ineligible
  last_customer_at TEXT,
  first_customer_at TEXT,
  last_staff_at TEXT,
  last_sender TEXT NOT NULL DEFAULT '',         -- customer | staff | system
  anchor_at TEXT,                               -- mốc tin tư vấn gốc để tính lịch chăm sóc
  followups_sent INTEGER NOT NULL DEFAULT 0,
  next_followup_at TEXT,
  order_status TEXT NOT NULL DEFAULT 'none',    -- none | ordered
  opted_out INTEGER NOT NULL DEFAULT 0,
  blocked INTEGER NOT NULL DEFAULT 0,          -- khách đã chặn Page
  gender TEXT NOT NULL DEFAULT '',             -- male | female | '' (chưa rõ)
  conv_hash TEXT NOT NULL DEFAULT '',          -- vân tay hội thoại để đồng bộ tăng dần
  paused INTEGER NOT NULL DEFAULT 0,
  excluded INTEGER NOT NULL DEFAULT 0,
  resolved INTEGER NOT NULL DEFAULT 0,
  campaign_id INTEGER REFERENCES campaigns(id),
  stop_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(page_ref, conversation_id)
);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  sender TEXT NOT NULL,                         -- customer | staff | system
  body TEXT NOT NULL,
  external_id TEXT UNIQUE,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scheduled(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  campaign_id INTEGER REFERENCES campaigns(id),
  step INTEGER NOT NULL,
  scheduled_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',       -- pending|sending|sent|cancelled|failed|skipped
  idempotency_key TEXT UNIQUE NOT NULL,
  cancel_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER REFERENCES customers(id),
  campaign_id INTEGER REFERENCES campaigns(id),
  step INTEGER NOT NULL DEFAULT 0,
  content TEXT NOT NULL DEFAULT '',
  scheduled_at TEXT,
  sent_at TEXT,
  status TEXT NOT NULL,                         -- success|failed|pending|cancelled|stopped|replied|converted
  api_response TEXT NOT NULL DEFAULT '',
  fail_reason TEXT NOT NULL DEFAULT '',
  stop_reason TEXT NOT NULL DEFAULT '',
  retry_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS webhook_events(
  event_id TEXT PRIMARY KEY,
  received_at TEXT NOT NULL,
  payload TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS settings(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "language": "vi",
    "dry_run": "1",
    "update_url": "https://raw.githubusercontent.com/duckayvo/pancake-auto-care/main/update.json",
    "timezone_offset_hours": "7",          # Asia/Ho_Chi_Minh
    "messaging_window_hours": "0",         # 0 = không giới hạn (chủ Page yêu cầu nhắn cả khách cũ); 24 = cửa sổ tiêu chuẩn Meta
    "poll_interval_seconds": "30",
    "max_sends_per_tick": "5",              # tối đa tin gửi mỗi vòng kiểm tra (giãn nhịp, tránh gửi dồn khách cũ)
    "care_all_customers": "1",
    "send_gap_seconds": "7",                # khoảng cách gửi giữa 2 khách (giây)
    "vary_icons": "1",                      # mỗi tin một icon khác nhau tránh trùng nội dung              # chăm sóc mọi khách trừ khách đã chặn Page/từ chối nhận tin
    "ai_provider": "builtin",              # builtin | openai_compatible
    "ai_base_url": "https://api.openai.com/v1",
    "ai_model": "gpt-4o-mini",
    "ai_api_key_enc": "",
    "webhook_secret_enc": "",
    "data_retention_days": "365",
    "optout_keywords": "dừng nhắn,không nhắn nữa,đừng nhắn,stop,unsubscribe,hủy đăng ký",
    "auto_reply_enabled": "0",
    "auto_reply_mode": "auto",
    "quiet_start": "22:00",
    "quiet_end": "07:00",
    "daily_limit_per_page": "0",
    "silence_care_enabled": "1",
    "silence_care_days": "7",
    "auto_reply_knowledge": "",
    "order_keywords": "đặt hàng,chốt đơn,mình lấy,lấy 1,lấy một,order,cho mình đặt",
}


def get_setting(key, default=""):
    row = query_one("SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else default


def set_setting(key, value):
    execute(
        "INSERT INTO settings(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )


def audit(user_id, action, detail=""):
    execute(
        "INSERT INTO audit_log(user_id,action,detail,created_at) VALUES(?,?,?,?)",
        (user_id, action, detail[:500], iso(now_utc())),
    )


def init_db(seed=True):
    with _lock:
        conn().executescript(SCHEMA)
        # Chủ sở hữu: tài khoản quản trị viên đầu tiên thành owner, cao hơn admin
        if not conn().execute("SELECT 1 FROM users WHERE role='owner'").fetchone():
            first = conn().execute(
                "SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
            if first:
                conn().execute("UPDATE users SET role='owner' WHERE id=?", (first[0],))
        # Nâng cấp DB cũ: thêm cột phân quyền/kích hoạt nếu chưa có
        cols = [r[1] for r in conn().execute("PRAGMA table_info(users)").fetchall()]
        if "permissions" not in cols:
            conn().execute("ALTER TABLE users ADD COLUMN permissions TEXT NOT NULL DEFAULT '[]'")
        if "active" not in cols:
            conn().execute("ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
        ccols = [r[1] for r in conn().execute("PRAGMA table_info(customers)").fetchall()]
        if "blocked" not in ccols:
            conn().execute("ALTER TABLE customers ADD COLUMN blocked INTEGER NOT NULL DEFAULT 0")
        if "conv_hash" not in ccols:
            conn().execute("ALTER TABLE customers ADD COLUMN conv_hash TEXT NOT NULL DEFAULT ''")
        kcols = [r[1] for r in conn().execute("PRAGMA table_info(campaigns)").fetchall()]
        for col, ddl in [
            ("target_mode", "ALTER TABLE campaigns ADD COLUMN target_mode TEXT NOT NULL DEFAULT 'all'"),
            ("target_days_min", "ALTER TABLE campaigns ADD COLUMN target_days_min INTEGER"),
            ("target_days_max", "ALTER TABLE campaigns ADD COLUMN target_days_max INTEGER"),
            ("target_from", "ALTER TABLE campaigns ADD COLUMN target_from TEXT NOT NULL DEFAULT ''"),
            ("target_to", "ALTER TABLE campaigns ADD COLUMN target_to TEXT NOT NULL DEFAULT ''"),
            ("target_basis", "ALTER TABLE campaigns ADD COLUMN target_basis TEXT NOT NULL DEFAULT 'last'"),
        ]:
            if col not in kcols:
                conn().execute(ddl)
        if "gender" not in ccols:
            conn().execute("ALTER TABLE customers ADD COLUMN gender TEXT NOT NULL DEFAULT ''")
        pcols = [r[1] for r in conn().execute("PRAGMA table_info(pages)").fetchall()]
        if "brand_id" not in pcols:
            conn().execute("ALTER TABLE pages ADD COLUMN brand_id INTEGER")
        if "capabilities" not in pcols:
            conn().execute("ALTER TABLE pages ADD COLUMN capabilities TEXT NOT NULL DEFAULT '{}'")
        mcols = [r[1] for r in conn().execute("PRAGMA table_info(messages)").fetchall()]
        if "image_url" not in mcols:
            conn().execute("ALTER TABLE messages ADD COLUMN image_url TEXT NOT NULL DEFAULT ''")
        prcols = [r[1] for r in conn().execute("PRAGMA table_info(products)").fetchall()]
        if prcols and "image_data" not in prcols:
            conn().execute("ALTER TABLE products ADD COLUMN image_data TEXT NOT NULL DEFAULT ''")
        tcols = [r[1] for r in conn().execute("PRAGMA table_info(templates)")]
        if tcols and "page_ref" not in tcols:
            conn().execute("ALTER TABLE templates ADD COLUMN page_ref INTEGER")
        if prcols and "extra_images" not in prcols:
            conn().execute("ALTER TABLE products ADD COLUMN extra_images TEXT NOT NULL DEFAULT '[]'")
        if prcols and "category" not in prcols:
            conn().execute("ALTER TABLE products ADD COLUMN category TEXT NOT NULL DEFAULT ''")
        tcols = [r[1] for r in conn().execute("PRAGMA table_info(templates)").fetchall()]
        if "image_data" not in tcols:
            conn().execute("ALTER TABLE templates ADD COLUMN image_data TEXT NOT NULL DEFAULT ''")
        for col in ["phone", "assignee", "notes", "birthday", "address", "orders", "ai_mode"]:
            if col not in ccols:
                conn().execute(f"ALTER TABLE customers ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
        if "tags" not in ccols:
            conn().execute("ALTER TABLE customers ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'")
        for col, ddl in [
            ("include_tags", "ALTER TABLE campaigns ADD COLUMN include_tags TEXT NOT NULL DEFAULT '[]'"),
            ("exclude_tags", "ALTER TABLE campaigns ADD COLUMN exclude_tags TEXT NOT NULL DEFAULT '[]'"),
        ]:
            if col not in kcols:
                conn().execute(ddl)
        if "first_customer_at" not in ccols:
            conn().execute("ALTER TABLE customers ADD COLUMN first_customer_at TEXT")
            conn().execute("UPDATE customers SET first_customer_at=last_customer_at WHERE first_customer_at IS NULL")
        for idx in [
            "CREATE INDEX IF NOT EXISTS idx_customers_status ON customers(status)",
            "CREATE INDEX IF NOT EXISTS idx_customers_updated ON customers(updated_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_messages_customer ON messages(customer_id, created_at)",
            "CREATE INDEX IF NOT EXISTS idx_scheduled_due ON scheduled(status, scheduled_at)",
            "CREATE INDEX IF NOT EXISTS idx_history_created ON history(created_at DESC)",
        ]:
            conn().execute(idx)
        conn().commit()
    # Nâng cấp: chu kỳ đồng bộ mặc định cũ 60s -> 30s để khách mới hiện nhanh hơn
    execute("UPDATE settings SET value='30' WHERE key='poll_interval_seconds' AND value='60'")
    # Máy chủ dự phòng jsDelivr giữ bản cũ trong bộ nhớ đệm rất lâu, từng khiến
    # app báo "đang ở bản mới nhất" dù đã có bản mới (25/12/2026): máy nào còn
    # giữ địa chỉ mặc định cũ thì tự chuyển về máy chủ gốc, không đụng địa chỉ
    # do quản trị viên tự cấu hình khác.
    execute("UPDATE settings SET value=? WHERE key='update_url' AND value=?",
            ("https://raw.githubusercontent.com/duckayvo/pancake-auto-care/main/update.json",
             "https://cdn.jsdelivr.net/gh/duckayvo/pancake-auto-care@main/update.json"))
    # Chủ Page yêu cầu nhắn cả khách cũ nhiều tháng: bỏ giới hạn cửa sổ 24h mặc định cũ
    if query_one("SELECT key FROM settings WHERE key='window_unlimited_migrated'") is None:
        execute("UPDATE settings SET value='0' WHERE key='messaging_window_hours' AND value='24'")
        set_setting("window_unlimited_migrated", "1")
    # Nạp catalog kem Hoa Anh (giá bán lẻ) một lần từ bảng giá anh cung cấp
    if query_one("SELECT key FROM settings WHERE key='kem_catalog_imported'") is None:
        try:
            import json as _json, os as _os
            path = _os.path.join(_os.path.dirname(__file__), "kem_catalog.json")
            if _os.path.exists(path):
                for item in _json.load(open(path, encoding="utf-8")):
                    exists = query_one(
                        "SELECT id FROM products WHERE sku=? AND name=?",
                        (item["sku"], item["name"]))
                    if not exists:
                        execute(
                            "INSERT INTO products(brand_id,name,sku,description,usage,"
                            "price_retail,price_wholesale,price_promo,active,image_data,created_at)"
                            " VALUES(NULL,?,?,?,'',?,0,0,1,?,?)",
                            (item["name"], item["sku"], item["description"],
                             item["price_retail"], item["image_data"], iso(now_utc())))
                set_setting("kem_catalog_imported", "1")
            execute("UPDATE products SET category='Kem nhập khẩu' WHERE category='' AND name LIKE 'Kem %'")
        except Exception:
            pass
    if query_one("SELECT key FROM settings WHERE key='tet_catalog_imported'") is None:
        try:
                import json as _json, os as _os
                path = _os.path.join(_os.path.dirname(__file__), "tet_catalog.json")
                if _os.path.exists(path):
                    for item in _json.load(open(path, encoding="utf-8")):
                        exists = query_one("SELECT id FROM products WHERE sku=?", (item["sku"],))
                        if not exists:
                            execute(
                                "INSERT INTO products(brand_id,name,sku,description,usage,category,"
                                "price_retail,price_wholesale,price_promo,active,image_data,created_at)"
                                " VALUES(NULL,?,?,?,'',?,?,0,0,1,?,?)",
                                (item["name"], item["sku"], item["description"], item["category"],
                                 item["price_retail"], item["image_data"], iso(now_utc())))
                    set_setting("tet_catalog_imported", "1")
        except Exception:
            pass
    if query_one("SELECT key FROM settings WHERE key='gm_catalog_imported'") is None:
        try:
            import json as _json, os as _os
            path = _os.path.join(_os.path.dirname(__file__), "gm_catalog.json")
            if _os.path.exists(path):
                for item in _json.load(open(path, encoding="utf-8")):
                    if not query_one("SELECT id FROM products WHERE sku=?", (item["sku"],)):
                        execute(
                            "INSERT INTO products(brand_id,name,sku,description,usage,category,"
                            "price_retail,price_wholesale,price_promo,active,image_data,created_at)"
                            " VALUES(NULL,?,?,?,'',?,?,0,0,1,?,?)",
                            (item["name"], item["sku"], item["description"], item["category"],
                             item["price_retail"], item["image_data"], iso(now_utc())))
                set_setting("gm_catalog_imported", "1")
        except Exception:
            pass
    # Bổ sung mô tả/cách dùng cho sản phẩm đã nạp từ các catalog
    try:
        import json as _json, os as _os
        for _f in ("kem_catalog.json", "tet_catalog.json", "gm_catalog.json"):
            _p = _os.path.join(_os.path.dirname(__file__), _f)
            if _os.path.exists(_p):
                for _item in _json.load(open(_p, encoding="utf-8")):
                    execute("UPDATE products SET usage=? WHERE sku=? AND (usage='' OR usage IS NULL)",
                            (_item.get("usage", ""), _item["sku"]))
                    if _f == "gm_catalog.json":
                        execute("UPDATE products SET description=? WHERE sku=? AND length(description)<120",
                                (_item.get("description", ""), _item["sku"]))
                        if _item.get("extra_images"):
                            import json as _json
                            execute("UPDATE products SET extra_images=? WHERE sku=? AND (extra_images='[]' OR extra_images='')",
                                    (_json.dumps(_item["extra_images"]), _item["sku"]))
    except Exception:
        pass
    if query_one("SELECT key FROM settings WHERE key='ai_scripts_seeded'") is None:
        scripts = [
            ("GM Cosmetics VIỆT NAM", "Chào khách mới G&M",
             "Dạ em chào anh/chị ạ. G&M Cosmetics là thương hiệu mỹ phẩm từ Úc, chiết xuất thiên nhiên an toàn lành tính. Anh/chị đang quan tâm chăm sóc da mặt, da tay hay son dưỡng môi để em tư vấn đúng dòng ạ?"),
            ("GM Cosmetics VIỆT NAM", "Tư vấn da khô G&M",
             "Dạ da khô thì mình ưu tiên dòng dưỡng ẩm sâu của G&M như Lanolin Oil Vitamin E ạ. Anh/chị dùng cho mặt hay toàn thân để em chọn dung tích phù hợp nhé."),
            ("GM Cosmetics VIỆT NAM", "Hỏi giá G&M",
             "Dạ em báo giá bán lẻ chính hãng từng sản phẩm ạ. Anh/chị cho em biết sản phẩm anh/chị quan tâm, em báo giá và cách dùng chi tiết luôn nhé."),
            ("Kem Much Moore và Bulla", "Chào khách mới Page kem",
             "Dạ em chào anh/chị ạ. Bên em có kem Much Moore New Zealand và kem Bulla Úc nhập khẩu chính ngạch, hộp 1 lít và 2 lít nhiều vị. Anh/chị thích vị trái cây, socola hay vani để em gợi ý ạ?"),
            ("Kem Much Moore và Bulla", "Tư vấn chọn vị kem",
             "Dạ nếu nhà mình có trẻ nhỏ, vị vani và dâu dễ ăn ạ. Anh/chị mua ăn gia đình hay đãi khách để em chọn hộp 1 lít hay 2 lít cho tiết kiệm nhé."),
            ("Kem Much Moore và Bulla", "Giao hàng kem",
             "Dạ kem bên em giao giữ lạnh để đảm bảo chất lượng ạ. Anh/chị ở khu vực nào để em báo thời gian giao và phí ship chính xác nhé."),
            ("Hoa Anh Xuất Nhập Khẩu", "Chào khách mới Hoa Anh",
             "Dạ em chào anh/chị ạ. Hoa Anh nhập khẩu chính ngạch các sản phẩm từ Úc gồm mỹ phẩm G&M, kem Much Moore Bulla và set quà Tết. Anh/chị đang cần tư vấn nhóm sản phẩm nào ạ?"),
            ("Hoa Anh Xuất Nhập Khẩu", "Tư vấn set quà Tết",
             "Dạ set quà Tết Hoa Anh có nhiều mức giá từ 1 triệu đến gần 3 triệu, đóng hộp sang trọng phù hợp biếu gia đình và đối tác. Anh/chị tặng cho ai và ngân sách khoảng bao nhiêu để em gợi ý set phù hợp ạ?"),
            ("Hoa Anh Xuất Nhập Khẩu", "Khách doanh nghiệp",
             "Dạ với đơn doanh nghiệp số lượng lớn, em chuyển anh/chị sang nhân viên phụ trách để báo giá và chính sách riêng ạ. Anh/chị cho em xin số lượng dự kiến và thời gian cần hàng nhé."),
        ]
        for page_name, name, body in scripts:
            if not query_one("SELECT id FROM templates WHERE name=?", (name,)):
                execute("INSERT INTO templates(name,category,style,body,created_at,updated_at) VALUES(?,?,'friendly',?,?,?)",
                        (name, "Mẫu AI - " + page_name, body, iso(now_utc()), iso(now_utc())))
        set_setting("ai_scripts_seeded", "1")
    if query_one("SELECT key FROM settings WHERE key='product_scripts_seeded'") is None:
        pscripts = [
            ("Kịch bản sản phẩm - GM Cosmetics", "Khách hỏi kem Lanolin",
             "Dạ kem Lanolin G&M là dòng dưỡng ẩm sâu từ Úc, hợp da khô bong tróc ạ. Anh/chị dùng cho mặt hay toàn thân, em tư vấn dung tích 100g hay 250g cho tiết kiệm nhé. Giá bán lẻ em báo đúng theo catalog ạ."),
            ("Kịch bản sản phẩm - GM Cosmetics", "Khách hỏi son dưỡng Papaya",
             "Dạ son dưỡng P'URE Papaya Calendula dưỡng ẩm sâu cho môi khô nứt nẻ, thành phần tự nhiên từ đu đủ Úc ạ. Môi anh/chị khô nhiều hay chỉ cần dưỡng hằng ngày để em tư vấn cách dùng nhé."),
            ("Kịch bản sản phẩm - GM Cosmetics", "Khách hỏi sữa rửa mặt nam",
             "Dạ bên em có hai dòng cho nam: Tea Tree cho da dầu mụn và Rau Má Lemon Myrtle kiểm soát dầu phục hồi da ạ. Da anh thuộc loại nào để em chọn đúng dòng nhé."),
            ("Kịch bản sản phẩm - Kem Much Moore Bulla", "Khách hỏi kem hộp lớn",
             "Dạ kem hộp 2 lít hợp gia đình đông người hoặc đãi khách, hộp 1 lít gọn cho gia đình nhỏ ạ. Anh/chị thích vị nào, em báo giá và kiểm tra giao giữ lạnh khu vực của anh/chị nhé."),
            ("Kịch bản sản phẩm - Hoa Anh", "Khách hỏi set quà Tết doanh nghiệp",
             "Dạ set quà Tết Hoa Anh có nhiều mức giá, đóng hộp sang trọng, nhận đơn doanh nghiệp số lượng lớn ạ. Anh/chị dự kiến bao nhiêu set và ngân sách mỗi set để em gợi ý và chuyển nhân viên báo giá riêng nhé."),
        ]
        for cat, name, body in pscripts:
            if not query_one("SELECT id FROM templates WHERE name=?", (name,)):
                execute("INSERT INTO templates(name,category,style,body,created_at,updated_at) VALUES(?,?,'friendly',?,?,?)",
                        (name, cat, body, iso(now_utc()), iso(now_utc())))
        set_setting("product_scripts_seeded", "1")
    for k, v in DEFAULT_SETTINGS.items():
        if query_one("SELECT key FROM settings WHERE key=?", (k,)) is None:
            set_setting(k, v)
    if seed and query_one("SELECT id FROM pages LIMIT 1") is None:
        _seed()
        with _lock:
            conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _seed():
    """Dữ liệu SANDBOX mô phỏng để chạy thử toàn bộ luồng. Ghi rõ là mô phỏng
    trong giao diện; khi kết nối Pancake thật, dữ liệu live tách theo Page."""
    from . import security

    now = now_utc()
    h = timedelta(hours=1)
    m = timedelta(minutes=1)

    page_id = execute(
        "INSERT INTO pages(page_id,name,token_enc,mode,status,created_at) VALUES(?,?,?,?,?,?)",
        ("sandbox-gm", "G&M Cosmetics (Sandbox)", "", "sandbox", "sandbox", iso(now)),
    )
    page2_id = execute(
        "INSERT INTO pages(page_id,name,token_enc,mode,status,created_at) VALUES(?,?,?,?,?,?)",
        ("sandbox-hoa-anh", "Hoa Anh (Sandbox)", "", "sandbox", "sandbox", iso(now)),
    )

    templates = [
        ("Chăm sóc lần đầu", "initial", "friendly",
         "Dạ em chào {{customer_name}}, em là {{salesperson_name}} bên {{page_name}} ạ. "
         "Lúc nãy mình đang xem {{product_name}}, không biết mình còn thắc mắc gì để em hỗ trợ thêm không ạ?"),
        ("Hỏi giá chưa chốt", "price", "friendly",
         "Dạ {{customer_name}} ơi, về {{product_name}} nếu mình còn cân nhắc về giá hay cách dùng thì cứ nhắn em nhé, "
         "em tư vấn kỹ để mình chọn đúng nhu cầu ạ."),
        ("Tư vấn sản phẩm", "product", "professional",
         "Kính chào {{customer_name}}, {{page_name}} xin phép hỏi thăm mình đã có thêm thông tin cần thiết về "
         "{{product_name}} chưa ạ? Đội ngũ tư vấn luôn sẵn sàng hỗ trợ mình."),
        ("Khách còn phân vân", "hesitation", "friendly",
         "Dạ em hiểu mình còn phân vân về {{product_name}} ạ. Mình cứ chia sẻ điều mình đang lo nhất, "
         "em sẽ giải đáp thẳng thắn để mình dễ quyết định hơn nhé."),
        ("Khách ngừng phản hồi", "no_response", "friendly",
         "Dạ {{customer_name}} ơi, em nhắn lại để mình không bị trôi thông tin về {{product_name}} ạ. "
         "Khi nào tiện mình cứ trả lời em nhé, em vẫn ở đây hỗ trợ mình."),
        ("Kích hoạt lại", "reengagement", "sales",
         "Dạ chào {{customer_name}}, {{page_name}} vẫn giữ thông tin tư vấn {{product_name}} cho mình ạ. "
         "Mình muốn em hỗ trợ chốt đơn luôn hay tư vấn thêm trước ạ?"),
        ("Sắp hết cửa sổ nhắn tin", "window_closing", "professional",
         "Dạ {{customer_name}}, để tránh bị gián đoạn trao đổi về {{product_name}}, mình phản hồi giúp em khi tiện nhé. "
         "Em cảm ơn mình nhiều ạ."),
    ]
    tpl_ids = {}
    for name, cat, style, body in templates:
        tpl_ids[cat] = execute(
            "INSERT INTO templates(name,category,style,body,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (name, cat, style, body, iso(now), iso(now)),
        )

    steps = [
        {"delay_hours": 2, "template_id": tpl_ids["initial"]},
        {"delay_hours": 12, "template_id": tpl_ids["hesitation"]},
        {"delay_hours": 20, "template_id": tpl_ids["window_closing"]},
    ]
    campaign_id = execute(
        "INSERT INTO campaigns(name,page_ids,customer_group,steps,max_followups,send_start,send_end,"
        "work_days,ai_style,use_ai,active,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,1,?)",
        ("Chăm sóc khách chưa phản hồi", json.dumps([page_id, page2_id]), "all",
         json.dumps(steps), 3, "07:00", "22:00", "[0,1,2,3,4,5,6]", "friendly", 0, iso(now)),
    )
    execute(
        "INSERT INTO campaigns(name,page_ids,customer_group,steps,max_followups,send_start,send_end,"
        "work_days,ai_style,use_ai,active,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,0,?)",
        ("Chăm sóc khách hỏi giá (AI)", json.dumps([page_id]), "price",
         json.dumps([{"delay_hours": 1, "template_id": tpl_ids["price"]},
                     {"delay_hours": 8, "template_id": tpl_ids["reengagement"]}]),
         2, "08:00", "21:30", "[0,1,2,3,4,5]", "sales", 1, iso(now)),
    )

    # (tên, sản phẩm, nhân viên, trạng thái, giờ khách nhắn cuối, giờ nhân viên nhắn cuối,
    #  số lần đã chăm sóc, lịch chăm sóc tiếp theo (giờ từ bây giờ, None nếu không), page)
    customers = [
        ("Nguyễn Thu Hằng", "Son dưỡng P'URE Papaya Lips 10g", "Minh Đức", "due", -3.5, -3, 0, -0.05, page_id),
        ("Trần Văn Nam", "Kem tay Lanolin Hand Cream", "Minh Đức", "due", -2.6, -2.2, 0, 0.03, page_id),
        ("Phạm Ngọc Anh", "Sữa rửa mặt Tea Tree Cleanser", "Thu Trang", "waiting", -1.2, -0.8, 0, 1.2, page_id),
        ("Lê Hoàng Yến", "Son dưỡng P'URE Papaya Lips 10g", "Thu Trang", "waiting", -0.4, -0.25, 0, 1.75, page_id),
        ("Vũ Thị Mai", "Kem tay Lanolin Hand Cream", "Minh Đức", "sent1", -5, -4.5, 1, 7.5, page_id),
        ("Đỗ Quốc Bảo", "Sữa rửa mặt Goat Milk Cleanser", "Minh Đức", "sent2", -14, -13.5, 2, 6, page_id),
        ("Hoàng Phương Linh", "Son dưỡng P'URE Papaya Lips 10g", "Thu Trang", "replied", -0.2, -3, 1, None, page_id),
        ("Bùi Thanh Tùng", "Set quà Tết Hoa Anh HA10", "Minh Đức", "purchased", -6, -5.5, 1, None, page2_id),
        ("Ngô Khánh Vy", "Kem tay Lanolin Hand Cream", "Thu Trang", "stopped", -4, -3.8, 0, None, page_id),
        ("Đặng Minh Quân", "Sữa rửa mặt Tea Tree Cleanser", "Minh Đức", "ineligible", -30, -29, 0, None, page_id),
        ("Trịnh Thu Hà", "Set quà Tết Hoa Anh HA15", "Thu Trang", "new_consulted", -0.15, -0.05, 0, 1.95, page2_id),
        ("Lý Gia Huy", "Son dưỡng P'URE Papaya Lips 10g", "Minh Đức", "waiting", -1.8, -1.5, 0, 0.5, page_id),
    ]
    conv_msgs = {
        "price": [("customer", "Sản phẩm này giá bao nhiêu vậy shop?"),
                  ("staff", "Dạ em chào anh/chị, em gửi mình thông tin và giá chi tiết của sản phẩm ạ. Mình đang quan tâm dùng cho nhu cầu nào để em tư vấn đúng nhất ạ?")],
        "general": [("customer", "Shop tư vấn giúp mình sản phẩm này với ạ"),
                    ("staff", "Dạ em chào anh/chị, em tư vấn chi tiết cho mình ngay đây ạ. Da mình thuộc loại da nào để em hướng dẫn cách dùng phù hợp nhất ạ?")],
    }
    cust_ids = []
    for i, (name, product, staff, status, cust_h, staff_h, sent, next_h, pref) in enumerate(customers):
        last_cust = now + cust_h * h
        last_staff = now + staff_h * h
        anchor = last_staff
        nxt = (now + next_h * h) if next_h is not None else None
        opted = 1 if status == "stopped" else 0
        order = "ordered" if status == "purchased" else "none"
        last_sender = "customer" if status == "replied" else "staff"
        stop_reason = "opt_out" if status == "stopped" else (
            "window_expired" if status == "ineligible" else "")
        cid = execute(
            "INSERT INTO customers(page_ref,conversation_id,psid,name,product,salesperson,status,"
            "last_customer_at,last_staff_at,last_sender,anchor_at,followups_sent,next_followup_at,"
            "order_status,opted_out,campaign_id,stop_reason,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pref, f"sandbox-conv-{i+1}", f"sandbox-psid-{i+1}", name, product, staff, status,
             iso(last_cust), iso(last_staff), last_sender, iso(anchor), sent,
             iso(nxt) if nxt else None, order, opted, campaign_id, stop_reason, iso(now), iso(now)),
        )
        cust_ids.append(cid)
        msgs = conv_msgs["price" if i % 2 == 0 else "general"]
        t = last_cust - 10 * m
        for sender, body in msgs:
            execute("INSERT INTO messages(customer_id,sender,body,created_at) VALUES(?,?,?,?)",
                    (cid, sender, body, iso(t)))
            t += 5 * m
        if sent >= 1:
            execute("INSERT INTO messages(customer_id,sender,body,created_at) VALUES(?,?,?,?)",
                    (cid, "system",
                     f"Dạ em chào {name.split()[-1]}, lúc nãy mình đang xem {product}, "
                     "không biết mình còn thắc mắc gì để em hỗ trợ thêm không ạ?",
                     iso(last_staff + 2 * h)))
        if status == "replied":
            execute("INSERT INTO messages(customer_id,sender,body,created_at) VALUES(?,?,?,?)",
                    (cid, "customer", "Dạ mình xem rồi, để mình cân nhắc thêm chút nhé shop",
                     iso(last_cust)))
        if nxt and status in ("waiting", "due", "sent1", "sent2", "new_consulted"):
            step = sent + 1
            execute(
                "INSERT INTO scheduled(customer_id,campaign_id,step,scheduled_at,status,idempotency_key,created_at)"
                " VALUES(?,?,?,?,'pending',?,?)",
                (cid, campaign_id, step, iso(nxt), f"seed-{cid}-{step}", iso(now)),
            )

    # Lịch sử 7 ngày qua để biểu đồ có dữ liệu mô phỏng
    import random
    rng = random.Random(42)
    for day in range(6, -1, -1):
        base = now - day * timedelta(days=1)
        n_sent = rng.randint(4, 11)
        for j in range(n_sent):
            cid = cust_ids[rng.randrange(len(cust_ids))]
            sent_at = base - rng.randint(1, 10) * h
            execute(
                "INSERT INTO history(customer_id,campaign_id,step,content,scheduled_at,sent_at,status,"
                "api_response,created_at) VALUES(?,?,?,?,?,?, 'success',?,?)",
                (cid, campaign_id, rng.randint(1, 2),
                 "[Sandbox] Tin nhắn chăm sóc tự động (dữ liệu mô phỏng)",
                 iso(sent_at), iso(sent_at), "sandbox: simulated", iso(sent_at)),
            )
            if rng.random() < 0.45:
                execute(
                    "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
                    " VALUES(?,?,0,'Khách đã phản hồi sau tin chăm sóc',?,'replied',?)",
                    (cid, campaign_id, iso(sent_at + 30 * m), iso(sent_at + 30 * m)),
                )
            if rng.random() < 0.18:
                execute(
                    "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
                    " VALUES(?,?,0,'Khách đã chuyển đổi thành đơn hàng',?,'converted',?)",
                    (cid, campaign_id, iso(sent_at + 2 * h), iso(sent_at + 2 * h)),
                )
    audit(None, "seed_sandbox", "Khởi tạo dữ liệu sandbox mô phỏng")
