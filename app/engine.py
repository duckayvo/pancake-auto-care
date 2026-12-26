"""Bộ máy chăm sóc tự động:
- Nhận diện khách đủ điều kiện (đã được tư vấn, chưa phản hồi, chưa mua,
  chưa từ chối, còn trong cửa sổ nhắn tin của Meta).
- Lên lịch + gửi tin chăm sóc theo chiến dịch, kiểm tra lại điều kiện
  NGAY TRƯỚC KHI GỬI.
- Điều kiện dừng ngay lập tức: khách trả lời / đặt hàng / nhân viên tư vấn
  tiếp / khách từ chối / hội thoại đã xử lý xong / hết cửa sổ nhắn tin.
- Chống gửi trùng bằng idempotency key duy nhất cho mỗi (hội thoại, bước,
  mốc tư vấn gốc); không bao giờ gửi 2 tin cùng lúc cho một hội thoại.
- Sinh tin nhắn cá nhân hoá (bộ máy nội bộ + tuỳ chọn API AI tương thích OpenAI).
"""
import hashlib
import json
import re
import urllib.request
from datetime import timedelta

from . import db
from . import license as _lic, security
from .pancake import PancakeClient, PancakeError

_last_refresh = None
TERMINAL_STATUSES = {"replied", "purchased", "stopped", "ineligible"}


def _window_hours():
    try:
        hours = float(db.get_setting("messaging_window_hours", "24"))
        if hours == 0 and not _lic.has_feature("unlimited_window"):
            return 24.0  # gói Cơ bản: cửa sổ 24 giờ; không giới hạn thuộc gói Nâng cao
        return hours
    except ValueError:
        return 24.0


def _tz_offset():
    try:
        return float(db.get_setting("timezone_offset_hours", "7"))
    except ValueError:
        return 7.0


def local_now(now=None):
    return (now or db.now_utc()) + timedelta(hours=_tz_offset())


def window_expires_at(customer):
    hours = _window_hours()
    if hours <= 0:
        return None  # 0 = không giới hạn cửa sổ (chủ Page tự quyết, xem Cài đặt)
    last = db.parse_iso(customer.get("last_customer_at"))
    if not last:
        return None
    return last + timedelta(hours=hours)


def keywords(setting_key):
    raw = db.get_setting(setting_key, "")
    return [k.strip().lower() for k in raw.split(",") if k.strip()]


def contains_keyword(text, setting_key):
    t = (text or "").lower()
    return any(k in t for k in keywords(setting_key))


# ---------------------------------------------------------------- giới tính / xưng hô
_FEMALE_NAMES = {"thị","hoa","lan","mai","hương","thảo","linh","trang","huyền","phương",
    "thủy","thu","hà","ngọc","nhung","diệp","quỳnh","trâm","vy","my","hạnh","tuyết","nhi",
    "thư","hiền","loan","phượng","oanh","yến","kiều","duyên","thắm","hồng","cúc","đào","liễu"}
_MALE_NAMES = {"văn","đức","minh","tuấn","hùng","nam","long","thắng","cường","dũng","huy",
    "khoa","phong","sơn","tùng","hải","đạt","thành","công","phúc","lộc","tài","khánh","duy",
    "hiếu","trung","kiên","bình","quang","vinh","tâm","tiến","hậu","thịnh","lâm","phát"}


def detect_gender(customer):
    """Nhận diện giới tính: ưu tiên dữ liệu đã lưu/Pancake, sau đó đoán theo tên Việt."""
    g = (customer.get("gender") or "").strip().lower()
    if g in ("male", "nam", "m", "1"):
        return "male"
    if g in ("female", "nữ", "nu", "f", "2"):
        return "female"
    parts = [p.lower() for p in (customer.get("name") or "").split() if p]
    if not parts:
        return ""
    if "thị" in parts:
        return "female"
    if "văn" in parts:
        return "male"
    last = parts[-1]
    if last in _FEMALE_NAMES:
        return "female"
    if last in _MALE_NAMES:
        return "male"
    if "anh" in parts[:-1]:
        return "female"
    return ""


def pronoun(customer):
    return {"male": "anh", "female": "chị"}.get(detect_gender(customer), "anh/chị")


_ICONS = ["🌸", "✨", "💌", "🌿", "⭐", "🎁", "💖", "🌼", "🍀", "💫", "🌺", "☀️", "🦋", "🌷", "💐", "🕊️"]


def personalize_message(content, customer, step=1):
    """Chuẩn hoá xưng hô theo giới tính + kèm tên khách + icon riêng từng khách.
    Không thay đổi nội dung chính anh đưa cho tool."""
    text = (content or "").strip()
    if not text:
        return text
    pro = pronoun(customer)
    name = (customer.get("name") or "").strip()
    short = name.split()[-1] if name else ""
    if pro in ("anh", "chị"):
        text = text.replace("anh/chị", pro).replace("Anh/Chị", pro.capitalize())
        text = text.replace("chị/anh", pro)
    if short and short.lower() not in text.lower():
        text = f"Dạ em chào {pro} {short} ạ. " + text[0].lower() + text[1:]
    if db.get_setting("vary_icons", "1") == "1":
        idx = (int(customer.get("id") or 0) * 7 + int(step or 1) * 3) % len(_ICONS)
        icon = _ICONS[idx]
        if icon not in text:
            text = f"{icon} {text}" if idx % 2 == 0 else f"{text} {icon}"
    return text


# ---------------------------------------------------------------- mẫu tin / AI
def render_template(body, customer, page_name=""):
    name = (customer.get("name") or "").strip()
    short_name = name.split()[-1] if name else "anh/chị"
    values = {
        "customer_name": short_name,
        "full_name": name or "anh/chị",
        "product_name": (customer.get("product") or "").strip()
        or "sản phẩm mình đang quan tâm",
        "salesperson_name": (customer.get("salesperson") or "").strip() or "em",
        "page_name": page_name or "shop",
        "anh_chi": pronoun(customer),
        "ten_khach": short_name,
        "xung_ho": pronoun(customer),
    }
    out = body or ""
    for k, v in values.items():
        out = out.replace("{{" + k + "}}", v).replace("{" + k + "}", v)
    out = re.sub(r"\{\{[^}]+\}\}", "", out)          # biến thiếu -> bỏ, không để vỡ câu
    out = re.sub(r"\s+([,.!?])", r"\1", out)
    out = re.sub(r" {2,}", " ", out).strip()
    return out


def detect_intent(messages):
    text = " ".join(m["body"].lower() for m in messages if m["sender"] == "customer")
    if any(k in text for k in ["giá", "bao nhiêu", "đắt", "rẻ", "khuyến mãi", "giảm"]):
        return "price"
    if any(k in text for k in ["ship", "giao", "vận chuyển", "phí"]):
        return "shipping"
    if any(k in text for k in ["cách dùng", "sử dụng", "dùng sao", "hướng dẫn"]):
        return "usage"
    if any(k in text for k in ["suy nghĩ", "cân nhắc", "để xem", "chưa chắc"]):
        return "hesitation"
    return "general"


def generate_ai_message(customer, page_name="", style="friendly", step=1):
    """Sinh tin chăm sóc cá nhân hoá tiếng Việt. Ưu tiên API AI nếu đã cấu hình,
    lỗi/không có key thì dùng bộ máy nội bộ. Không bịa giảm giá/tồn kho."""
    messages = db.query(
        "SELECT sender,body,created_at FROM messages WHERE customer_id=? ORDER BY id",
        (customer["id"],),
    )
    if db.get_setting("ai_provider") == "openai_compatible":
        text = _generate_via_api(customer, page_name, style, step, messages)
        if text:
            return text
    return _generate_builtin(customer, page_name, style, step, messages)


def _generate_builtin(customer, page_name, style, step, messages):
    name = (customer.get("name") or "").strip()
    short = name.split()[-1] if name else "anh/chị"
    product = (customer.get("product") or "").strip() or "sản phẩm mình đang quan tâm"
    staff = (customer.get("salesperson") or "").strip()
    page = page_name or "shop"
    intent = detect_intent(messages)

    greet = {
        "friendly": f"Dạ em chào {short} ạ",
        "professional": f"Kính chào {short}",
        "sales": f"Dạ chào {short}",
    }[style if style in ("friendly", "professional", "sales") else "friendly"]
    intro = f", em là {staff} bên {page}" if staff and step == 1 else ""

    focus = {
        "price": f"về giá của {product}, nếu mình còn cân nhắc thì cứ nhắn em, em giải thích rõ để mình dễ so sánh và chọn đúng nhu cầu ạ",
        "shipping": f"về giao hàng của {product}, mình cho em xin khu vực nhận hàng để em kiểm tra thời gian giao chính xác cho mình ạ",
        "usage": f"về cách dùng {product}, em có thể hướng dẫn chi tiết từng bước để mình dùng đúng và hiệu quả nhất ạ",
        "hesitation": f"em hiểu mình còn phân vân về {product}, mình cứ chia sẻ điều mình lo nhất, em giải đáp thẳng thắn cho mình ạ",
        "general": f"lúc nãy mình đang xem {product}, không biết mình còn thắc mắc gì để em hỗ trợ thêm không ạ?",
    }[intent]

    if step >= 3:
        closing = "Để tránh bị gián đoạn trao đổi, mình phản hồi giúp em khi tiện nhé. Em cảm ơn mình nhiều ạ."
        return f"{greet}{intro}. Em nhắn lại lần cuối về {product} ạ. {closing}"
    if step == 2:
        return (f"{greet}{intro}. Em hỏi thăm lại mình một chút ạ, {focus}. "
                "Mình cứ trả lời khi tiện nhé, em vẫn ở đây hỗ trợ mình.")
    sentence = focus[0].upper() + focus[1:]
    if not sentence.endswith(("?", ".", "!")):
        sentence += "."
    return f"{greet}{intro}. {sentence}"


