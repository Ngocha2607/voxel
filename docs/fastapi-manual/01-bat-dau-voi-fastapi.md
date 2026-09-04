# Chương 1 — Bắt đầu với FastAPI

> **Mục tiêu:** hiểu FastAPI giải quyết vấn đề gì, dựng được dự án Voxel chạy trên `:8000`, và
> biết vì sao thư mục lại chia như vậy.

---

## 1.1 FastAPI là gì

FastAPI là web framework Python để xây API, dựng trên hai thư viện có sẵn:

- **Starlette** — lo phần ASGI: định tuyến, middleware, WebSocket, background task.
- **Pydantic** — lo phần dữ liệu: validate, ép kiểu, sinh JSON Schema.

FastAPI **không tự viết lại** hai thứ đó. Nó dán chúng lại với nhau qua một ý tưởng duy nhất:
*đọc type hint của hàm để suy ra mọi thứ còn lại*.

```python
@app.get("/assets/{asset_id}")
def read_asset(asset_id: int, q: str | None = None) -> AssetRead:
    ...
```

Từ đúng chữ ký hàm này, FastAPI suy ra:

| Suy ra được | Từ đâu |
|---|---|
| `asset_id` lấy từ path, phải ép sang `int` | tên trùng `{asset_id}` trong path + annotation `int` |
| `q` lấy từ query string, không bắt buộc | không trùng path + có giá trị mặc định |
| Trả về JSON theo hình dạng `AssetRead` | annotation ở `->` |
| Tài liệu OpenAPI đầy đủ ở `/docs` | cả ba thứ trên |
| Lỗi 422 nếu `asset_id` không phải số | Pydantic |

Không decorator mô tả kiểu, không file schema riêng, không codegen. Đó là toàn bộ luận điểm
của framework.

### So với NestJS

Nest cũng đọc metadata, nhưng bằng **decorator** và `reflect-metadata`, vì TypeScript xoá sạch
kiểu lúc compile:

```typescript
// NestJS — kiểu bị xoá lúc runtime, phải mô tả lại bằng decorator
@Get(':id')
findOne(@Param('id', ParseIntPipe) id: number, @Query('q') q?: string) {}
```

```python
# FastAPI — kiểu còn nguyên lúc runtime, không cần mô tả lại
@router.get("/{id}")
def find_one(id: int, q: str | None = None): ...
```

Đây không phải chuyện framework nào hay hơn, mà là hệ quả của ngôn ngữ: annotation trong Python
là **object thật, tồn tại lúc chạy**, truy cập được qua `typing.get_type_hints()`. TypeScript
thì không có gì lúc chạy, nên Nest buộc phải sinh metadata bằng decorator.

---

## 1.2 FastAPI giải quyết vấn đề gì

Trước FastAPI, viết API Python bằng Flask/Django REST nghĩa là mô tả **cùng một thứ ba lần**:

1. Định nghĩa serializer / marshmallow schema để validate input.
2. Viết type hint (nếu có) cho IDE.
3. Viết docstring hoặc file OpenAPI YAML cho tài liệu.

Ba nguồn này lệch nhau ngay tuần thứ hai. FastAPI gộp cả ba về **một** nguồn duy nhất là chữ ký
hàm. Sửa một chỗ, ba thứ cùng đổi.

Thứ hai: **async không phải trả giá bằng đau đớn**. Route khai báo `def` chạy trên threadpool,
`async def` chạy trên event loop. Cùng một framework, tự chọn từng route một.

### Điều FastAPI *không* giải quyết

Đây là phần quan trọng nhất với người từ NestJS sang, và là lý do repo Voxel tồn tại:

> **FastAPI không có ý kiến gì về cấu trúc dự án.**

Nest ép bạn: một module là một thư mục, có `*.module.ts`, `*.controller.ts`, `*.service.ts`.
CLI sinh sẵn. Không ai trong team cãi được vì framework đã quyết.

