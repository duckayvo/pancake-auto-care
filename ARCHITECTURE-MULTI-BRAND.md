# PANCAKE AUTO CARE — Multi-Brand AI Sales & Customer Care Platform
## Phase 1: Repository Audit, Gap Analysis, Architecture, Roadmap
Ngày lập: 22/12/2026 · Phiên bản hiện tại: 3.9.5 · Kiểm thử hiện tại: 40/40 đạt

---

## 1. Hiện trạng hệ thống (đã kiểm tra code thật)

### 1.1 Stack hiện tại
| Lớp | Công nghệ | Ghi chú |
|---|---|---|
| Desktop app | Tauri 2 (Rust) + Python 3.12 nhúng | Cài đặt Windows NSIS, cửa sổ riêng, khay hệ thống |
| Backend desktop | Python stdlib (http.server) + SQLite | Không cần cài thêm, chạy localhost |
| Backend server | FastAPI + SQLAlchemy (`backend/`) | PostgreSQL qua Docker, Celery/Redis tuỳ chọn |
| Frontend | SPA HTML/CSS/JS thuần (`static/`) | Tiếng Việt mặc định, EN toggle, giao diện sáng/tối |
| Cập nhật | GitHub raw file-list + SHA-256 | Bắt buộc tự động từ 3.2.0 |
| Bản quyền | RSA-2048 offline, Basic/Pro, dùng thử 5 ngày | Kích hoạt bằng mã ký số |

### 1.2 Chức năng đang chạy thật
- Kết nối nhiều Fanpage qua Pancake Inbox API chính thức (pages.fm), token mã hoá, kiểm tra kết nối thật.
- Đồng bộ 30 giây: hội thoại, toàn bộ lịch sử tin nhắn (kèm ảnh), thẻ hội thoại (đúng tên), SĐT, nhân viên phụ trách, ghi chú, sinh nhật, đơn hàng gần nhất + địa chỉ.
- Chăm sóc tự động: chiến dịch theo khoảng thời gian khách nhắn, bao gồm/loại trừ thẻ, mẫu tin kèm ảnh, xưng hô theo giới tính + tên, icon luân phiên, giãn nhịp gửi (tối đa 5 tin/vòng, cách nhau 7 giây), chống gửi trùng bằng idempotency key.
- Tự động trả lời khách mới nhắn theo kiến thức chủ Page cung cấp; khiếu nại/hoàn tiền chuyển người thật; nhân viên trả lời thì AI nhường.
- Chi tiết khách hàng 3 nhóm: đã mua (SĐT, địa chỉ, đơn, tiền) / chưa mua có SĐT / chưa mua cần chăm sóc.
- Tài khoản tự đăng ký chờ duyệt, 19 quyền theo tính năng, khoá/mở, đặt lại mật khẩu.
- Dashboard + báo cáo lọc ngày (giờ Việt Nam), tiến độ chiến dịch, xuất CSV.
- Dry-run mặc định bật; lịch sử gửi ghi rõ thành công/thất bại/dry-run.

### 1.3 Giới hạn đã xác minh (không suy đoán)
- Gửi tin qua API bị Meta kiểm soát: ngoài cửa sổ 24 giờ có thể bị chặn dù nhắn tay trên Pancake vẫn được (anh đã gặp thực tế 22/12). App hiện để cửa sổ không giới hạn theo yêu cầu của anh, có cảnh báo rủi ro.
- Webhook Pancake cần Pancake Support cấp + HTTPS công khai; chưa có chữ ký webhook trong tài liệu chính thức, app dùng secret tự cấu hình.
- Pancake Inbox API không có endpoint tạo đơn hàng; tạo đơn cần Pancake POS hoặc hệ thống khác (chưa kết nối).
- Chưa kiểm chứng: gửi tin thật thành công trên Page thật, webhook thật, chạy trên VPS.

## 2. Phân tích khoảng trống so với bản đặc tả Multi-Brand