def _generate_via_api(customer, page_name, style, step, messages):
    key = security.decrypt_secret(db.get_setting("ai_api_key_enc"))
    if not key:
        return None
    base = db.get_setting("ai_base_url", "https://api.openai.com/v1").rstrip("/")
    model = db.get_setting("ai_model", "gpt-4o-mini")
    style_vi = {"friendly": "thân thiện như nhân viên tư vấn",
                "professional": "chuyên nghiệp, lịch sự",
                "sales": "hướng bán hàng nhưng không gây áp lực"}.get(style, "thân thiện")
    convo = "\n".join(
        f"{'Khách' if m['sender']=='customer' else 'Nhân viên'}: {m['body']}"
        for m in messages[-8:]
    )
    prompt = (
        "Bạn là nhân viên chăm sóc khách hàng của một shop Việt Nam. "
        f"Hãy viết MỘT tin nhắn chăm sóc lần {step} bằng tiếng Việt tự nhiên, phong cách {style_vi}, "
        "ngắn gọn 2-3 câu, cá nhân hoá theo hội thoại. Tuyệt đối không bịa giảm giá, "
        "khuyến mãi, tồn kho hay cam kết hiệu quả. Chỉ trả về nội dung tin nhắn.\n"
        f"Khách: {customer.get('name') or 'anh/chị'}; Sản phẩm: {customer.get('product') or 'chưa rõ'}; "
        f"Page: {page_name}\nHội thoại gần nhất:\n{convo}"
    )
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7,
        "max_tokens": 220,
    }).encode()
    req = urllib.request.Request(base + "/chat/completions", data=payload, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + key)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
        text = data["choices"][0]["message"]["content"].strip()
        return text or None
    except Exception:
        return None  # rơi về bộ máy nội bộ, không chặn luồng gửi


# ---------------------------------------------------------------- điều kiện
def care_all():
    """Chế độ chăm sóc mọi khách (trừ khách đã chặn Page / từ chối nhận tin)."""
    return db.get_setting("care_all_customers", "1") == "1"


def _norm_tag(name):
    return " ".join(str(name or "").strip().upper().split())


def campaign_matches_time(customer, campaign, now=None):
    """Khách có thuộc khoảng thời gian chiến dịch nhắm tới không.
    relative: khách nhắn cách đây từ target_days_min đến target_days_max ngày.
    custom: ngày khách nhắn nằm trong [target_from, target_to]."""
    mode = (campaign or {}).get("target_mode") or "all"
    if mode == "all":
        return True
    now = now or db.now_utc()
    basis = customer.get("first_customer_at") if campaign.get("target_basis") == "first" \
        else customer.get("last_customer_at")
    when = db.parse_iso(basis) or db.parse_iso(customer.get("created_at"))
    if not when:
        return False
    if mode == "relative":
        age_days = (now - when).total_seconds() / 86400
        lo = campaign.get("target_days_min")
        hi = campaign.get("target_days_max")
        if lo is not None and age_days < lo:
            return False
        if hi is not None and age_days > hi:
            return False
        return True
    if mode == "custom":
        day = (when + timedelta(hours=_tz_offset())).strftime("%Y-%m-%d")
        if campaign.get("target_from") and day < campaign["target_from"]:
            return False
        if campaign.get("target_to") and day > campaign["target_to"]:
            return False
        return True
    return True


def eligibility(customer, campaign=None, now=None, check_hours=True):
    """Kiểm tra khách có được gửi tin chăm sóc ngay lúc này không.
    Trả về (đủ_điều_kiện, mã_lý_do)."""
    now = now or db.now_utc()
    if customer.get("blocked"):
        return False, "blocked"
    if customer.get("opted_out"):
        return False, "opt_out"
    if customer.get("excluded"):
        return False, "excluded"
    if customer.get("paused"):
        return False, "paused"
    if check_hours:
        # Giờ yên lặng: không gửi tin chăm sóc ban đêm
        offset = int(db.get_setting("timezone_offset_hours", "7") or 7)
        local = now + timedelta(hours=offset)
        cur = local.strftime("%H:%M")
        qs = db.get_setting("quiet_start", "22:00")
        qe = db.get_setting("quiet_end", "07:00")
        if qs and qe and qs != qe:
            in_quiet = (cur >= qs or cur < qe) if qs > qe else (qs <= cur < qe)
            if in_quiet:
                return False, "outside_send_hours"
        # Giới hạn gửi mỗi Page mỗi ngày (0 = không giới hạn)
        limit = int(db.get_setting("daily_limit_per_page", "0") or 0)
        if limit > 0 and customer.get("page_ref"):
            today = local.strftime("%Y-%m-%d")
            sent_today = db.query_one(
                "SELECT COUNT(*) n FROM history h JOIN customers c ON c.id=h.customer_id "
                "WHERE c.page_ref=? AND h.status='success' AND substr(h.created_at,1,10)=?",
                (customer["page_ref"], today))
            if sent_today and sent_today["n"] >= limit:
                return False, "outside_send_hours"
    if not care_all():
        if customer.get("resolved"):
            return False, "resolved"
        if customer.get("order_status") == "ordered":
            return False, "purchased"
        if customer.get("status") in TERMINAL_STATUSES:
            return False, customer["status"]
        if not customer.get("last_staff_at"):
            return False, "no_consultation"
        if customer.get("last_sender") == "customer":
            return False, "customer_replied"
    expires = window_expires_at(customer)
    if expires and now >= expires:
        return False, "window_expired"
    if campaign:
        if not campaign.get("active"):
            return False, "campaign_inactive"
        if not campaign_matches_time(customer, campaign, now):
            return False, "outside_target_range"
        try:
            cust_tags = {_norm_tag(x) for x in json.loads(customer.get("tags") or "[]")}
        except ValueError:
            cust_tags = set()
        try:
            include = {_norm_tag(x) for x in json.loads(campaign.get("include_tags") or "[]")}
            exclude = {_norm_tag(x) for x in json.loads(campaign.get("exclude_tags") or "[]")}
        except ValueError:
            include, exclude = set(), set()
        if include and not (cust_tags & include):
            return False, "tag_not_included"
        if exclude and (cust_tags & exclude):
            return False, "tag_excluded"
        sent_in_campaign = db.query_one(
            "SELECT COUNT(*) n FROM history WHERE customer_id=? AND campaign_id=? "
            "AND status IN ('success','dry_run') AND created_at>=?",
            (customer["id"], campaign["id"], campaign.get("created_at") or ""))["n"]
        if sent_in_campaign >= campaign.get("max_followups", 3):
            return False, "max_followups"
        if check_hours and not _within_send_hours(campaign, now):
            return False, "outside_send_hours"
    return True, "ok"


def _within_send_hours(campaign, now):
    local = local_now(now)
    try:
        days = json.loads(campaign.get("work_days") or "[0,1,2,3,4,5,6]")
    except ValueError:
        days = list(range(7))
    if local.weekday() not in days:
        return False
    def to_min(s):
        try:
            hh, mm = str(s).split(":")
            return int(hh) * 60 + int(mm)
        except Exception:
            return 0
    cur = local.hour * 60 + local.minute
    return to_min(campaign.get("send_start", "07:00")) <= cur <= to_min(campaign.get("send_end", "22:00"))


def idempotency_key(customer, step, campaign_id=None):
    raw = (f"{customer.get('page_ref')}:{customer.get('conversation_id')}:"
           f"{campaign_id}:{step}:{customer.get('anchor_at')}")
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


# ---------------------------------------------------------------- dừng / sự kiện
def stop_sequence(customer_id, reason, new_status=None):
    """Dừng ngay chuỗi chăm sóc: huỷ mọi lịch đang chờ + ghi lịch sử."""
    now = db.iso(db.now_utc())
    cust = db.query_one("SELECT * FROM customers WHERE id=?", (customer_id,))
    if not cust:
        return
    status = new_status or cust["status"]
    # Idempotent: đã dừng đúng lý do này và không còn lịch chờ thì không ghi
    # thêm lịch sử nữa (refresh_statuses chạy mỗi 30 giây, tránh ngập log/giật lag).
    if cust["status"] == status and cust.get("stop_reason") == reason:
        pending = db.query_one(
            "SELECT COUNT(*) n FROM scheduled WHERE customer_id=? AND status='pending'",
            (customer_id,))["n"]
        if not pending:
            return
    db.execute(
        "UPDATE scheduled SET status='cancelled', cancel_reason=? "
        "WHERE customer_id=? AND status='pending'",
        (reason, customer_id),
    )
    db.execute(
        "UPDATE customers SET status=?, stop_reason=?, next_followup_at=NULL, updated_at=? WHERE id=?",
        (status, reason, now, customer_id),
    )
    db.execute(
        "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,stop_reason,created_at)"
        " VALUES(?,?,0,?,?, 'stopped',?,?)",
        (customer_id, cust.get("campaign_id"), f"Đã dừng chăm sóc tự động: {reason}",
         now, reason, now),
    )


