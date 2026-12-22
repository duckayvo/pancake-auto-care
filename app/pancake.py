"""Client cho Pancake Public API — chỉ dùng endpoint có trong tài liệu chính thức
developer.pancake.biz (OpenAPI spec đã kiểm chứng ở bản tool trước).

- List conversations: GET  https://pages.fm/api/public_api/v2/pages/{page_id}/conversations
- Get messages:       GET  https://pages.fm/api/public_api/v1/pages/{page_id}/conversations/{cid}/messages
- Send inbox msg:     POST https://pages.fm/api/public_api/v1/pages/{page_id}/conversations/{cid}/messages
                      body {"action": "reply_inbox", "message": "..."}
- Auth: query param page_access_token (token lấy trong Pancake: chọn Page →
  Cài đặt → Công cụ → Pancake API). Token KHÔNG bao giờ đưa xuống frontend/log.
- Rate limit: tối đa 5 request/giây/Page; gặp 429 thì chờ và thử lại có giới hạn.
- HTTP 200 chưa chắc đã gửi thành công — bắt buộc kiểm tra trường `success`.
Chỉ dùng thư viện chuẩn (urllib) để chạy được ở mọi nơi không cần cài thêm.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

V1 = "https://pages.fm/api/public_api/v1"
V2 = "https://pages.fm/api/public_api/v2"
TIMEOUT = 15


class PancakeError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class PancakeClient:
    def __init__(self, page_id, page_access_token):
        self.page_id = str(page_id)
        self.token = page_access_token

    def _request(self, method, url, payload=None, params=None):
        p = dict(params or {})
        p["page_access_token"] = self.token
        full_url = url + "?" + urllib.parse.urlencode(p)
        data = json.dumps(payload).encode() if payload is not None else None
        last_exc = None
        for attempt in range(3):
            req = urllib.request.Request(full_url, data=data, method=method)
            req.add_header("User-Agent", "pancake-auto-care/1.0")
            if data is not None:
                req.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                    body = resp.read().decode(errors="replace")
                    status = resp.status
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="replace")
                status = e.code
            except Exception as e:  # lỗi mạng
                last_exc = e
                time.sleep(1 * (attempt + 1))
                continue
            if status == 429 or status >= 500:
                last_exc = PancakeError(f"HTTP {status}", status)
                time.sleep(2 * (attempt + 1))
                continue
            if status != 200:
                raise PancakeError(f"HTTP {status}: {body[:300]}", status)
            try:
                result = json.loads(body)
            except ValueError:
                raise PancakeError(f"Phản hồi không phải JSON: {body[:300]}")
            if method == "POST" and isinstance(result, dict) and result.get("success") is False:
                raise PancakeError(
                    "Pancake trả success=false: "
                    + str(result.get("message_code") or result.get("message") or result)
                )
            return result
        raise PancakeError(f"Không gọi được Pancake API sau 3 lần thử: {last_exc}")

    def test_connection(self):
        """Chỉ đọc: lấy danh sách hội thoại để xác nhận Page ID + token đúng."""
        data = self.list_conversations()
        convs = data.get("conversations", []) if isinstance(data, dict) else []
        return {"ok": True, "conversation_count": len(convs)}

    def list_tags(self):
        return self._request("GET", f"{BASE_V1}/pages/{self.page_id}/tags")

    def list_conversations(self, last_conversation_id=None):
        params = {}
        if last_conversation_id:
            params["last_conversation_id"] = last_conversation_id
        return self._request("GET", f"{V2}/pages/{self.page_id}/conversations", params=params)

    def get_messages(self, conversation_id, current_count=None):
        params = {}
        if current_count is not None:
            params["current_count"] = current_count
        return self._request(
            "GET",
            f"{V1}/pages/{self.page_id}/conversations/{conversation_id}/messages",
            params=params,
        )

    def upload_content(self, filename, data_bytes, content_type="image/jpeg"):
        import uuid as _uuid
        boundary = "----pac" + _uuid.uuid4().hex
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode() + data_bytes + f"\r\n--{boundary}--\r\n".encode()
        url = f"{V1}/pages/{self.page_id}/upload_contents?page_access_token={self.token}"
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        req.add_header("User-Agent", "pancake-auto-care/1.0")
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            result = json.loads(resp.read().decode(errors="replace"))
        if not result.get("id"):
            raise PancakeError("Tải ảnh lên Pancake thất bại: " + str(result)[:300])
        return result["id"]

    def send_inbox_image(self, conversation_id, content_id):
        payload = {"action": "reply_inbox", "content_ids": [content_id]}
        return self._request(
            "POST",
            f"{V1}/pages/{self.page_id}/conversations/{conversation_id}/messages",
            payload=payload,
        )

    def send_inbox_message(self, conversation_id, text):
        payload = {"action": "reply_inbox", "message": text}
        return self._request(
            "POST",
            f"{V1}/pages/{self.page_id}/conversations/{conversation_id}/messages",
            payload=payload,
        )