| Hạng mục đặc tả | Hiện trạng | Khoảng trống |
|---|---|---|
| Tổ chức / thương hiệu / cách ly dữ liệu | Chưa có; dữ liệu theo Page | Cần bảng organizations, brands, gán Page→brand→catalog→knowledge |
| Hybrid AI 3 chế độ | Có tự động trả lời + chuyển người thật | Thiếu Human Review (duyệt trước khi gửi), takeover/release chính thức, bật/tắt AI theo hội thoại |
| Intent / sentiment / stage | Nhận diện ý định cơ bản (giá, ship, cách dùng) | Cần bộ phân loại đủ 20 intent, sentiment, stage bán hàng |
| Knowledge base RAG | 1 ô kiến thức dạng text | Cần upload PDF/DOCX/XLSX/CSV, chunking, embedding, trích nguồn |
| Product center | Chưa có | Cần catalog sản phẩm, biến thể, giá 3 cấp, import Excel/CSV |
| AI sales consultant | Chưa có | Hỏi nhu cầu, gợi ý, so sánh, xử lý từ chối |
| Order assistant | Chỉ đọc đơn từ Pancake | Thu thập thông tin, tóm tắt, xác nhận, tạo đơn nháp; tạo đơn thật chờ POS API |
| Flow builder | Chiến dịch chăm sóc cố định | Rule editor theo trigger/intent/điều kiện |
| Campaign manager | Có chiến dịch chăm sóc | Thiếu ước lượng người nhận, gửi thử, duyệt |
| AI Lab | Chưa có | Môi trường test, bộ đánh giá |
| Analytics nâng cao | Dashboard/báo cáo cơ bản | Chi phí AI, thời gian phản hồi, hiệu suất nhân viên |
| Thông báo | Trung tâm thông báo trong app | Thêm cảnh báo lead nóng, khiếu nại, lỗi API |
| Bảo mật SaaS | RBAC 19 quyền, token mã hoá | Tenant isolation, audit đầy đủ, rate limit, backup/restore |
| Hạ tầng SaaS | Desktop + backend FastAPI sẵn | Cần VPS + PostgreSQL + Redis + HTTPS để chạy 24/7 đa người dùng |

## 3. Kiến trúc đề xuất (giữ nền hiện tại, mở rộng dần)

Quyết định quan trọng: **không viết lại từ đầu**. Desktop app hiện tại là kênh phân phối và kiểm thử thật; backend FastAPI + PostgreSQL đã có sẵn là nền SaaS. Lộ trình nâng cấp tại chỗ:

```
Khách hàng ⇄ Facebook ⇄ Pancake Inbox ⇄ [PancakeInboxAdapter]
                                              │
                              Webhook / Polling 30s (hiện tại)
                                              │
                        ┌─────────────────────┴─────────────────────┐
                        │        AI Decision Engine (mới)           │
                        │  intent · sentiment · stage · mode        │
                        │  AUTO_REPLY / DRAFT / ESCALATE / STOP     │
                        └──────┬──────────────┬──────────────┬──────┘
                        Knowledge RAG    Product Center   Order Draft
                        (theo brand)     (theo brand)     (xác nhận khách)
                                              │
                        PostgreSQL (tenant/brand/page scoped) + Redis queue
                                              │
                        Desktop app (hiện tại) ⇄ Web SaaS (VPS, HTTPS)
```

Nguyên tắc bất biến giữ nguyên: API chính thức, không bịa giá/tồn kho/đơn, không gửi khi nhân viên đã tiếp quản, token chỉ ở backend, dry-run trước khi gửi thật, cách ly brand tuyệt đối.

## 4. Lộ trình 9 giai đoạn (theo đặc tả, điều chỉnh theo nền sẵn có)