def record_customer_message(customer_id, body, external_id=None, when=None, historical=False, image_url=""):
    """Khách nhắn tin mới -> dừng chăm sóc ngay; nhận diện từ chối/đặt hàng.
    historical=True khi nhập lịch sử cũ lần đầu (kéo khách cũ): chỉ ghi mốc
    thời gian/cờ từ chối/đặt hàng, không sinh dòng lịch sử 'khách phản hồi'
    cho từng tin cũ và không huỷ lịch đang chờ."""
    when = when or db.now_utc()
    cust = db.query_one("SELECT * FROM customers WHERE id=?", (customer_id,))
    if not cust:
        return
    try:
        db.execute(
            "INSERT INTO messages(customer_id,sender,body,external_id,created_at,image_url) VALUES(?,?,?,?,?,?)",
            (customer_id, "customer", body, external_id, db.iso(when), image_url),
        )
    except Exception:
        return  # sự kiện trùng (external_id đã có) -> bỏ qua
    db.execute(
        "UPDATE customers SET last_customer_at=?, last_sender='customer', blocked=0, "
        "first_customer_at=COALESCE(first_customer_at, ?), updated_at=? WHERE id=?",
        (db.iso(when), db.iso(when), db.iso(when), customer_id),
    )
    if contains_keyword(body, "optout_keywords"):
        db.execute("UPDATE customers SET opted_out=1 WHERE id=?", (customer_id,))
        if not historical:
            stop_sequence(customer_id, "opt_out", "stopped")
        return
    if contains_keyword(body, "order_keywords"):
        db.execute("UPDATE customers SET order_status='ordered' WHERE id=?", (customer_id,))
        if not historical:
            db.execute(
                "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
                " VALUES(?,?,0,'Khách đã chuyển đổi thành đơn hàng',?,'converted',?)",
                (customer_id, cust.get("campaign_id"), db.iso(when), db.iso(when)),
            )
        if not care_all():
            if not historical:
                stop_sequence(customer_id, "purchased", "purchased")
            return
    if historical:
        return
    if care_all():
        # Chăm sóc mọi khách: khách nhắn lại -> mở chu kỳ chăm sóc mới từ mốc này,
        # huỷ lịch cũ để không gửi dồn, đếm lại số lần chăm sóc.
        db.execute(
            "UPDATE scheduled SET status='cancelled', cancel_reason='customer_replied' "
            "WHERE customer_id=? AND status='pending'", (customer_id,))
        db.execute(
            "UPDATE customers SET anchor_at=?, followups_sent=0, status='waiting', "
            "stop_reason='', resolved=0, next_followup_at=NULL, updated_at=? WHERE id=?",
            (db.iso(when), db.iso(when), customer_id))
        db.execute(
            "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
            " VALUES(?,?,0,'Khách đã phản hồi — mở chu kỳ chăm sóc mới',?,'replied',?)",
            (customer_id, cust.get("campaign_id"), db.iso(when), db.iso(when)),
        )
    else:
        stop_sequence(customer_id, "customer_replied", "replied")
        db.execute(
            "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
            " VALUES(?,?,0,'Khách đã phản hồi sau tin chăm sóc',?,'replied',?)",
            (customer_id, cust.get("campaign_id"), db.iso(when), db.iso(when)),
        )


def record_staff_message(customer_id, body, external_id=None, when=None, is_ours=False, image_url=""):
    """Nhân viên nhắn tin. Nếu là nhân viên tư vấn tiếp (không phải tin tự động
    của hệ thống) -> dừng chuỗi hiện tại và đặt lại mốc tư vấn mới."""
    when = when or db.now_utc()
    try:
        db.execute(
            "INSERT INTO messages(customer_id,sender,body,external_id,created_at,image_url) VALUES(?,?,?,?,?,?)",
            (customer_id, "system" if is_ours else "staff", body, external_id, db.iso(when), image_url),
        )
    except Exception:
        return
    if is_ours:
        db.execute(
            "UPDATE customers SET last_sender='system', updated_at=? WHERE id=?",
            (db.iso(when), customer_id),
        )
        return
    # Nhân viên chủ động tư vấn tiếp: huỷ lịch cũ, bắt đầu chu kỳ chờ mới
    db.execute(
        "UPDATE scheduled SET status='cancelled', cancel_reason='staff_resumed' "
        "WHERE customer_id=? AND status='pending'",
        (customer_id,),
    )
    db.execute(
        "UPDATE customers SET last_staff_at=?, last_sender='staff', anchor_at=?, "
        "followups_sent=0, status='waiting', stop_reason='', resolved=0, updated_at=? WHERE id=?",
        (db.iso(when), db.iso(when), db.iso(when), customer_id),
    )


# ---------------------------------------------------------------- lên lịch
def campaign_for(customer, now=None, campaigns=None):
    now = now or db.now_utc()
    candidates = []
    for c in (campaigns if campaigns is not None
              else db.query("SELECT * FROM campaigns WHERE active=1 ORDER BY id")):
        try:
            page_ids = json.loads(c.get("page_ids") or "[]")
        except ValueError:
            page_ids = []
        if page_ids and customer.get("page_ref") not in page_ids:
            continue
        if not campaign_matches_time(customer, c, now):
            continue
        try:
            cust_tags = {_norm_tag(x) for x in json.loads(customer.get("tags") or "[]")}
            include = {_norm_tag(x) for x in json.loads(c.get("include_tags") or "[]")}
            exclude = {_norm_tag(x) for x in json.loads(c.get("exclude_tags") or "[]")}
        except ValueError:
            cust_tags, include, exclude = set(), set(), set()
        if include and not (cust_tags & include):
            continue
        if exclude and (cust_tags & exclude):
            continue
        candidates.append(c)
    if not candidates:
        return None
    # Ưu tiên chiến dịch nhắm khoảng thời gian cụ thể (khách cũ/khách mới)
    # hơn chiến dịch chung cho mọi khách.
    for c in candidates:
        if json.loads(c.get("include_tags") or "[]"):
            return c
    for c in candidates:
        if (c.get("target_mode") or "all") != "all":
            return c
    if customer.get("campaign_id"):
        for c in candidates:
            if c["id"] == customer["campaign_id"]:
                return c
    return candidates[0]


def ensure_schedule(customer, campaign, now=None):
    """Tạo lịch cho bước chăm sóc tiếp theo nếu chưa có (idempotent)."""
    now = now or db.now_utc()
    try:
        steps = json.loads(campaign.get("steps") or "[]")
    except ValueError:
        steps = []
    sent_in_campaign = db.query_one(
        "SELECT COUNT(*) n FROM history WHERE customer_id=? AND campaign_id=? "
        "AND status IN ('success','dry_run') AND created_at>=?",
        (customer["id"], campaign["id"], campaign.get("created_at") or ""))["n"]
    step_no = sent_in_campaign + 1
    if step_no > len(steps) or step_no > campaign.get("max_followups", 3):
        return None
    anchor = (db.parse_iso(customer.get("anchor_at")) or db.parse_iso(customer.get("last_staff_at"))
              or db.parse_iso(customer.get("last_customer_at")) or db.parse_iso(customer.get("created_at")))
    if not anchor:
        return None
    delay = float(steps[step_no - 1].get("delay_hours", 2))
    when = anchor + timedelta(hours=delay)
    # Bước 3: gửi trước khi hết cửa sổ nhắn tin, chừa ít nhất 30 phút
    expires = window_expires_at(customer)
    if expires and when >= expires:
        when = expires - timedelta(minutes=30)
    if when < now:
        when = now  # đã quá hạn -> đến lịch ngay (vẫn kiểm tra điều kiện khi gửi)
    key = idempotency_key(customer, step_no, campaign["id"])
    existing = db.query_one("SELECT * FROM scheduled WHERE idempotency_key=?", (key,))
    if existing:
        return existing
    sid = db.execute(
        "INSERT INTO scheduled(customer_id,campaign_id,step,scheduled_at,status,idempotency_key,created_at)"
        " VALUES(?,?,?,?,'pending',?,?)",
        (customer["id"], campaign["id"], step_no, db.iso(when), key, db.iso(now)),
    )
    db.execute(
        "UPDATE customers SET next_followup_at=?, campaign_id=?, updated_at=? WHERE id=?",
        (db.iso(when), campaign["id"], db.iso(now), customer["id"]),
    )
    return db.query_one("SELECT * FROM scheduled WHERE id=?", (sid,))


def refresh_statuses(now=None):
    """Cập nhật trạng thái chờ/đến lịch/hết cửa sổ + tạo lịch còn thiếu."""
    now = now or db.now_utc()
    if care_all():
        customers = db.query(
            "SELECT * FROM customers WHERE blocked=0 AND opted_out=0 AND excluded=0 AND paused=0")
    else:
        customers = db.query(
            "SELECT * FROM customers WHERE status NOT IN ('replied','purchased','stopped','ineligible')")
    campaigns = db.query("SELECT * FROM campaigns WHERE active=1 ORDER BY id")
    for cust in customers:
        expires = window_expires_at(cust)
        if expires and now >= expires:
            stop_sequence(cust["id"], "window_expired", "ineligible")
            continue
        campaign = campaign_for(cust, now, campaigns)
        if campaign and campaign.get("active"):
            ok, _ = eligibility(cust, campaign, now, check_hours=False)
            if ok:
                if cust["status"] == "ineligible":
                    # Đủ điều kiện trở lại (vd chủ Page mở rộng cửa sổ nhắn tin)
                    db.execute(
                        "UPDATE customers SET status='waiting', stop_reason='', updated_at=? WHERE id=?",
                        (db.iso(now), cust["id"]))
                    cust = dict(cust, status="waiting", stop_reason="")
                ensure_schedule(cust, campaign, now)
        cust = db.query_one("SELECT * FROM customers WHERE id=?", (cust["id"],))
        nxt = db.parse_iso(cust.get("next_followup_at"))
        if cust["status"] in ("waiting", "new_consulted", "due"):
            new_status = "due" if (nxt and now >= nxt) else (
                "new_consulted" if cust["status"] == "new_consulted" and nxt and (nxt - now) > timedelta(hours=1.5)
                else "waiting")
            if new_status != cust["status"]:
                db.execute("UPDATE customers SET status=?, updated_at=? WHERE id=?",
                           (new_status, db.iso(now), cust["id"]))