FastAPI cho bạn một file `main.py` và chúc may mắn. Toàn bộ tài liệu chính thức viết theo kiểu
"một tính năng một file rời". Đến khi dự án có 6 domain, bạn tự do — theo nghĩa xấu nhất của từ
này. Chương này và [Phụ lục A](A-nestjs-sang-fastapi.md) tồn tại để bù đúng khoảng trống đó.

---

## 1.3 Ai dùng FastAPI trong production

| Tổ chức | Dùng vào việc gì |
|---|---|
| Microsoft | một số dịch vụ nội bộ trong ML platform |
| Uber | công cụ nội bộ |
| Netflix | Dispatch — nền tảng quản lý sự cố mã nguồn mở |
| Cisco, Explosion AI (spaCy) | dịch vụ API |
| OpenAI, Anthropic và phần lớn hệ sinh thái LLM | server suy luận, gateway, tooling |

Điểm chung: **workload nhiều I/O, cần tài liệu API tự động, đội ngũ quen Python**. Đó cũng là
lý do FastAPI gần như mặc định trong mảng AI/ML serving — và là lý do bạn học nó.

---

## 1.4 Tạo dự án Voxel

### Không có `nest new`

Nest có `nest new project` sinh sẵn khung. FastAPI **không có** lệnh tương đương. `fastapi-cli`
(gói `fastapi[standard]`) chỉ có `fastapi dev` và `fastapi run` để *chạy* app, không scaffold.

Nghĩa là bạn phải tự dựng khung. Đây là điểm nhiều người mới mắc kẹt, nên làm chậm một lần cho
kỹ.

### Bước 1 — Khởi tạo bằng `uv`

```bash
uv init voxel
cd voxel
uv python pin 3.14
```

`uv init` tạo `pyproject.toml`, `.python-version`, `README.md`, và một `main.py` mẫu (xoá được).

**Cơ chế:** `uv` khác `pip` ở chỗ nó quản lý luôn **bản Python**. `uv python pin 3.14` ghi
`3.14` vào `.python-version`; mọi `uv run` sau đó tự tải và dùng đúng bản đó, không phụ thuộc
Python cài trên máy. Với người từ Node sang: `uv` ≈ `npm` + `nvm` gộp làm một.

### Bước 2 — Cài phụ thuộc

```bash
uv add "fastapi[standard]" "uvicorn[standard]"
uv add --dev pytest httpx ruff
```

`[standard]` kéo theo: `fastapi-cli`, `uvicorn`, `httpx`, `jinja2`, `python-multipart`,
`email-validator`, `pydantic-settings`, `pydantic-extra-types`.

> **Ghi chú:** từ 0.141, `fastapi[standard]` còn kéo theo `fastar` (bindings Rust cho `tar`, do
> `fastapi-cloud-cli` dùng để nén gói khi deploy). Vài trang quét lỗ hổng tự động gắn nhãn
> "typosquat độc hại" cho gói này — **báo nhầm**. Tác giả là Jonathan Ehwald, người đóng góp
> quen thuộc của hệ sinh thái. Nếu muốn tránh hoàn toàn CLI cloud, dùng extra
> `fastapi[standard-no-fastapi-cloud-cli]`.

### Bước 3 — Cấu trúc thư mục theo domain

Đây là quyết định kiến trúc quan trọng nhất của cả dự án.

