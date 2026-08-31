# CLAUDE.md

Hướng dẫn cho Claude Code khi làm việc trong repo này.

## Đây là gì

**Voxel** — API cửa hàng bán model 3D, viết bằng FastAPI. Đây là **dự án học**, không phải sản
phẩm. Người viết là Lê Ngọc Hà, xuất thân frontend (React/NestJS) đang chuyển sang AI Engineer.
Mục tiêu của dự án là học **cách tổ chức một dự án backend Python** — thứ NestJS ép sẵn còn
FastAPI thì không ép gì cả.

Cấu trúc theo **domain (mức 3)**: mỗi domain là một package tự chứa với `router.py`,
`schemas.py`, `models.py`, `service.py`, `dependencies.py`, `exceptions.py`. Hạ tầng dùng chung
nằm ở gốc `src/`.

Lộ trình 16 bước / 6 giai đoạn:
https://claude.ai/code/artifact/25c2c889-84b5-47cd-b9b0-6ea3a8675ddb

## Cách làm việc — đọc kỹ phần này

Nhịp đã được thống nhất và đang hiệu quả. **Đừng viết code hộ.**

1. **Ra đề một bước một lần**, kèm tiêu chí "xong khi nào" đo được. Không dump cả lộ trình.
2. **Hà tự gõ toàn bộ code.** Mô tả *việc cần làm* và *file nào chịu trách nhiệm gì*. Chỉ đưa
   code sẵn ở chỗ không có giá trị học: cú pháp CLI, một dòng `command:` của Docker image.
3. **Hà báo xong → chạy thật để kiểm chứng, đừng chỉ đọc code.** Import thử, `docker compose
   ps`, `uv sync --dry-run`, chạy pytest với biến môi trường sai. Đã nhiều lần suy luận suông
   dẫn tới kết luận sai — cả về phía Claude.
4. **Chỉ lỗi kèm cơ chế**, không chỉ kèm cách sửa. Vì sao TOML nuốt mất `dependencies`, vì sao
   dòng ở cấp module chạy lúc import — đó mới là thứ chuyển giao được.
5. **Ghi nhận cả chỗ làm đúng**, nhất là khi Hà nghĩ ra giải pháp tốt hơn đề xuất ban đầu.
6. **Sau mỗi bước, cập nhật `LEARNING.md`** — mục I là bảng nhật ký để thêm dòng, mục A–H là
   nơi thêm cơ chế mới.

Ưu tiên của Hà: **eval/test hơn tốc độ ship**. Một test không thể fail thì tệ hơn không có
test — dùng mutation testing (xoá tạm một dòng, xem test có đỏ không) để kiểm chứng.

## Tiến độ

Bước 1–4 xong (khung app, Docker, DB + Alembic, bộ khung test).
Đang ở **bước 5**: bảng `User` + migration đầu tiên có nội dung.

Trước khi tiếp tục, hỏi Hà đang ở đâu — file này có thể đã cũ.

## Stack đã chốt — đừng đề xuất lại

Chốt sẵn để Hà không phải phân vân giữa lúc đang học. Mỗi lựa chọn đều có lý do:

| Hạng mục | Chọn | Vì sao |
|---|---|---|
| Quản lý gói | `uv` | Nhanh, quản lý luôn bản Python |
| Python | 3.14 (ghim ở `.python-version`) | |
| ORM | SQLAlchemy 2.0 **bản đồng bộ** | Async cấm lazy loading; `MissingGreenlet` là lỗi không nói gì về nguyên nhân thật, quá khó với người mới. Route khai báo `def`, FastAPI tự đẩy sang threadpool. |
| Driver | `psycopg[binary]`, URL `postgresql+psycopg://` | `psycopg2-binary` chưa có wheel cho 3.14 |
| CSDL | PostgreSQL 17 qua Docker, cổng **5433** | Tránh đụng Postgres cài sẵn trên máy |
| Lưu file | MinIO qua Docker | Y hệt S3, chạy local, miễn phí |
| Migration | Alembic | |
| Cấu hình | `pydantic-settings` | |
| Băm mật khẩu | `pwdlib[argon2]` | **Không dùng `passlib`** — ngừng phát triển từ 2020, vỡ với bcrypt ≥ 4.1. FastAPI đã đổi tài liệu sang pwdlib. |
| Test | `pytest` + `TestClient` | Đã cân nhắc `AsyncClient` + `ASGITransport` rồi bỏ: toàn bộ code là đồng bộ, viết `async def test_` không đổi lấy được gì. Cảnh báo `httpx2` của starlette là warning, không phải lỗi. |
| Lint | `ruff` | |

## Lệnh

```bash
uv sync                                    # dựng môi trường từ uv.lock
docker compose up -d                       # Postgres :5433 + MinIO :9000/:9001
uv run alembic upgrade head                # áp migration
uv run uvicorn src.main:app --reload       # :8000, mở /docs
uv run pytest                              # test
uv run ruff check --fix                    # lint
```

## Trước khi commit — bắt buộc chạy đủ

```bash
uv run pytest              # xanh
uv run ruff check          # sạch
uv sync --dry-run          # phải là "Would make no changes"
docker compose ps          # cả hai container (healthy)
```

Và **mở `/docs` bấm thử ít nhất một endpoint**. Bước 1 từng commit với message "khung dự án
chạy được" trong khi app không khởi động nổi — chỉ cần mở `/docs` một lần là thấy.

## Bẫy riêng của repo này

Chi tiết đầy đủ trong [LEARNING.md](LEARNING.md) — 13 lỗi đã gặp, kèm cơ chế và lệnh chẩn đoán.
Bốn cái hay tái phát nhất:

- **`src/__init__.py` phải để rỗng.** Re-export ở đó khiến mọi import kéo theo SQLAlchemy và
  tạo engine. Re-export trong `src/<domain>/__init__.py` thì tốt — khác nhau ở phạm vi.
- **Import model vì tác dụng phụ cần `# noqa: F401`.** Không có nó, `ruff --fix` xoá dòng
  import, `Base.metadata` rỗng, và Alembic sinh migration **rỗng mà không báo lỗi**.
- **Section `[tool.*]` trong `pyproject.toml` luôn thêm vào cuối file.** Chèn vào giữa
  `[project]` sẽ nuốt mất `dependencies` — TOML không có dấu đóng bảng.
- **Sửa `docker-compose.yml` không tác động tới container đang chạy.** Phải `docker compose
  up -d` để tạo lại. Dùng `docker compose config` để soát khối nào thuộc service nào.

## Ngôn ngữ

Trao đổi và viết chú thích bằng **tiếng Việt**. Tên biến, hàm, bảng bằng tiếng Anh.