# ---------------------------------------------------------------- gửi tin
def send_followup(scheduled_row, now=None, manual=False):
    """Gửi một tin chăm sóc đã đến lịch. Kiểm tra lại TOÀN BỘ điều kiện trước khi gửi."""
    now = now or db.now_utc()
    cust = db.query_one("SELECT * FROM customers WHERE id=?", (scheduled_row["customer_id"],))
    if scheduled_row.get("step", 0) >= 101:
        campaign = None  # chuỗi hỏi han khách im lặng, không gắn chiến dịch
        # Khách đã trả lời sau khi lên lịch -> dừng hỏi han ngay
        if cust.get("last_customer_at") and cust.get("last_staff_at") and \
                cust["last_customer_at"] > cust["last_staff_at"]:
            db.execute("UPDATE scheduled SET status='cancelled', cancel_reason='customer_replied' "
                       "WHERE id=?", (scheduled_row["id"],))
            return {"sent": False, "reason": "customer_replied"}
    else:
        campaign = db.query_one("SELECT * FROM campaigns WHERE id=?", (scheduled_row["campaign_id"],)) \
            if scheduled_row.get("campaign_id") else campaign_for(cust)
    page = db.query_one("SELECT * FROM pages WHERE id=?", (cust["page_ref"],)) if cust.get("page_ref") else None

    # Chiếm quyền gửi (chống 2 tiến trình gửi trùng một lịch)
    with db._lock:
        cur = db.conn().execute(
            "UPDATE scheduled SET status='sending' WHERE id=? AND status='pending'",
            (scheduled_row["id"],),
        )
        db.conn().commit()
        if cur.rowcount == 0:
            return {"sent": False, "reason": "already_processed"}

    ok, reason = eligibility(cust, campaign, now, check_hours=not manual)
    if not ok:
        # Ngoài giờ gửi -> hoãn, không huỷ
        if reason == "outside_send_hours":
            db.execute("UPDATE scheduled SET status='pending' WHERE id=?", (scheduled_row["id"],))
            return {"sent": False, "reason": reason, "deferred": True}
        db.execute(
            "UPDATE scheduled SET status='cancelled', cancel_reason=? WHERE id=?",
            (reason, scheduled_row["id"]),
        )
        if reason in ("window_expired",):
            stop_sequence(cust["id"], reason, "ineligible")
        elif reason in ("opt_out", "resolved"):
            stop_sequence(cust["id"], reason, "stopped")
        elif reason == "purchased":
            stop_sequence(cust["id"], reason, "purchased")
        elif reason == "customer_replied":
            stop_sequence(cust["id"], reason, "replied")
        return {"sent": False, "reason": reason}

    # Soạn nội dung: AI hoặc mẫu tin của bước
    step = scheduled_row["step"]
    page_name = page["name"].replace(" (Sandbox)", "") if page else ""
    if step >= 101:  # chuỗi hỏi han khách im lặng
        content = silence_message(cust, step - 100)
        template_image = ""
    elif campaign and campaign.get("use_ai"):
        content = generate_ai_message(cust, page_name, campaign.get("ai_style", "friendly"), step)
    else:
        content = ""
        template_image = ""
        if campaign:
            try:
                steps = json.loads(campaign.get("steps") or "[]")
                tpl_id = steps[step - 1].get("template_id") if step - 1 < len(steps) else None
            except ValueError:
                tpl_id = None
            tpl = db.query_one("SELECT * FROM templates WHERE id=?", (tpl_id,)) if tpl_id else None
            if tpl:
                content = render_template(tpl["body"], cust, page_name)
                template_image = tpl.get("image_data") or ""
        if not content:
            content = generate_ai_message(cust, page_name, "friendly", step)

    content = personalize_message(content, cust, step)
    _same = db.query_one(
        "SELECT id FROM history WHERE customer_id=? AND content=? "
        "AND status IN ('success','dry_run') AND created_at >= datetime('now','-1 day')",
        (cust["id"], content))
    if _same:
        db.execute("UPDATE scheduled SET status='cancelled', cancel_reason='duplicate_content' "
                   "WHERE id=?", (scheduled_row["id"],))
        return {"sent": False, "reason": "duplicate_content"}
    is_live = bool(page and page.get("mode") == "live" and page.get("status") == "connected")
    dry_run = db.get_setting("dry_run", "1") == "1"
    api_response, fail_reason = "", ""
    try:
        if is_live and dry_run:
            api_response = "dry-run: đã sinh tin và ghi log, không gửi thật (tắt trong Cài đặt khi sẵn sàng)"
        elif is_live:
            token = security.decrypt_secret(page["token_enc"])
            client = PancakeClient(page["page_id"], token)
            result = client.send_inbox_message(cust["conversation_id"], content)
            api_response = json.dumps(result)[:500]
            if template_image.startswith("data:"):
                # Pancake không cho gửi chữ + ảnh cùng một tin: gửi ảnh ngay sau tin chữ
                header, b64 = template_image.split(",", 1)
                ctype = header.split(";")[0].replace("data:", "") or "image/jpeg"
                ext = ctype.split("/")[-1].replace("jpeg", "jpg")
                import base64 as _b64
                content_id = client.upload_content(
                    f"mau-tin.{ext}", _b64.b64decode(b64), ctype)
                client.send_inbox_image(cust["conversation_id"], content_id)
                api_response += " | đã gửi kèm ảnh"
        else:
            api_response = "sandbox: simulated (không gửi thật)"
    except PancakeError as e:
        fail_reason = str(e)[:400]
    except Exception as e:  # pragma: no cover
        fail_reason = str(e)[:400]

    if fail_reason:
        retry = 0
        db.execute("UPDATE scheduled SET status='failed', cancel_reason=? WHERE id=?",
                   (fail_reason, scheduled_row["id"]))
        db.execute(
            "INSERT INTO history(customer_id,campaign_id,step,content,scheduled_at,sent_at,status,"
            "api_response,fail_reason,retry_count,created_at) VALUES(?,?,?,?,?,?,'failed',?,?,?,?)",
            (cust["id"], campaign["id"] if campaign else None, step, content,
             scheduled_row["scheduled_at"], db.iso(now), api_response, fail_reason, retry, db.iso(now)),
        )
        # Lỗi nền tảng nghiêm trọng (hết cửa sổ/bị chặn) -> dừng chuỗi
        if "block" in fail_reason.lower():
            db.execute("UPDATE customers SET blocked=1 WHERE id=?", (cust["id"],))
            stop_sequence(cust["id"], "blocked", "stopped")
        elif any(k in fail_reason.lower() for k in ["24", "window", "permission", "policy"]):
            stop_sequence(cust["id"], "platform_restriction", "ineligible")
        return {"sent": False, "reason": "send_failed", "detail": fail_reason}

    db.execute("UPDATE scheduled SET status='sent' WHERE id=?", (scheduled_row["id"],))
    sent_count = cust.get("followups_sent", 0) + 1
    new_status = {1: "sent1", 2: "sent2"}.get(sent_count, "sent3")
    db.execute(
        "UPDATE customers SET followups_sent=?, status=?, last_sender='system', updated_at=? WHERE id=?",
        (sent_count, new_status, db.iso(now), cust["id"]),
    )
    db.execute(
        "INSERT INTO messages(customer_id,sender,body,created_at) VALUES(?,?,?,?)",
        (cust["id"], "system", content, db.iso(now)),
    )
    db.execute(
        "INSERT INTO history(customer_id,campaign_id,step,content,scheduled_at,sent_at,status,"
        "api_response,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (cust["id"], campaign["id"] if campaign else None, step, content,
         scheduled_row["scheduled_at"], db.iso(now),
         "dry_run" if (is_live and dry_run) else "success", api_response, db.iso(now)),
    )
    # Lên lịch bước tiếp theo nếu còn
    cust = db.query_one("SELECT * FROM customers WHERE id=?", (cust["id"],))
    if step >= 101:
        schedule_silence_next(cust, step - 100, now)
    elif campaign:
        nxt = ensure_schedule(cust, campaign, now)
        if not nxt:
            db.execute("UPDATE customers SET next_followup_at=NULL WHERE id=?", (cust["id"],))
    return {"sent": True, "content": content, "live": is_live and not dry_run, "dry_run": bool(is_live and dry_run)}


def run_tick(now=None):
    """Một vòng kiểm tra: đồng bộ Page live, cập nhật trạng thái, gửi tin đến hạn."""
    now = now or db.now_utc()
    summary = {"synced_pages": 0, "sent": 0, "deferred": 0, "cancelled": 0, "errors": []}
    # Page lỗi đồng bộ vẫn phải thử lại mỗi vòng, nếu không khách mới sẽ
    # không bao giờ về nữa sau một lần lỗi mạng/Token tạm thời.
    for page in db.query("SELECT * FROM pages WHERE mode='live' AND status IN ('connected','error')"):
        try:
            sync_page(page)
            summary["synced_pages"] += 1
        except Exception as e:
            summary["errors"].append(f"{page['name']}: {e}")
            db.execute("UPDATE pages SET status='error', last_error=? WHERE id=?",
                       (str(e)[:400], page["id"]))
    try:
        _daily_housekeeping(now)
    except Exception:
        pass
    global _last_refresh
    if _last_refresh is None or (now - _last_refresh).total_seconds() >= 120:
        refresh_statuses(now)
        _last_refresh = now
    try:
        schedule_silence_care(now)
    except Exception:
        pass
    due = db.query(
        "SELECT * FROM scheduled WHERE status='pending' AND scheduled_at<=? ORDER BY scheduled_at",
        (db.iso(now),),
    )
    sent_customers = set()
    real_sends = 0
    try:
        gap = max(0.0, float(db.get_setting("send_gap_seconds", "7")))
    except ValueError:
        gap = 7.0
    try:
        max_sends = max(1, int(db.get_setting("max_sends_per_tick", "5")))
    except ValueError:
        max_sends = 5
    for row in due:
        if summary["sent"] >= max_sends:
            # Giãn nhịp gửi: khách cũ đến hạn hàng loạt không bị gửi dồn một lúc
            # (tránh bị chặn/báo cáo spam); phần còn lại chờ vòng kiểm tra sau.
            summary["deferred"] += 1
            continue
        if row["customer_id"] in sent_customers:
            continue  # không gửi 2 tin cùng lúc cho một hội thoại
        if real_sends and gap:
            time.sleep(gap)  # khoảng cách gửi giữa các khách (mặc định 7 giây)
        result = send_followup(row, now)
        if result.get("sent"):
            summary["sent"] += 1
            sent_customers.add(row["customer_id"])
            if result.get("live"):
                real_sends += 1
        elif result.get("deferred"):
            summary["deferred"] += 1
        else:
            summary["cancelled"] += 1
    return summary