```
voxel/
├── src/
│   ├── __init__.py          ← BẮT BUỘC ĐỂ RỖNG (xem Bẫy 1.1)
│   ├── main.py              ← khởi tạo FastAPI, gắn router
│   ├── config.py            ← Settings, đọc .env
│   ├── database.py          ← engine, SessionLocal, Base, get_db
│   │
│   ├── health/              ← domain đơn giản nhất, dùng để dựng khung
│   │   ├── __init__.py
│   │   └── router.py
│   │
│   ├── auth/                ← domain "user + đăng nhập"
│   │   ├── __init__.py
│   │   ├── router.py        ← endpoint HTTP, không chứa logic nghiệp vụ
│   │   ├── schemas.py       ← Pydantic: hình dạng dữ liệu vào/ra
│   │   ├── models.py        ← SQLAlchemy: hình dạng dữ liệu trong DB
│   │   ├── service.py       ← logic nghiệp vụ, không biết gì về HTTP
│   │   ├── dependencies.py  ← Depends dùng chung trong domain này
│   │   └── exceptions.py    ← lỗi riêng của domain
│   │
│   └── assets/              ← cùng bộ 6 file như trên
│
├── alembic/                 ← migration
├── tests/
├── docker-compose.yml
└── pyproject.toml
```

**Vì sao chia theo domain chứ không theo tầng?**

Cách chia phổ biến khác là theo *loại file*: `routers/`, `models/`, `schemas/`, `services/`.
Cách đó dễ hiểu lúc có 2 domain, và trở thành ác mộng lúc có 10: sửa một tính năng phải mở 5
thư mục ở 5 chỗ xa nhau. Chia theo domain thì mọi thứ liên quan tới `assets` nằm cạnh nhau, xoá
một domain là xoá một thư mục.

Đây chính xác là điều Nest ép sẵn bằng `@Module`. Ở FastAPI bạn tự ép mình.

**Trách nhiệm từng file — thuộc lòng bảng này:**

| File | Biết về HTTP? | Biết về DB? | Chứa gì |
|---|---|---|---|
| `router.py` | ✅ | ❌ | Đường dẫn, status code, gọi service |
| `schemas.py` | ❌ | ❌ | Hình dạng JSON vào/ra |
| `models.py` | ❌ | ✅ | Bảng, cột, quan hệ |
| `service.py` | ❌ | ✅ | Logic nghiệp vụ, truy vấn |
| `dependencies.py` | ✅ | ✅ | Ghép hai thế giới lại |
| `exceptions.py` | ❌ | ❌ | Lớp lỗi của domain |

Quy tắc rút gọn: **`service.py` không được `import` bất cứ thứ gì từ `fastapi`** ngoài ngoại
lệ hiếm. Nếu vi phạm, logic nghiệp vụ đã dính vào tầng HTTP và không test được nếu không dựng
request giả.

### Bước 4 — File `main.py` tối thiểu

```python
from fastapi import FastAPI

from .config import get_settings
from .health import health_router

settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    docs_url="/docs" if settings.debug else None,  # ẩn docs trên production
)

app.include_router(health_router, prefix=settings.api_prefix)
```

**So với NestJS:** `main.py` ≈ `main.ts` + `AppModule` gộp lại. `include_router` ≈ `imports: []`
trong `@Module`. Khác biệt lớn: Nest tự dò `providers` và tiêm cho nhau; FastAPI thì **bạn gọi
tay** — không có container DI toàn cục. Chương 4 nói kỹ chỗ này.

### Bước 5 — Chạy

```bash
uv run fastapi dev src/main.py
```

```
  ╭────────── FastAPI CLI - Development mode ───────────╮
  │  Serving at: http://127.0.0.1:8000                  │
  │  API docs:   http://127.0.0.1:8000/docs             │
  ╰─────────────────────────────────────────────────────╯
```

Hoặc gọi thẳng uvicorn — hai lệnh này tương đương nhau:

```bash
uv run uvicorn src.main:app --reload
```

`fastapi dev` chỉ là lớp bọc: nó tự tìm biến `app`, tự bật `--reload`, tự in URL docs.

---

## 1.5 Kiểm chứng

Đừng tin là xong vì terminal không báo lỗi. Chạy đủ bốn lệnh:

```bash
# 1. App khởi động được và trả JSON đúng
curl http://127.0.0.1:8000/api/v1/health

# 2. /docs mở được — bước quan trọng nhất, đừng bỏ
#    Mở trình duyệt, bấm "Try it out" trên một endpoint bất kỳ

# 3. Môi trường khớp lockfile
uv sync --dry-run          # phải in "Would make no changes"

# 4. Import được mà không nổ
uv run python -c "import src.main; print('ok')"
```

> **Lệnh số 2 không thay thế được bằng đọc code.** Có lần commit với message "khung dự án chạy
> được" trong khi app không khởi động nổi. Mở `/docs` một lần là thấy ngay.

---

## 1.6 Bẫy

### Bẫy 1.1 — `src/__init__.py` phải để rỗng

Cám dỗ rất lớn: gom re-export cho gọn.

```python
# src/__init__.py — ĐỪNG LÀM
from .database import Base, engine, get_db
from .config import get_settings
```

**Cơ chế:** `src/__init__.py` chạy **mỗi lần bất cứ thứ gì trong `src` được import**. Kể cả
`import src.config`. Kể cả Alembic import `src.database`. Kể cả pytest thu thập test.

Dòng `from .database import engine` khiến `src/database.py` chạy ở cấp module → dòng
`create_engine(...)` chạy → cần biến môi trường `POSTGRES_*` → **test lỗi vì thiếu DB, dù test
đó không đụng gì tới DB**.

Triệu chứng điển hình:

```
pydantic_core._pydantic_core.ValidationError: 5 validation errors for Settings
postgres_user  Field required
```

...khi chạy một test hoàn toàn không liên quan.

Re-export trong `src/health/__init__.py` thì **hoàn toàn ổn**:

```python
# src/health/__init__.py — TỐT
from .router import router as health_router

__all__ = ["health_router"]
```

Khác nhau ở **phạm vi**: file này chỉ chạy khi ai đó thật sự cần domain `health`.

### Bẫy 1.2 — Section `[tool.*]` luôn thêm vào cuối `pyproject.toml`

TOML không có dấu đóng bảng. Chèn `[tool.ruff]` vào giữa khối `[project]`:

```toml
[project]
name = "voxel"

[tool.ruff]          # ← chèn vào đây
line-length = 100

dependencies = [     # ← dòng này giờ thuộc [tool.ruff], không phải [project]
    "fastapi",
]
```

Kết quả: `uv sync` cài **0 gói** và không báo lỗi gì. Mọi `[tool.*]` phải nằm cuối file.

### Bẫy 1.3 — `def` hay `async def`?

| Route khai báo | FastAPI chạy ở đâu | Dùng khi |
|---|---|---|
| `def` | threadpool riêng | Code **đồng bộ** — SQLAlchemy sync, `requests`, đọc file |
| `async def` | event loop | Code **bất đồng bộ** — `await` httpx, asyncpg, Beanie |

**Bẫy chết người:** viết `async def` rồi gọi code đồng bộ chặn bên trong.

```python
@router.get("/assets")
async def list_assets():          # ← async
    return db.query(Asset).all()  # ← đồng bộ, CHẶN CẢ EVENT LOOP
```

Đoạn này không báo lỗi. Nó chỉ khiến toàn bộ server đứng hình dưới tải cao — loại lỗi chỉ lộ ra
trên production. Voxel dùng SQLAlchemy **bản đồng bộ**, nên **mọi route đụng DB phải khai báo
`def`**, để FastAPI tự đẩy sang threadpool.

---

## 1.7 Tự kiểm

1. Vì sao FastAPI đọc được kiểu lúc chạy còn NestJS thì phải dùng decorator?
2. `src/__init__.py` rỗng thì tốt, `src/health/__init__.py` có re-export cũng tốt — khác nhau ở đâu?
3. Route gọi SQLAlchemy đồng bộ nên khai `def` hay `async def`? Chuyện gì xảy ra nếu chọn sai?
4. `fastapi dev src/main.py` và `uvicorn src.main:app --reload` khác gì nhau?

→ [Chương 2: Xây REST API](02-xay-rest-api.md)