1. **Audit & Architecture** — tài liệu này. Chờ anh duyệt.
2. **Core Backend & Database** — organizations/brands/fanpages/roles trên FastAPI+PostgreSQL sẵn có, migration, audit log, cách ly tenant.
3. **Pancake Integration** — chuẩn hoá adapter, capability registry, webhook khi có HTTPS, kiểm chứng gửi thật.
4. **Product Center & Knowledge Base** — catalog, import Excel/CSV, upload tài liệu, RAG trích nguồn theo brand.
5. **AI Assistant** — intent/sentiment/stage, decision engine, Human Review, takeover/release.
6. **Sales & Order Assistant** — tư vấn bán hàng, thu thập đơn, tóm tắt + xác nhận, đơn nháp; tạo đơn thật khi có POS API.
7. **Auto Care & Campaigns** — nâng cấp chăm sóc hiện tại lên rule engine, campaign có duyệt/gửi thử.
8. **Analytics & AI Lab** — chi phí AI, hiệu suất, môi trường test + bộ đánh giá.
9. **Security & Production** — rà soát bảo mật, backup/restore, triển khai VPS, nghiệm thu cuối.

Mỗi giai đoạn bàn giao: code, migration, kiểm thử tự động có báo cáo đạt/không đạt, danh sách xong/chưa xong/bị chặn, hướng dẫn triển khai. Không giai đoạn nào tuyên bố production-ready khi chưa kiểm chứng thật.

## 5. Điều kiện tiên quyết ngoài code
- VPS + tên miền HTTPS (webhook, chạy 24/7, nhiều nhân viên dùng chung): ước tính 100–250 nghìn/tháng + tên miền 250–350 nghìn/năm.
- Kiến thức và catalog thật của từng thương hiệu (giá, chính sách) do anh cung cấp; AI không tự bịa.
- Tạo đơn thật: cần Pancake POS hoặc hệ thống đơn hàng có API chính thức.
- Khoá API AI ngoài (nếu dùng): nhập trong cấu hình bảo mật, không gửi qua chat.

## 6. Kết quả triển khai Phase 2–9 trên desktop app (22/12/2026)
- Phase 2 (4.0.0): Quản lý thương hiệu, gán Fanpage, cách ly kiến thức AI theo brand.
- Phase 3 (4.1.0): Hồ sơ năng lực kết nối Pancake từng Page, chỉ đánh dấu khi kiểm chứng thật.
- Phase 4 (4.2.0): Trung tâm sản phẩm theo thương hiệu, AI báo giá đúng catalog.
- Phase 5 (4.3.0): Phân loại ý định, chế độ duyệt nháp trước khi gửi, chuyển người thật.
- Phase 6 (4.4.0): Trợ lý chốt đơn, đơn nháp chờ nhân viên xác nhận, không bịa mã đơn.
- Phase 7 (4.5.0): Giờ yên lặng, giới hạn gửi mỗi Page mỗi ngày.
- Phase 8 (4.6.0): AI Lab thử nghiệm không gửi khách thật.
- Phase 9 (4.7.0): Sao lưu dữ liệu một chạm, checklist production dưới đây.

## 7. Production readiness checklist
Đã sẵn sàng trên desktop: kết nối Pancake thật, đồng bộ toàn bộ tin nhắn kèm ảnh,
thương hiệu + catalog + kiến thức cách ly, AI trả lời/duyệt nháp/chuyển người thật,
đơn nháp, chăm sóc tự động có giờ yên lặng và giới hạn gửi, báo cáo, AI Lab,
sao lưu, phân quyền nhân viên, cập nhật bắt buộc tự động, bản quyền Basic/Pro.

Chưa kiểm chứng, cần làm trước khi bán rộng:
1. Gửi tin thật thành công trên Page thật trong và ngoài cửa sổ 24 giờ.
2. Webhook Pancake (cần VPS + HTTPS + Pancake Support).
3. Bản server đa người dùng trên VPS + PostgreSQL + Redis.
4. Kho kiến thức tài liệu PDF/Excel + RAG trích nguồn.
5. Tạo đơn thật qua Pancake POS API.
6. Ký số bộ cài Windows để hết cảnh báo SmartScreen.