# ---------------------------------------------------------------- đồng bộ Pancake
def extract_message_content(msg):
    """Trả (nội dung chữ sạch, URL ảnh) từ một tin nhắn Pancake.

    Pancake trả chữ dạng HTML (<div>...</div>) và ảnh ở attachments[]
    (type photo/sticker, url trực tiếp — OpenAPI chính thức). Tin ảnh
    thuần có message='<div></div>' nên phải xét cả original_message và
    thẻ <img> nhúng trong HTML, nếu không ảnh bị mất và chữ trống.
    """
    import html as _html

    raw_texts = [str(msg.get(k) or "") for k in ("message", "original_message")]
    image_url = ""
    # 1) attachments: list hoặc dict đơn; url ở att.url / payload.url / link
    atts = msg.get("attachments") or []
    if isinstance(atts, dict):
        atts = [atts]
    for att in atts if isinstance(atts, list) else []:
        if not isinstance(att, dict):
            continue
        payload = att.get("payload") if isinstance(att.get("payload"), dict) else {}
        url = att.get("url") or payload.get("url") or att.get("link") or ""
        if url and att.get("type") in ("photo", "image", "sticker", None, ""):
            image_url = str(url)
            break
    # 2) trường ảnh trực tiếp trên tin nhắn
    if not image_url:
        for key in ("photos", "images", "photo", "image", "image_url"):
            val = msg.get(key)
            if isinstance(val, list) and val:
                first = val[0]
                image_url = str(first.get("url") if isinstance(first, dict) else first)
                break
            if isinstance(val, dict) and val.get("url"):
                image_url = str(val["url"])
                break
            if isinstance(val, str) and val.startswith("http"):
                image_url = val
                break
    # 3) ảnh nhúng dạng <img src=...> trong HTML của message/original_message
    if not image_url:
        for raw in raw_texts:
            m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw, re.I)
            if m:
                image_url = _html.unescape(m.group(1))
                break
    body = ""
    for raw in raw_texts:
        cleaned = _html.unescape(re.sub(r"<[^>]+>", " ", raw))
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned:
            body = cleaned
            break
    if not body and image_url:
        body = "[Hình ảnh]"
    return body, image_url


def sync_page(page):
    """Đọc hội thoại từ Pancake (chỉ đọc) và cập nhật khách hàng/trạng thái.
    Cấu trúc field theo OpenAPI spec chính thức; field thiếu thì bỏ qua an toàn."""
    token = security.decrypt_secret(page["token_enc"])
    if not token:
        raise PancakeError("Chưa có Page Access Token")
    client = PancakeClient(page["page_id"], token)
    tag_map = {}
    try:
        tag_data = client.list_tags()
        for tg in (tag_data.get("tags") or []) if isinstance(tag_data, dict) else []:
            if isinstance(tg, dict) and tg.get("id") is not None:
                tag_map[str(tg["id"])] = tg.get("text") or tg.get("name") or str(tg["id"])
    except Exception:
        pass
    data = client.list_conversations()
    convs = data.get("conversations", []) if isinstance(data, dict) else []
    now = db.now_utc()
    for conv in convs:
        conv_id = str(conv.get("id") or conv.get("conversation_id") or "")
        if not conv_id:
            continue
        customer_info = conv.get("customers") or [{}]
        cust_info = customer_info[0] if customer_info else {}
        name = cust_info.get("name") or conv.get("customer_name") or ""
        psid = str(cust_info.get("fb_id") or cust_info.get("id") or "")
        existing = db.query_one(
            "SELECT * FROM customers WHERE page_ref=? AND conversation_id=?",
            (page["id"], conv_id),
        )
        if not existing:
            cid = db.execute(
                "INSERT INTO customers(page_ref,conversation_id,psid,name,status,created_at,updated_at)"
                " VALUES(?,?,?,?, 'new_consulted',?,?)",
                (page["id"], conv_id, psid, name, db.iso(now), db.iso(now)),
            )
            existing = db.query_one("SELECT * FROM customers WHERE id=?", (cid,))
        elif name and not existing.get("name"):
            db.execute("UPDATE customers SET name=?, psid=? WHERE id=?",
                       (name, psid, existing["id"]))
        gender = str(cust_info.get("gender") or conv.get("gender") or "").lower()
        if gender in ("male", "female", "nam", "nữ") and not existing.get("gender"):
            db.execute("UPDATE customers SET gender=? WHERE id=?",
                       ("male" if gender in ("male", "nam") else "female", existing["id"]))
        if conv.get("is_blocked") or conv.get("blocked") or cust_info.get("is_blocked"):
            db.execute("UPDATE customers SET blocked=1 WHERE id=?", (existing["id"],))
        # Đồng bộ thẻ Pancake gắn trên hội thoại
        raw_tags = conv.get("tags") or []
        tag_names = []
        for tg in raw_tags if isinstance(raw_tags, list) else []:
            if isinstance(tg, dict):
                nm = tg.get("text") or tg.get("name") or tag_map.get(str(tg.get("id")), str(tg.get("id") or ""))
            else:
                nm = tag_map.get(str(tg), str(tg))
            if nm:
                tag_names.append(nm)
        if json.dumps(sorted(tag_names), ensure_ascii=False) != (existing.get("tags") or "[]"):
            db.execute("UPDATE customers SET tags=? WHERE id=?",
                       (json.dumps(sorted(tag_names), ensure_ascii=False), existing["id"]))
        # Đồng bộ toàn bộ thông tin Pancake: SĐT, nhân viên phụ trách, ghi chú, sinh nhật
        phones = conv.get("recent_phone_numbers") or []
        phone = ""
        if phones and isinstance(phones, list):
            first = phones[0]
            phone = str(first.get("phone_number") or first.get("number") or first) if isinstance(first, dict) else str(first)
        assignees = conv.get("current_assign_users") or []
        assignee = ", ".join(
            str(a.get("name") or a.get("id") or "") for a in assignees if isinstance(a, dict))
        pc = conv.get("page_customer") or {}
        notes_raw = pc.get("notes") or []
        notes = " | ".join(
            str(n.get("message") or "") for n in notes_raw if isinstance(n, dict) and n.get("message"))
        birthday = str(pc.get("birthday") or "")
        updates = {}
        if phone and phone != existing.get("phone"):
            updates["phone"] = phone
        if assignee != (existing.get("assignee") or ""):
            updates["assignee"] = assignee
            if assignee and not existing.get("salesperson"):
                updates["salesperson"] = assignee.split(",")[0].strip()
        if notes != (existing.get("notes") or ""):
            updates["notes"] = notes
        if birthday and birthday != existing.get("birthday"):
            updates["birthday"] = birthday
        orders_raw = pc.get("recent_orders") or []
        if orders_raw:
            orders = []
            address = ""
            for o in orders_raw if isinstance(orders_raw, list) else []:
                if not isinstance(o, dict):
                    continue
                items = o.get("items") or o.get("order_items") or []
                item_names = []
                for it in items if isinstance(items, list) else []:
                    if isinstance(it, dict):
                        nm = (it.get("variation_info") or {}).get("name") or it.get("name") or ""
                        qty = it.get("quantity") or 1
                        if nm:
                            item_names.append(f"{nm} x{qty}")
                total = o.get("total_price") or o.get("total") or o.get("cod") or 0
                orders.append({"items": item_names, "total": total,
                               "status": o.get("status") or ""})
                ship = o.get("shipping_address") or {}
                if isinstance(ship, dict):
                    address = ship.get("full_address") or ship.get("address") or address
                address = o.get("shipping_address_full") or address
            orders_json = json.dumps(orders, ensure_ascii=False)
            if orders_json != (existing.get("orders") or ""):
                updates["orders"] = orders_json
            if address and address != existing.get("address"):
                updates["address"] = str(address)
            if orders and existing.get("order_status") != "ordered":
                updates["order_status"] = "ordered"
        if updates:
            sets = ", ".join(f"{k}=?" for k in updates)
            db.execute(f"UPDATE customers SET {sets} WHERE id=?",
                       (*updates.values(), existing["id"]))
        # Đồng bộ tăng dần: hội thoại không thay đổi -> bỏ qua, không gọi API tin nhắn
        conv_hash = hashlib.sha256(json.dumps(conv, sort_keys=True, default=str).encode()).hexdigest()[:32]
        # Nạp lại ảnh + làm sạch HTML cho tin cũ một lần. Cờ phải đổi theo
        # phiên bản sửa parser: bản 3.9.1 đã tiêu cờ cũ, nếu 3.9.2/3.9.3
        # dùng lại cờ đó thì hội thoại cũ không bao giờ được nạp lại ảnh.
        if db.get_setting("resync_images_394", "0") != "1":
            db.set_setting("resync_images_394", "1")
            db.execute("UPDATE customers SET conv_hash=''")
            existing["conv_hash"] = ""
        if existing.get("conv_hash") == conv_hash:
            continue
        # Đọc tin nhắn để xác định người nhắn cuối + phát hiện khách trả lời.
        # Chỉ ghi conv_hash SAU khi đọc thành công, lỗi API thì vòng sau thử lại.
        try:
            # Nạp TOÀN BỘ lịch sử hội thoại: Pancake trả 30 tin/lần,
            # dùng current_count để lấy tiếp các tin cũ hơn cho đến hết.
            msgs = []
            seen_ids = set()
            current_count = None
            for _round in range(40):  # tối đa 1200 tin/hội thoại
                msg_data = client.get_messages(conv_id, current_count=current_count)
                batch = msg_data.get("messages", []) if isinstance(msg_data, dict) else []
                new_batch = [m for m in batch if str(m.get("id") or "") not in seen_ids]
                if not new_batch:
                    break
                for m in new_batch:
                    seen_ids.add(str(m.get("id") or ""))
                msgs.extend(new_batch)
                if len(batch) < 30:
                    break
                current_count = len(msgs)
        except PancakeError:
            continue
        db.execute("UPDATE customers SET conv_hash=? WHERE id=?", (conv_hash, existing["id"]))
        known = {r["external_id"] for r in db.query(
            "SELECT external_id FROM messages WHERE customer_id=? AND external_id IS NOT NULL",
            (existing["id"],))}
        for msg in msgs:
            ext_id = str(msg.get("id") or "")
            if not ext_id:
                continue
            body, image_url = extract_message_content(msg)
            if ext_id in known:
                # Tin đã có: bổ sung ảnh + làm sạch HTML nếu còn thiếu
                if image_url:
                    db.execute(
                        "UPDATE messages SET image_url=? WHERE customer_id=? AND external_id=?"
                        " AND (image_url='' OR image_url IS NULL)",
                        (image_url, existing["id"], ext_id))
                if body:
                    db.execute(
                        "UPDATE messages SET body=? WHERE customer_id=? AND external_id=?"
                        " AND (body LIKE '<%' OR body='')",
                        (body, existing["id"], ext_id))
                continue
            inserted = msg.get("inserted_at") or msg.get("created_at")
            when = db.parse_iso(inserted) or now
            from_customer = bool(msg.get("from_customer")) or (
                str((msg.get("from") or {}).get("id") or "") == psid and psid)
            if from_customer:
                record_customer_message(existing["id"], body, ext_id, when, image_url=image_url)
                maybe_auto_reply(page, existing, body, when)
            else:
                # Tin do chính hệ thống gửi sẽ vọng lại từ Pancake: nhận diện
                # theo nội dung để không hiểu nhầm là nhân viên tư vấn tiếp.
                ours = db.query_one(
                    "SELECT id FROM messages WHERE customer_id=? AND sender='system' AND body=?",
                    (existing["id"], body))
                record_staff_message(existing["id"], body, ext_id, when, is_ours=bool(ours), image_url=image_url)
    _set_capability(page["id"], "read_conversations", True)
    _set_capability(page["id"], "read_messages", True)
    db.execute("UPDATE pages SET last_sync_at=?, status='connected', last_error='' WHERE id=?",
               (db.iso(now), page["id"]))
    return {"conversations": len(convs)}


