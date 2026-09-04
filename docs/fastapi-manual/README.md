# FastAPI Course Manual — bản Voxel

Tài liệu hướng dẫn FastAPI **26 chương + 4 phụ lục**, dựng theo cấu trúc quyển *Nest.js Course
Manual* (Haider Malik) nhưng viết lại toàn bộ cho **Python / FastAPI**, dùng chính domain của dự
án **Voxel** (cửa hàng bán model 3D) làm ví dụ xuyên suốt.

Mười tám chương đầu bám sát bộ chương của sách gốc. Tám chương sau là phần sách gốc không có,
thêm vào vì Voxel cần và vì mục tiêu nghề nghiệp của người đọc là **AI Engineer**: chạy nền,
email, CI, ba chương về tích hợp AI, rồi OAuth2 scopes và webhook thanh toán.

[Phụ lục D](D-tinh-nang-fastapi-con-lai.md) đối chiếu **toàn bộ 31 mục** trong
[Advanced User Guide](https://fastapi.tiangolo.com/advanced/) của FastAPI với chương tương ứng
trong sách — không mục nào bị bỏ.

Biên soạn ngày **04/09/2026**. Mọi phiên bản thư viện trong sách đều tra trực tiếp từ PyPI vào
ngày này — xem [bảng phiên bản](#phiên-bản-đã-kiểm-chứng-04092026).

---

## Đọc cái này trước

**Sách này chứa đáp án cho bước 5–16 trong lộ trình học của bạn.**

Nhịp làm việc đã thống nhất trong [CLAUDE.md](../../CLAUDE.md) là *Hà tự gõ toàn bộ code, Claude
chỉ ra đề*. Bạn đã chọn dùng domain Voxel cho tài liệu này, nên nó có sẵn code `User`, `Asset`,
`Order`… — đúng những thứ bước 5 trở đi yêu cầu bạn tự nghĩ ra.

Đề nghị cách dùng để không tự phá nhịp học:

| Tình huống | Nên làm |
|---|---|
| Đang làm bước N | **Đừng mở chương tương ứng.** Làm xong rồi mới đọc để đối chiếu. |
| Bí > 30 phút | Đọc phần *Cơ chế* của chương, không kéo xuống phần code. |
| Đã làm xong bước N | Đọc cả chương, so với code mình viết, ghi khác biệt vào `LEARNING.md`. |
| Gặp lỗi lạ | Vào thẳng [Phụ lục C](C-tra-loi-theo-thong-bao.md) — tra theo thông báo lỗi. |
| Cần một tính năng FastAPI cụ thể | [Phụ lục D](D-tinh-nang-fastapi-con-lai.md) — cú pháp tối thiểu + bẫy. |
| Muốn tra nhanh cú pháp | Dùng [Phụ lục A](A-nestjs-sang-fastapi.md) — bảng đối chiếu, gần như không có code. |

Chương tương ứng với bước học được đánh dấu 🔒 trong mục lục. Chương 19–26 nằm ngoài lộ trình
16 bước nên đọc lúc nào cũng được.

---

## Sách này khác gì tài liệu chính thức của FastAPI

Tài liệu chính thức dạy **từng tính năng một**, mỗi trang một ví dụ độc lập, không có dự án
thật. Sách này đi theo **một dự án duy nhất từ rỗng tới deploy**, nên trả lời được những câu
tài liệu chính thức không đụng tới:

- File nào chịu trách nhiệm gì khi dự án có 6 domain thay vì 1 file `main.py`?
- `Depends` nên đặt ở tầng nào — router, service, hay cả hai?
- Vì sao test pass nhưng production vỡ?
- Cái gì trong NestJS *không có* tương đương ở FastAPI, và bù bằng cách nào?
- Gọi LLM từ backend khác gì gọi một REST API bình thường?

Mỗi chương kết thúc bằng phần **Kiểm chứng** — lệnh chạy thật để biết mình làm đúng, không
phải đọc code rồi đoán.

---

## Domain Voxel dùng xuyên suốt

```
User ──1:1── Profile
 │
 ├──1:N── Asset (model 3D)         Asset ──N:N── Category
 │           │
 │           ├──1:N── Review
 │           └──1:1── AiSuggestion + embedding (ch. 22–23)
 │
 ├──1:N── Collection ──N:N── Asset
 ├──1:N── Order ──1:N── OrderItem ──N:1── Asset
 ├──1:N── ApiKey            (ch. 7)
 └──1:N── OneTimeToken      (ch. 20)
```

| Bảng | Vai trò | Tương ứng trong sách Nest gốc |
|---|---|---|
| `User` | Tài khoản, có `role`: `buyer` / `seller` / `admin` | `User` |
| `Profile` | Hồ sơ công khai của user (1:1) | `Artist` |
| `Asset` | Model 3D bán trên sàn — thực thể trung tâm | `Song` |
| `Category` | Phân loại model (N:N với `Asset`) | `Artist` (N:N) |
| `Collection` | Bộ sưu tập do user tạo | `Playlist` |
| `Order`, `OrderItem` | Đơn mua | *(sách gốc không có)* |
| `Review` | Đánh giá model | *(sách gốc không có)* |
| `ApiKey`, `OneTimeToken` | Xác thực máy-với-máy, khôi phục tài khoản | *(không có)* |
| `AiCall`, `SuggestionFeedback` | Nhật ký chi phí và phản hồi cho tính năng AI | *(không có)* |

---

## Mục lục

### Phần I — Nền tảng

| # | Chương | Nội dung chính |
|---|---|---|
| 1 | [Bắt đầu với FastAPI](01-bat-dau-voi-fastapi.md) | FastAPI giải quyết vấn đề gì, `uv`, cấu trúc thư mục theo domain, `fastapi dev` |
| 2 | [Xây REST API](02-xay-rest-api.md) 🔒 | `APIRouter`, Pydantic schema, service, path/query/body, `response_model` |
| 3 | [Middleware, Exception & Validation](03-middleware-exception-validation.md) | Middleware ASGI, `exception_handler`, Pydantic thay cho Pipes, rate limit, security header |
| 4 | [Dependency Injection](04-dependency-injection.md) | `Depends`, dependency có `yield`, scope, `dependency_overrides` |

### Phần II — Cơ sở dữ liệu

| # | Chương | Nội dung chính |
|---|---|---|
| 5 | [SQLAlchemy 2.0 + PostgreSQL](05-sqlalchemy-postgres.md) 🔒 | Engine, session, `Mapped`, CRUD, repository, phân trang, sắp xếp |
| 6 | [Quan hệ giữa các bảng](06-quan-he-relations.md) 🔒 | 1:1, 1:N, N:N, `back_populates`, N+1 và `selectinload` |
| 7 | [Authentication](07-authentication.md) 🔒 | Băm mật khẩu, JWT, phân quyền theo role, 2FA (TOTP), API key |
| 8 | [Migrations & Seeding](08-migrations-seeding.md) 🔒 | Alembic autogenerate, migration rỗng, dữ liệu mẫu |
| 9 | [Configuration](09-configuration.md) | `pydantic-settings`, nhiều môi trường, validate biến môi trường |
| 10 | [Tài liệu API với OpenAPI](10-openapi-swagger.md) | `/docs`, tags, examples, security scheme, tuỳ biến schema |

### Phần III — Ngoài Postgres

| # | Chương | Nội dung chính |
|---|---|---|
| 11 | [MongoDB với Beanie](11-mongodb-beanie.md) | Beanie 2.x + `AsyncMongoClient`, document, quan hệ `Link` |
| 12 | [Deploy](12-deploy.md) | Dockerfile nhiều tầng, `fastapi run`, workers, migration lúc deploy |
| 13 | [Testing](13-testing.md) 🔒 | pytest, fixture, DB test, mock, E2E, **mutation testing** |
| 14 | [WebSocket](14-websocket.md) | `WebSocket`, connection manager, xác thực, broadcast |

### Phần IV — GraphQL & ORM khác

| # | Chương | Nội dung chính |
|---|---|---|
| 15 | [GraphQL với Strawberry](15-graphql-strawberry.md) | Schema bằng type hint, query, mutation, `GraphQLRouter` |
| 16 | [Xác thực GraphQL](16-graphql-authentication.md) | `context_getter`, permission class, subscription |
| 17 | [GraphQL nâng cao](17-graphql-nang-cao.md) | DataLoader, cache, gọi API ngoài, test GraphQL |
| 18 | [SQLModel](18-sqlmodel.md) | Thay cho chương Prisma — vì sao Prisma Python đã chết |

### Phần V — Hạ tầng & chất lượng

| # | Chương | Nội dung chính |
|---|---|---|
| 19 | [Chạy nền với Celery](19-chay-nen-celery.md) | Hàng đợi, retry, task bất biến, Beat, Windows và pool |
| 20 | [Email & khôi phục tài khoản](20-email-khoi-phuc-tai-khoan.md) | Token dùng một lần, xác minh email, quên mật khẩu, `token_version` |
| 21 | [Kiểm tra kiểu tĩnh & CI](21-kiem-tra-kieu-va-ci.md) | mypy, GitHub Actions, `alembic check`, pre-commit |

### Phần VI — AI

| # | Chương | Nội dung chính |
|---|---|---|
| 22 | [Tích hợp Claude vào FastAPI](22-tich-hop-llm.md) | SDK `anthropic`, structured output, streaming SSE, cache, chi phí, prompt injection |
| 23 | [Tìm kiếm ngữ nghĩa với pgvector](23-tim-kiem-ngu-nghia-pgvector.md) | Embedding, HNSW, tìm kiếm kết hợp, đo recall |
| 24 | [Eval cho tính năng LLM](24-eval-tinh-nang-llm.md) | Ba tầng kiểm thử, bộ mẫu vàng, LLM-as-judge, eval trong CI |

### Phần VII — Phân quyền & tích hợp ngoài

| # | Chương | Nội dung chính |
|---|---|---|
| 25 | [OAuth2 scopes](25-oauth2-scopes.md) | `Security()`, `SecurityScopes`, cắt scope theo role, scope cho API key |
| 26 | [Nhận webhook thanh toán](26-webhook-thanh-toan.md) | Chữ ký HMAC trên byte thô, chống phát lại, bất biến theo id sự kiện, máy trạng thái |

### Phụ lục

| # | Nội dung |
|---|---|
| A | [NestJS → FastAPI: bảng đối chiếu](A-nestjs-sang-fastapi.md) — tra nhanh, ít code |
| B | [Upload file & MinIO](B-upload-file-minio.md) — phần Voxel cần mà sách Nest không có |
| C | [Tra lỗi theo thông báo](C-tra-loi-theo-thong-bao.md) — thông báo lỗi → cơ chế → chương |
| D | [Các tính năng FastAPI còn lại](D-tinh-nang-fastapi-con-lai.md) — cookie, response class, `openapi_extra`, webhooks/callbacks, Basic Auth, templates, dataclasses… + đối chiếu đủ 31 mục Advanced Guide |

---

## Phiên bản đã kiểm chứng (04/09/2026)

Tra trực tiếp từ PyPI JSON API. Code trong sách viết theo đúng các phiên bản này.

| Gói | Phiên bản | Phát hành | Ghi chú |
|---|---|---|---|
| `fastapi` | 0.141.1 | 2026-07-29 | |
| `pydantic` | 2.13.5 | 2026-08-28 | |
| `pydantic-settings` | 2.15.0 | 2026-08-07 | |
| `sqlalchemy` | 2.0.52 | 2026-08-11 | 2.1.0rc1 đã ra, chưa dùng |
| `alembic` | 1.19.1 | 2026-08-08 | |
| `psycopg` | 3.3.5 | 2026-08-31 | dùng `postgresql+psycopg://` |
| `uvicorn` | 0.52.4 | 2026-08-19 | |
| `pytest` | 9.1.1 | 2026-06-19 | |
| `httpx` | 0.28.1 | 2024-12-06 | |
| `pwdlib` | 0.3.1 | 2026-08-12 | thay `passlib` (chết từ 2020) |
| `pyjwt` | 2.13.0 | 2026-05-21 | tài liệu FastAPI đã bỏ `python-jose` |
| `pyotp` | 2.10.0 | 2026-06-14 | 2FA |
| `beanie` | 2.2.0 | 2026-08-07 | đã bỏ `motor`, dùng `pymongo>=4.11` |
| `strawberry-graphql` | 0.327.2 | 2026-09-03 | |
| `sqlmodel` | 0.0.42 | 2026-08-28 | vẫn 0.0.x sau 5 năm |
| `fastapi-pagination` | 0.15.16 | 2026-07-28 | |
| `ruff` | 0.16.6 | 2026-09-03 | |
| `celery` | 5.6.3 | 2026-03-26 | ch. 19 |
| `redis` | 8.1.0 | 2026-07-30 | broker + rate limit dùng chung |
| `slowapi` | 0.1.10 | 2026-06-13 | ch. 3 |
| `jinja2` | 3.1.6 | 2025-03-05 | mẫu email, ch. 20 |
| `mypy` | 2.3.1 | 2026-08-15 | đã lên 2.x |
| `anthropic` | 1.3.0 | 2026-09-01 | 1.x dựng trên `httpx2`, không phải `httpx` |
| `pgvector` | 0.5.0 | 2026-07-06 | ch. 23 |
| `fastembed` | 0.8.0 | 2026-03-23 | nhúng văn bản tại chỗ |
| `time-machine` | 3.5.0 | 2026-08-25 | test thời gian |
| `prisma` | 0.15.0 | **2024-08-16** | ⚠️ hai năm không phát hành — đã ngừng phát triển |

Hai action của GitHub dùng trong chương 21: `astral-sh/setup-uv@v10`, `actions/checkout@v7`.

Model Claude dùng trong chương 22–24: **`claude-opus-5`**. Lưu ý `budget_tokens`, `temperature`,
`top_p`, `top_k` **đã bị gỡ bỏ** trên model này — gửi lên là lỗi 400. Điều chỉnh bằng
`output_config={"effort": ...}`.

---

## Quy ước trong sách

| Ký hiệu | Nghĩa |
|---|---|
| 🔒 | Chương trùng với bước học đang làm dở — cân nhắc trước khi mở |
| **Cơ chế** | Giải thích *vì sao* chạy được, không chỉ *chạy thế nào* |
| **Kiểm chứng** | Lệnh chạy thật để xác nhận, không đọc code rồi đoán |
| **Bẫy** | Lỗi thật đã gặp, kèm thông báo lỗi nguyên văn |
| **So với NestJS** | Ánh xạ khái niệm cho người từ Nest sang |

Mọi lệnh đều chạy ở thư mục gốc dự án, giả định đã có `uv` và Docker.

```bash
uv sync                                    # dựng môi trường
docker compose up -d                       # Postgres :5433 · MinIO :9000 · Redis :6380
uv run alembic upgrade head                # áp migration
uv run fastapi dev src/main.py             # :8000, mở /docs
uv run celery -A src.worker.celery_app worker --loglevel=info   # worker (ch. 19)
uv run pytest                              # test (bỏ qua nhóm -m llm)
uv run mypy src                            # kiểm tra kiểu (ch. 21)
uv run ruff check --fix                    # lint
```