def _set_capability(page_id, key, value):
    """Hồ sơ năng lực tích hợp: ghi nhận khả năng đã kiểm chứng thật."""
    row = db.query_one("SELECT capabilities FROM pages WHERE id=?", (page_id,))
    if not row:
        return
    try:
        caps = json.loads(row.get("capabilities") or "{}")
    except ValueError:
        caps = {}
    caps[key] = {"ok": bool(value), "at": db.iso(db.now_utc())}
    db.execute("UPDATE pages SET capabilities=? WHERE id=?",
               (json.dumps(caps, ensure_ascii=False), page_id))


INTENT_RULES = [
    ("complaint", ["khiếu nại", "phàn nàn", "lừa", "tệ", "thất vọng"]),
    ("refund_return", ["hoàn tiền", "trả hàng", "đổi trả"]),
    ("human_support", ["gặp nhân viên", "gọi điện", "số điện thoại", "tư vấn viên"]),
    ("wholesale", ["sỉ", "đại lý", "nhà phân phối", "ctv", "cộng tác viên"]),
    ("price", ["giá", "bao nhiêu", "tiền"]),
    ("promotion", ["khuyến mãi", "giảm giá", "ưu đãi", "freeship", "miễn phí ship"]),
    ("shipping", ["ship", "giao", "vận chuyển", "bao lâu nhận"]),
    ("payment", ["thanh toán", "chuyển khoản", "cod", "trả tiền"]),
    ("usage", ["cách dùng", "sử dụng", "dùng sao", "hướng dẫn"]),
    ("ingredients", ["thành phần", "nguyên liệu", "chiết xuất"]),
    ("comparison", ["so sánh", "khác nhau", "tốt hơn"]),
    ("order_status", ["đơn của", "kiểm tra đơn", "đơn hàng đâu"]),
    ("purchase", ["đặt hàng", "chốt đơn", "mình lấy", "cho mình đặt", "mua"]),
    ("hesitation", ["để suy nghĩ", "chưa chắc", "phân vân", "đắt"]),
    ("greeting", ["xin chào", "chào shop", "hello", "hi shop"]),
]


def classify_intent(text):
    q = (text or "").lower()
    for intent, keywords in INTENT_RULES:
        if any(k in q for k in keywords):
            return intent
    return "product_inquiry" if len(q) > 3 else "unclassified"


HANDOFF_KEYWORDS = ["khiếu nại", "phàn nàn", "lừa", "hoàn tiền", "trả hàng",
                    "gặp nhân viên", "gọi điện", "số điện thoại"]


def _page_group(name):
    """Nhóm Page theo tên thật trên Pancake, để chọn đúng bộ mẫu câu AI."""
    n = (name or "").lower()
    if "much moore" in n or "bulla" in n:
        return "kem"
    if "gm cosmetics" in n or "g&m" in n or "cosmetics việt nam" in n:
        return "gm"
    if "hoa anh" in n:
        return "hoa_anh"
    return ""


def _ai_script_for(page, question):
    """Mẫu câu AI theo Page (mục Mẫu tin nhắn, category 'Mẫu AI - <Page>').

    Bản 5.4.0 chỉ nạp mẫu vào giao diện mà engine chưa đọc, nên sửa mẫu
    không có tác dụng. Hàm này nối mẫu vào trả lời tự động: chọn đúng bộ
    mẫu của Page rồi chọn mẫu theo ý định câu hỏi. Câu hỏi giá không dùng
    mẫu chung chung mà để nhánh giá báo giá thật từ catalog.
    """
    if not page:
        return None
    group = _page_group(page.get("name"))
    if not group:
        return None
    rows = db.query(
        "SELECT name, category, body FROM templates"
        " WHERE category LIKE 'Mẫu AI - %' ORDER BY id")
    mine = [r for r in rows if _page_group(r["category"]) == group]
    if not mine:
        return None
    q = (question or "").lower()

    def pick(*name_keys):
        for r in mine:
            if any(k in r["name"].lower() for k in name_keys):
                return r["body"]
        return None

    if any(k in q for k in ["doanh nghiệp", "số lượng lớn", "mua sỉ", "đại lý"]):
        return pick("doanh nghiệp")
    if any(k in q for k in ["tết", "set quà", "giỏ quà", "hộp quà"]):
        return pick("set quà")
    if any(k in q for k in ["giao hàng", "ship", "vận chuyển", "giao tận"]):
        return pick("giao hàng")
    if any(k in q for k in ["da khô", "nứt nẻ", "bong tróc", "khô ráp"]):
        return pick("da khô")
    if any(k in q for k in ["vị nào", "chọn vị", "trẻ nhỏ", "cho bé", "gia đình"]):
        return pick("chọn vị")
    if any(k in q for k in ["chào", "hello", "hi ", "tư vấn", "quan tâm",
                            "inbox", "cho em hỏi", "mình hỏi"]):
        return pick("chào khách mới")
    return None


def generate_auto_reply(customer, question, page=None):
    """Soạn trả lời tự động từ kiến thức của THƯƠNG HIỆU gắn với Page
    (cách ly brand: Page thuộc brand nào chỉ dùng kiến thức brand đó)."""
    knowledge = ""
    if page and page.get("brand_id"):
        brand = db.query_one("SELECT knowledge FROM brands WHERE id=?", (page["brand_id"],))
        if brand:
            knowledge = (brand.get("knowledge") or "").strip()
    if not knowledge:
        knowledge = (db.get_setting("auto_reply_knowledge", "") or "").strip()
    q = (question or "").lower()
    pron = pronoun(customer)
    _nm = (customer.get("name") or "").strip()
    name = _nm.split()[-1] if _nm else ""
    greet = f"Dạ em chào {pron} {name} ạ. " if name else f"Dạ em chào {pron} ạ. "
    if knowledge:
        # Chọn đoạn kiến thức liên quan nhất theo từ khoá chung
        lines = [ln.strip() for ln in knowledge.splitlines() if ln.strip()]
        best, best_score = "", 0
        qwords = set(re.findall(r"[a-zà-ỹ0-9]+", q))
        for ln in lines:
            score = len(qwords & set(re.findall(r"[a-zà-ỹ0-9]+", ln.lower())))
            if score > best_score:
                best, best_score = ln, score
        if best and best_score >= 2:
            return greet + best + f" {pron.capitalize()} cần em tư vấn thêm phần nào không ạ?"
    # Mẫu câu AI theo Page mà chủ shop đã duyệt/sửa trong Mẫu tin nhắn
    script = _ai_script_for(page, question)
    if script:
        return script
    # Kịch bản theo tâm lý khách: do dự giá, lo chất lượng, mua tặng, cho bé
    if any(k in q for k in ["đắt", "mắc", "cao quá", "rẻ hơn", "bớt", "giảm thêm"]):
        return greet + ("Em hiểu " + pron + " muốn cân nhắc kỹ trước khi mua ạ. "
            "Giá bên em là giá bán lẻ chính hãng, sản phẩm nhập khẩu có mã vạch rõ ràng. "
            + pron.capitalize() + " cho em biết ngân sách dự kiến, em chọn giúp " + pron +
            " dòng phù hợp nhất trong tầm giá đó nhé.")
    if any(k in q for k in ["chính hãng", "thật không", "giả", "uy tín", "nguồn gốc", "xuất xứ"]):
        return greet + ("Dạ sản phẩm bên em là hàng nhập khẩu chính hãng, có mã vạch và thông tin "
            "nhà nhập khẩu rõ ràng ạ. " + pron.capitalize() +
            " muốn em gửi ảnh sản phẩm và thông tin chi tiết để " + pron + " kiểm tra trước không ạ?")
    if any(k in q for k in ["tặng", "quà", "biếu", "sinh nhật", "tết"]):
        return greet + ("Dạ mua tặng thì mình nên chọn set nhìn sang và dễ dùng ạ. "
            + pron.capitalize() + " tặng cho ai và ngân sách khoảng bao nhiêu, "
            "em gợi ý giúp " + pron + " 2-3 lựa chọn phù hợp nhất nhé.")
    if any(k in q for k in ["em bé", "trẻ", "sơ sinh", "con em", "bé nhà"]):
        return greet + ("Dạ với bé thì mình ưu tiên dòng dịu nhẹ chuyên cho trẻ nhỏ ạ. "
            "Bé nhà mình bao nhiêu tháng rồi " + pron + ", em tư vấn đúng dòng phù hợp cho bé nhé.")
    if any(k in q for k in ["da khô", "nứt", "bong tróc", "khô ráp", "nẻ"]):
        return greet + ("Dạ da khô nứt nẻ thì mình ưu tiên dòng dưỡng ẩm sâu ạ. "
            + pron.capitalize() + " dùng cho mặt hay toàn thân, em chọn giúp " + pron +
            " sản phẩm và cách dùng phù hợp nhé.")
    if any(k in q for k in ["mụn", "dầu", "nhờn", "lỗ chân lông"]):
        return greet + ("Dạ da dầu mụn thì mình cần làm sạch nhưng không làm khô căng da ạ. "
            + pron.capitalize() + " đang dùng sữa rửa mặt nào rồi, em tư vấn giúp " + pron +
            " dòng kiểm soát dầu phù hợp nhé.")
    if any(k in q for k in ["để em suy nghĩ", "suy nghĩ thêm", "để sau", "chưa cần", "xem thêm"]):
        return greet + ("Dạ vâng ạ, " + pron + " cứ cân nhắc thoải mái. Em gửi " + pron +
            " thông tin tóm tắt để khi cần " + pron + " xem lại cho tiện nhé. "
            "Có điểm nào " + pron + " còn lăn tăn, em giải đáp thêm giúp " + pron + " ạ?")
    if any(k in q for k in ["khuyến mãi", "giảm giá", "ưu đãi", "freeship", "miễn phí ship", "tặng"]):
        brand_id = page.get("brand_id") if page else None
        promos = db.query(
            "SELECT * FROM promotions WHERE active=1 AND (brand_id IS NULL OR brand_id=?)",
            (brand_id,)) if brand_id else db.query(
            "SELECT * FROM promotions WHERE active=1 AND brand_id IS NULL")
        if promos:
            return greet + "Bên em đang có chương trình ưu đãi ạ: " + \
                "; ".join(p["content"] or p["name"] for p in promos[:3]) + \
                f". {pron.capitalize()} muốn em tư vấn thêm không ạ?"
        return greet + f"Hiện tại bên em chưa có chương trình ưu đãi đang chạy ạ. {pron.capitalize()} để lại nhu cầu, có chương trình mới em báo ngay cho {pron} nhé."
    if any(k in q for k in ["giá", "bao nhiêu", "tiền"]):
        brand_id = page.get("brand_id") if page else None
        products = db.query(
            "SELECT * FROM products WHERE active=1 AND (brand_id IS NULL OR brand_id=?)",
            (brand_id,)) if brand_id else db.query(
            "SELECT * FROM products WHERE active=1 AND brand_id IS NULL")
        matched = [pr for pr in products
                   if any(w in q for w in pr["name"].lower().split() if len(w) > 2)]
        chosen = matched or products
        if chosen:
            lines = []
            for pr in chosen[:5]:
                price = pr["price_promo"] or pr["price_retail"]
                if price:
                    lines.append(f"{pr['name']}: {price:,}đ".replace(",", "."))
            if lines:
                extra = ""
                others = [pr for pr in products if pr not in chosen[:5]]
                if others:
                    extra = f" Nhiều khách dùng kèm {others[0]['name']} nữa ạ."
                hist = ""
                try:
                    prev = db.query_one(
                        "SELECT body FROM messages WHERE customer_id=? AND sender='customer' "
                        "ORDER BY id DESC LIMIT 1 OFFSET 1", (customer["id"],))
                    if prev and prev.get("body"):
                        hist = " Em vẫn nhớ nội dung mình trao đổi trước đó ạ."
                except Exception:
                    pass
                return greet + "Em gửi anh/chị bảng giá ạ: " + "; ".join(lines) + "." + extra + hist + \
                    f" {pron.capitalize()} muốn em tư vấn thêm sản phẩm nào không ạ?"
        return greet + f"{pron.capitalize()} cho em xin tên sản phẩm {pron} đang quan tâm, em báo giá chính xác và ưu đãi hiện tại cho {pron} ngay ạ."
    if any(k in q for k in ["ship", "giao", "vận chuyển", "bao lâu"]):
        return greet + f"Bên em giao hàng toàn quốc ạ. {pron.capitalize()} cho em xin địa chỉ nhận hàng, em kiểm tra thời gian và phí giao cụ thể cho {pron} nhé."
    if any(k in q for k in ["cách dùng", "sử dụng", "dùng sao"]):
        return greet + f"{pron.capitalize()} đang hỏi cách dùng sản phẩm nào ạ? Em hướng dẫn chi tiết từng bước cho {pron} ngay."
    return greet + f"Em cảm ơn {pron} đã nhắn tin ạ. {pron.capitalize()} cần em tư vấn sản phẩm nào, em hỗ trợ ngay cho {pron} nhé."


def maybe_auto_reply(page, customer, body, when):
    """Tự động trả lời khách mới nhắn (chỉ tin mới trong 10 phút, tránh trả lời tồn đọng)."""
    if db.get_setting("auto_reply_enabled", "0") != "1":
        return
    if customer.get("blocked") or customer.get("opted_out") or customer.get("paused") \
            or customer.get("excluded"):
        return
    if not (body or "").strip():
        return
    now = db.now_utc()
    if when and (now - when).total_seconds() > 600:
        return
    # Nhân viên đã trả lời sau tin này rồi thì app nhường, không gửi chồng.
    fresh = db.query_one(
        "SELECT last_staff_at FROM customers WHERE id=?", (customer["id"],)) or {}
    staff_at = db.parse_iso(fresh.get("last_staff_at"))
    if staff_at and when and staff_at >= when:
        return
    # Khách nhắn nhiều tin ngắn liên tiếp: chỉ trả lời một lần mỗi phút,
    # tránh app gửi dồn nhiều câu trả lời cho cùng một lượt hỏi.
    recent = db.query_one(
        "SELECT created_at FROM history WHERE customer_id=? AND campaign_id IS NULL"
        " AND step=0 AND status IN ('success','dry_run') ORDER BY id DESC LIMIT 1",
        (customer["id"],))
    if recent:
        last_reply = db.parse_iso(recent.get("created_at"))
        if last_reply and (now - last_reply).total_seconds() < 60:
            return
    # Chống lặp: cùng một nội dung khách chỉ trả lời một lần trong 24 giờ,
    # dù đồng bộ Pancake đọc lại tin cũ nhiều vòng.
    import hashlib as _hl
    _hash = _hl.sha256((body or "").strip().lower().encode()).hexdigest()[:16]
    _dup = db.query_one(
        "SELECT id FROM history WHERE customer_id=? AND step=0 AND content LIKE ? "
        "AND created_at >= datetime('now','-1 day')",
        (customer["id"], "%[q:" + _hash + "]%"))
    if _dup:
        return
    q = (body or "").lower()
    intent = classify_intent(body)
    if customer.get("ai_mode") == "takeover":
        return
    if any(k in q for k in HANDOFF_KEYWORDS):
        db.execute(
            "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
            " VALUES(?,NULL,0,?,?, 'stopped',?)",
            (customer["id"], "Khách cần nhân viên hỗ trợ trực tiếp: " + (body or "")[:200],
             db.iso(now), db.iso(now)))
        return
    # Ý định mua: tạo đơn nháp từ catalog + thông tin khách đã có
    if intent == "purchase":
        brand_id = page.get("brand_id") if page else None
        products = db.query(
            "SELECT * FROM products WHERE active=1 AND (brand_id IS NULL OR brand_id=?)",
            (brand_id,)) if brand_id else db.query(
            "SELECT * FROM products WHERE active=1 AND brand_id IS NULL")
        matched = [pr for pr in products
                   if any(w in q for w in pr["name"].lower().split() if len(w) > 2)]
        pr = matched[0] if matched else (products[0] if len(products) == 1 else None)
        if pr:
            price = pr["price_promo"] or pr["price_retail"]
            exists = db.query_one(
                "SELECT id FROM order_drafts WHERE customer_id=? AND product_name=? "
                "AND status='pending'", (customer["id"], pr["name"]))
            if not exists:
                db.execute(
                    "INSERT INTO order_drafts(customer_id,product_name,quantity,unit_price,"
                    "total,phone,address,note,status,created_at) VALUES(?,?,1,?,?,?,?,?,'pending',?)",
                    (customer["id"], pr["name"], price, price,
                     customer.get("phone") or "", customer.get("address") or "",
                     (body or "")[:300], db.iso(now)))
    content = personalize_message(generate_auto_reply(customer, body, page), customer, 0)
    # Chế độ duyệt trước khi gửi: lưu nháp chờ nhân viên phê duyệt
    if db.get_setting("auto_reply_mode", "auto") == "review" or customer.get("ai_mode") == "review":
        db.execute(
            "INSERT INTO ai_drafts(customer_id,question,intent,draft,status,created_at)"
            " VALUES(?,?,?,?,'pending',?)",
            (customer["id"], body or "", intent, content, db.iso(now)))
        return
    dry_run = db.get_setting("dry_run", "1") == "1"
    status, api_response = "success", ""
    try:
        if dry_run:
            status = "dry_run"
            api_response = "dry-run: trả lời tự động chỉ ghi log, không gửi thật"
        else:
            token = security.decrypt_secret(page["token_enc"])
            client = PancakeClient(page["page_id"], token)
            result = client.send_inbox_message(customer["conversation_id"], content)
            api_response = json.dumps(result)[:500]
            # Gửi kèm ảnh sản phẩm đang tư vấn để khách dễ hình dung
            try:
                _prods = db.query("SELECT * FROM products WHERE active=1 AND image_data LIKE 'data:%'")
                _match = [pr for pr in _prods
                          if any(w in q for w in pr["name"].lower().split() if len(w) > 3)]
                if _match:
                    _img = _match[0]["image_data"]
                    _header, _b64 = _img.split(",", 1)
                    _ctype = _header.split(";")[0].replace("data:", "") or "image/jpeg"
                    _ext = _ctype.split("/")[-1].replace("jpeg", "jpg")
                    import base64 as _b64mod
                    _cid = client.upload_content(f"san-pham.{_ext}", _b64mod.b64decode(_b64), _ctype)
                    client.send_inbox_image(customer["conversation_id"], _cid)
                    api_response += " | đã gửi kèm ảnh sản phẩm"
            except Exception:
                pass
    except Exception as e:
        status, api_response = "failed", str(e)[:400]
    db.execute(
        "INSERT INTO messages(customer_id,sender,body,created_at) VALUES(?,'system',?,?)",
        (customer["id"], content, db.iso(now)))
    db.execute(
        "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,api_response,created_at)"
        " VALUES(?,NULL,0,?,?,?,?,?)",
        (customer["id"], content + f" [q:{_hash}]", db.iso(now), status, api_response, db.iso(now)))


SILENCE_MESSAGES = [
    "Dạ em thấy {pron} chưa phản hồi, chắc {pron} còn đang cân nhắc ạ. "
    "{pron_cap} đang băn khoăn về giá, chất lượng hay cách sử dụng ạ? "
    "{pron_cap} cứ nói thật với em, em tư vấn đúng nhu cầu, không mua cũng không sao ạ.",
    "Dạ em chào {pron}, hôm nay {pron} có rảnh không ạ? "
    "Nhiều khách của em cũng hay lo sản phẩm có hợp với mình không. "
    "{pron_cap} cho em biết điều {pron} lo nhất, em kiểm tra giúp {pron} nhé.",
    "Dạ em gửi {pron} thêm thông tin để {pron} yên tâm ạ: sản phẩm bên em là hàng nhập khẩu chính hãng, "
    "có mã vạch rõ ràng. {pron_cap} muốn em gửi ảnh thật và thông tin chi tiết không ạ?",
    "Dạ {pron} ơi, nếu {pron} còn băn khoăn về giao hàng hay thanh toán thì em giải thích rõ giúp {pron} ạ. "
    "{pron_cap} ở khu vực nào để em báo thời gian giao dự kiến nhé?",
    "Dạ em hỏi thăm {pron} một chút ạ, nhu cầu của {pron} hiện tại còn cần em hỗ trợ không ạ? "
    "Nếu {pron} đã chọn được nơi khác rồi cũng không sao, {pron} cứ cho em biết để em không làm phiền {pron} nữa nhé.",
    "Dạ {pron} ơi, em vẫn giữ thông tin tư vấn cho {pron} ạ. "
    "{pron_cap} cần em so sánh giúp các lựa chọn để dễ quyết định hơn không ạ?",
    "Dạ em chào {pron}, đây là lần em hỏi thăm cuối trong đợt này để tránh làm phiền {pron} ạ. "
    "Khi nào {pron} cần tư vấn thêm, {pron} cứ nhắn lại cho em bất cứ lúc nào nhé. "
    "Em chúc {pron} một ngày thật vui ạ.",
]

def silence_message(customer, day):
    pron = pronoun(customer)
    text = SILENCE_MESSAGES[min(max(day, 1), len(SILENCE_MESSAGES)) - 1]
    return text.format(pron=pron, pron_cap=pron.capitalize())

def schedule_silence_next(customer, day_done, now):
    """Lên lịch hỏi han ngày tiếp theo nếu khách vẫn im lặng."""
    try:
        max_days = int(db.get_setting("silence_care_days", "7"))
    except ValueError:
        max_days = 7
    if day_done >= max_days:
        return None
    if customer.get("blocked") or customer.get("opted_out"):
        return None
    when = now + timedelta(days=1)
    key = f"silence:{customer['id']}:{customer.get('last_customer_at') or ''}:{day_done + 1}"
    try:
        return db.execute(
            "INSERT INTO scheduled(customer_id,campaign_id,step,scheduled_at,status,"
            "idempotency_key,created_at) VALUES(?,NULL,?,?, 'pending',?,?)",
            (customer["id"], 101 + day_done, db.iso(when), key, db.iso(now)))
    except Exception:
        return None

def schedule_silence_care(now=None):
    """Khách xem tin không trả lời: bắt đầu chuỗi hỏi han đoán băn khoăn.

    Điều kiện: tin cuối là của shop/AI, khách im lặng ít nhất 4 giờ,
    chưa chặn/từ chối, chưa có lịch hỏi han đang chờ.
    """
    now = now or db.now_utc()
    if db.get_setting("silence_care_enabled", "1") != "1":
        return 0
    if db.get_setting("auto_reply_enabled", "0") != "1":
        return 0  # anh tắt tự động hoá thì app không tự gửi bất kỳ tin nào
    created = 0
    rows = db.query(
        "SELECT * FROM customers WHERE blocked=0 AND opted_out=0 "
        "AND last_staff_at IS NOT NULL "
        "AND (last_customer_at IS NULL OR last_staff_at > last_customer_at)")
    for cust in rows:
        last_staff = db.parse_iso(cust["last_staff_at"])
        if not last_staff or (now - last_staff).total_seconds() < 4 * 3600:
            continue
        pending = db.query_one(
            "SELECT id FROM scheduled WHERE customer_id=? AND step>=101 AND status='pending'",
            (cust["id"],))
        if pending:
            continue
        done = db.query_one(
            "SELECT COUNT(*) AS n FROM history WHERE customer_id=? AND step>=101 "
            "AND status IN ('success','dry_run')", (cust["id"],))
        if done and done["n"] > 0:
            continue  # chuỗi đã chạy, bước tiếp theo do schedule_silence_next lo
        key = f"silence:{cust['id']}:{cust.get('last_customer_at') or ''}:1"
        try:
            db.execute(
                "INSERT INTO scheduled(customer_id,campaign_id,step,scheduled_at,status,"
                "idempotency_key,created_at) VALUES(?,NULL,101,?,'pending',?,?)",
                (cust["id"], db.iso(now), key, db.iso(now)))
            created += 1
        except Exception:
            pass
    return created


def _daily_housekeeping(now):
    """Sao lưu tự động hằng ngày, cảnh báo khách im lặng lâu, tổng kết tuần."""
    import os, shutil
    day = now.strftime("%Y-%m-%d")
    if db.get_setting("last_housekeeping", "") == day:
        return
    db.set_setting("last_housekeeping", day)
    # 7. Sao lưu dữ liệu mỗi ngày, giữ 7 bản gần nhất
    try:
        src = db.DB_PATH if hasattr(db, "DB_PATH") else None
        if src and os.path.exists(src):
            folder = os.path.join(os.path.dirname(src), "sao-luu")
            os.makedirs(folder, exist_ok=True)
            shutil.copy2(src, os.path.join(folder, f"du-lieu-{day}.db"))
            old = sorted(os.listdir(folder))[:-7]
            for f in old:
                os.remove(os.path.join(folder, f))
    except Exception:
        pass
    # 3. Cảnh báo khách im lặng trên 14 ngày chưa chốt
    try:
        rows = db.query(
            "SELECT COUNT(*) AS n FROM customers WHERE blocked=0 AND opted_out=0 "
            "AND last_customer_at < datetime('now','-14 days')")
        n = rows[0]["n"] if rows else 0
        if n:
            db.execute(
                "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
                " SELECT id,NULL,0,?,?, 'stopped',? FROM customers LIMIT 1",
                (f"Cảnh báo: {n} khách im lặng trên 14 ngày, nhân viên nên kiểm tra và chăm sóc lại.",
                 db.iso(now), db.iso(now)))
    except Exception:
        pass
    # 9. Nhắc mua lại đúng chu kỳ khoảng 30 ngày sau khi chốt
    try:
        rows = db.query(
            "SELECT COUNT(*) AS n FROM customers WHERE status='converted' "
            "AND last_customer_at BETWEEN datetime('now','-35 days') AND datetime('now','-25 days')")
        n = rows[0]["n"] if rows else 0
        if n:
            db.execute(
                "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
                " SELECT id,NULL,0,?,?, 'stopped',? FROM customers LIMIT 1",
                (f"Nhắc mua lại: {n} khách đã mua khoảng 30 ngày trước, sản phẩm sắp hết, nên nhắn hỏi thăm và gợi ý mua lại.",
                 db.iso(now), db.iso(now)))
    except Exception:
        pass
    # 10. Tổng kết cuối ngày
    try:
        new_c = db.query_one("SELECT COUNT(*) AS n FROM customers WHERE created_at >= datetime('now','-1 day')") or {}
        orders = db.query_one("SELECT COUNT(*) AS n FROM order_drafts WHERE created_at >= datetime('now','-1 day')") or {}
        db.execute(
            "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
            " SELECT id,NULL,0,?,?, 'stopped',? FROM customers LIMIT 1",
            (f"Tổng kết ngày: {new_c.get('n',0)} khách mới, {orders.get('n',0)} đơn nháp trong 24 giờ qua.",
             db.iso(now), db.iso(now)))
    except Exception:
        pass
    # 6. Tổng kết tuần vào thứ Hai
    try:
        if now.weekday() == 0 and db.get_setting("last_weekly_summary", "") != day:
            db.set_setting("last_weekly_summary", day)
            new_c = db.query_one("SELECT COUNT(*) AS n FROM customers WHERE created_at >= datetime('now','-7 days')") or {}
            sent = db.query_one("SELECT COUNT(*) AS n FROM history WHERE status='success' AND created_at >= datetime('now','-7 days')") or {}
            db.execute(
                "INSERT INTO history(customer_id,campaign_id,step,content,sent_at,status,created_at)"
                " SELECT id,NULL,0,?,?, 'stopped',? FROM customers LIMIT 1",
                (f"Tổng kết tuần: {new_c.get('n',0)} khách mới, {sent.get('n',0)} tin đã gửi thật trong 7 ngày qua.",
                 db.iso(now), db.iso(now)))
    except Exception:
        pass


def lead_score(customer):
    """Chấm điểm khách tiềm năng: nóng/ấm/nguội từ hành vi nhắn tin."""
    score = 0
    try:
        msgs = db.query_one(
            "SELECT COUNT(*) AS n FROM messages WHERE customer_id=? AND sender='customer'",
            (customer["id"],)) or {}
        score += min(40, (msgs.get("n") or 0) * 8)
        if customer.get("phone"):
            score += 25
        if customer.get("status") == "converted":
            score += 20
        last = db.parse_iso(customer.get("last_customer_at"))
        if last:
            hours = (db.now_utc() - last).total_seconds() / 3600
            if hours < 24:
                score += 15
            elif hours > 24 * 14:
                score -= 20
    except Exception:
        pass
    score = max(0, min(100, score))
    label = "nóng" if score >= 60 else ("ấm" if score >= 30 else "nguội")
    return {"score": score, "label": label}


def best_send_hour(customer_id):
    """Giờ khách hay trả lời nhất, học từ lịch sử nhắn tin."""
    try:
        rows = db.query(
            "SELECT CAST(strftime('%H', created_at) AS INTEGER) AS h, COUNT(*) AS n "
            "FROM messages WHERE customer_id=? AND sender='customer' GROUP BY h ORDER BY n DESC LIMIT 1",
            (customer_id,))
        if rows:
            return (rows[0]["h"] + 7) % 24
    except Exception:
        pass
    return 20
