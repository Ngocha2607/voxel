# LEARNING.md — Hiểu 5 lỗi trong project voxel

Tài liệu này **không đưa lời giải sẵn**. Mỗi lỗi có: cơ chế → chỗ sai → bài tập bạn tự làm →
cách tự kiểm chứng. Mục tiêu là lần sau gặp lỗi tương tự bạn tự chẩn đoán được.

Môi trường tham chiếu: Python 3.14.5 · fastapi 0.141.1 · starlette 1.6.0 · httpx 0.28.1 ·
pydantic-settings 2.15.0.

---

## Phần 0 — Kỹ năng nền: đọc traceback

Traceback đọc **từ dưới lên**. Dòng cuối là loại lỗi, các dòng trên là đường đi tới đó.

```
File ".../fastapi/routing.py", line 3272, in include_router
    assert not router._contains_router(self), (
AttributeError: module 'src.health.router' has no attribute '_contains_router'
```

Ba thông tin cần bóc ra, theo thứ tự:

1. **Loại lỗi** — `AttributeError`. Không phải `ImportError`, nghĩa là import đã xong, lỗi
   nằm ở lúc *dùng* thứ vừa import.
2. **Chủ ngữ** — `module 'src.health.router'`. Từ khoá đắt giá nhất ở đây là chữ **`module`**.
   Bạn kỳ vọng một `APIRouter`, Python nói nó là một *module*. Sai kiểu dữ liệu, không phải
   sai logic.
3. **Frame cuối cùng thuộc code của ai** — `.venv/.../fastapi/routing.py` là code thư viện.
   Lỗi hiếm khi nằm trong thư viện; nó nằm ở **thứ bạn truyền vào** thư viện.

> Quy tắc: khi frame cuối nằm trong `.venv/`, đừng đọc code thư viện. Hãy nhìn ngược lên
> frame gần nhất **thuộc code của bạn** và soi các đối số bạn truyền đi.

---

## Phần A — Python tìm module như thế nào

Đây là gốc rễ của lỗi #1 và #2. Nắm phần này thì hai lỗi kia thành hiển nhiên.

### A1. `sys.path` và vì sao cách chạy quyết định import

Khi gặp `import X`, Python duyệt lần lượt các thư mục trong `sys.path` và lấy cái khớp đầu tiên.
Phần tử **`sys.path[0]`** được đặt khác nhau tuỳ cách bạn khởi động chương trình — đây chính
là điều gây bối rối nhất cho người mới.

Thí nghiệm để tự thấy. Tạo ở đâu đó ngoài project:

```
demo/
└── pkg/
    ├── __init__.py     (rỗng)
    └── show.py         (nội dung: import sys; print(sys.path[0]))
```

Đứng tại `demo/` chạy hai lệnh và so sánh:

| Lệnh | `sys.path[0]` là |
|---|---|
| `python pkg/show.py` | `demo/pkg` ← **thư mục chứa file script** |
| `python -m pkg.show` | `demo` ← **thư mục hiện hành (CWD)** |

Kết quả thực đo trên máy này đúng như bảng trên.

Còn uvicorn? Trong `.venv/Lib/site-packages/uvicorn/main.py:549` có đúng một dòng:

```python
sys.path.insert(0, app_dir)
```

với `--app-dir` mặc định là `""` (chuỗi rỗng), mà `""` trong `sys.path` nghĩa là **CWD**.
Nên `uvicorn src.main:app` chạy từ thư mục gốc project thì `sys.path[0]` = thư mục gốc —
**giống `-m`, khác `python src/main.py`**.

**Hệ quả:** dòng `from config import get_settings` chạy được với `python src/main.py`
(vì lúc đó `src/` nằm trong `sys.path`) nhưng chết với `uvicorn src.main:app`
(vì lúc đó chỉ có thư mục gốc trong `sys.path`, mà ở gốc không có `config.py`).
Cùng một dòng code, lúc chạy lúc không — không phải do code, mà do **cách khởi động**.

### A2. Package vs module

`__init__.py` là thứ biến một thư mục thành **package**. Trong project này:

```
src/                    ← package  'src'        (có __init__.py)
├── config.py           ← module   'src.config'
├── main.py             ← module   'src.main'
└── health/             ← package  'src.health' (có __init__.py)
    └── router.py       ← module   'src.health.router'
```

Chú ý `src.health.router` là **tên một module**, còn bên trong file đó lại có **một biến cũng
tên `router`**. Hai thứ khác nhau trùng tên — đây là cái bẫy ở lỗi #2.

### A3. Absolute vs relative import

```python
from config import get_settings      # absolute — tìm 'config' ở top-level của sys.path
from .config import get_settings     # relative — tìm 'config' ngay cạnh file hiện tại
```

Relative import (`.`) neo vào **vị trí file trong package**, không phụ thuộc `sys.path`. Vì vậy
nó ổn định qua mọi cách chạy — với điều kiện file đó được nạp **như một phần của package**
(tức `src.main`, chứ không phải chạy trực tiếp `python src/main.py`).

Đánh đổi cần biết: dùng relative import thì `python src/main.py` sẽ hỏng
(`ImportError: attempted relative import with no known parent package`). Đó là **chủ ý** —
nó ép bạn luôn chạy qua `uvicorn src.main:app`, một cách duy nhất, thay vì hai cách cho hai
kết quả khác nhau.

### A4. Cơ chế submodule fallback ⭐

Đây là phần ít người biết nhất và là nguyên nhân trực tiếp của lỗi #2.

Với `from package import X`, Python làm **hai bước, theo thứ tự**:

1. Chạy `package/__init__.py`, rồi tìm tên `X` trong namespace của package.
2. **Nếu không thấy** → thử import submodule tên `X` (tức file `package/X.py`). Nếu có thì
   gán chính *module* đó cho tên `X`.

Bước 2 là "fallback" — nó **không báo lỗi**, nó lặng lẽ đưa cho bạn một thứ khác kiểu.

Tự kiểm chứng bằng thí nghiệm (đã chạy thật, kết quả bên dưới là output thực):

```
shop/
├── __init__.py
└── cart.py        (nội dung:  cart = "TOI LA OBJECT cart")
```

```bash
# __init__.py rỗng:
python -c "from shop import cart; print(type(cart), '->', cart)"
# <class 'module'> -> <module 'shop.cart' from '...\shop\cart.py'>

# __init__.py chứa:  from .cart import cart
python -c "from shop import cart; print(type(cart), '->', cart)"
# <class 'str'> -> TOI LA OBJECT cart
```

Cùng một dòng `from shop import cart`, hai kết quả khác kiểu hoàn toàn. Khác biệt duy nhất
nằm ở `__init__.py`.

> **Mẹo chẩn đoán:** hễ thấy `AttributeError: module '...' has no attribute '...'` ngay sau
> một dòng `from package import X` → gần như chắc chắn bạn đã dính submodule fallback.

---

## Phần B — 5 lỗi

### Lỗi #1 — `ModuleNotFoundError: No module named 'config'`

**Ở đâu:** [src/main.py:6-7](src/main.py#L6-L7)

**Cơ chế:** đã giải thích ở A1 + A3. Absolute import `from config import ...` giả định `src/`
nằm trong `sys.path`, nhưng cách bạn chạy lại đặt thư mục gốc project vào `sys.path`.

**Trạng thái:** bạn đã sửa rồi (đang dùng `from .config` / `from .health`). Mục này để đối
chiếu với lý thuyết Phần A.

**Câu hỏi tự kiểm tra:** giờ chạy `python src/main.py` sẽ ra lỗi gì? Vì sao? Thử rồi giải thích
bằng A3.

---

### Lỗi #2 — `AttributeError: module 'src.health.router' has no attribute '_contains_router'`

**Ở đâu:** [src/health/\_\_init\_\_.py](src/health/__init__.py) — file này rỗng.

**Cơ chế:** `from .health import router` kích hoạt đúng submodule fallback ở A4.
`__init__.py` rỗng → không có tên `router` nào trong namespace của package `src.health` →
Python fallback sang module `src.health.router`. Biến `router` trong [src/main.py:7](src/main.py#L7)
giờ trỏ tới **file .py**, không phải object `APIRouter`.

Sau đó [src/main.py:23](src/main.py#L23) truyền module đó vào `include_router()`. FastAPI gọi
`router._contains_router(...)` — module thì làm gì có method ấy → `AttributeError`.

**Bài tập:** có **hai** cách sửa, hãy làm thử cả hai rồi chọn một:

- *Cách 1* — sửa ở phía "người dùng": đổi dòng import trong `main.py` để trỏ thẳng tới biến
  bên trong module, thay vì tới package.
- *Cách 2* — sửa ở phía "người cung cấp": để `main.py` nguyên, làm cho package `src.health`
  thực sự **export** cái tên `router` ra ngoài (xem lại A4, vế `__init__.py` có re-export).

**Suy nghĩ thêm:** cách nào tốt hơn khi sau này `health/` có thêm `service.py`, `schema.py`?
Gợi ý: cách nào giữ được quyền tự do đổi cấu trúc bên trong `health/` mà không phải sửa
`main.py`? Đó là khái niệm **public API của package**, và `__all__` là cách bạn tuyên bố nó.

**Verify:**
```bash
uv run python -c "from src.health import router; print(type(router))"
```
Phải in ra `<class 'fastapi.routing.APIRouter'>`, không phải `<class 'module'>`.

---

### Lỗi #3 — `NameError: name 'APIRouter' is not defined`

**Ở đâu:** [src/health/router.py](src/health/router.py) — thiếu dòng import.

**Cơ chế:** đơn giản nhất trong 5 lỗi, nhưng đáng để phân biệt rạch ròi ba loại lỗi hay bị lẫn:

| Lỗi | Nghĩa là | Sửa ở đâu |
|---|---|---|
| `ModuleNotFoundError` | Không tìm thấy **file/package** | `sys.path`, tên module, đã cài package chưa |
| `ImportError` | Tìm thấy module nhưng **không có tên đó bên trong** | dòng `from X import Y` — sai `Y` |
| `NameError` | Bạn **chưa hề import**, hoặc gõ sai tên biến | thêm import / sửa chính tả |

**Trạng thái:** bạn đã sửa rồi.

---

### Lỗi #4 — lifespan không bao giờ chạy

**Ở đâu:** [src/main.py:9-14](src/main.py#L9-L14) và [src/main.py:17-21](src/main.py#L17-L21)

**Cơ chế:** `@asynccontextmanager` biến một generator function thành async context manager:

```python
@asynccontextmanager
async def some_name(app: FastAPI):
    ...          # chạy 1 lần lúc app KHỞI ĐỘNG
    yield        # app phục vụ request trong suốt thời gian "đứng" ở đây
    ...          # chạy 1 lần lúc app TẮT
```

Đây là chỗ đặt tài nguyên sống suốt vòng đời app: connection pool, HTTP client, cache client.
Lý do không tạo `httpx.AsyncClient` ở mỗi request là mỗi client giữ một pool TCP riêng —
tạo mới liên tục thì mất hết lợi ích connection reuse và rò rỉ socket.

**Chỗ sai:** hàm đã được decorate đúng, nhưng **chưa ai nói cho FastAPI biết là có nó**.
Định nghĩa một hàm không làm nó tự chạy. `FastAPI(...)` ở [src/main.py:17](src/main.py#L17)
đang nhận `title`, `version`, `docs_url` — thiếu một tham số nữa.

Hệ quả: `app.state.http` **không bao giờ được gán**. Code nào đụng vào nó sẽ `AttributeError`
lúc runtime — và bạn chỉ phát hiện khi request đầu tiên chạm tới, chứ không phải lúc khởi động.

**Bài tập:**
1. Tra tham số của `FastAPI()` để tìm tên tham số cần truyền. Mẹo tra cứu mà không cần Google:
   `uv run python -c "from fastapi import FastAPI; help(FastAPI.__init__)"`, hoặc Ctrl+Click vào
   `FastAPI` trong IDE.
2. Đổi tên hàm `main` thành thứ mô tả đúng vai trò của nó. `main` là quy ước cho *điểm vào
   chương trình* — đặt vậy khiến người đọc sau này (kể cả bạn 3 tháng nữa) hiểu sai hoàn toàn
   chức năng của nó.

**Verify** — tự chứng minh nó *đang hỏng* trước khi sửa:
```bash
uv run python -c "from src.main import app; print(app.state.http)"
```
Chạy trước khi sửa: `AttributeError`. Sau khi sửa: vẫn `AttributeError`! Vì sao?

> Gợi ý cho câu hỏi trên: lifespan chỉ chạy khi app **thực sự khởi động**, không phải khi
> import. Muốn kích hoạt nó trong một script, dùng `TestClient` như một context manager —
> `with TestClient(app) as client:` — rồi mới đọc `app.state.http` bên trong khối `with`.
> Đây cũng là lý do dùng `TestClient` sai cách thì lifespan không chạy và test bị lỗi khó hiểu.

---

### Lỗi #5 — `httpx` khai báo sai nhóm dependency

**Ở đâu:** [pyproject.toml:13-18](pyproject.toml#L13-L18), đối chiếu [src/main.py:3](src/main.py#L3)

**Cơ chế:** `pyproject.toml` đang có hai khu vực khác nhau về bản chất:

```toml
[project]
dependencies = [...]        # ① CẦN để app CHẠY. Đi theo app khi deploy.

[dependency-groups]
dev = [...]                 # ② Chỉ cần khi PHÁT TRIỂN. KHÔNG đi theo app khi deploy.
```

Nhóm ② dành cho pytest, ruff, mypy — công cụ của lập trình viên. Người dùng cuối cài app của
bạn không cần chúng, nên tách ra để image production nhẹ và ít bề mặt tấn công hơn.

**Chỗ sai:** `httpx` đang nằm ở ②, nhưng [src/main.py:3](src/main.py#L3) `import httpx` là code
**runtime** — chạy ngay khi app khởi động. Deploy production (nơi dev group không được cài)
sẽ chết ngay ở dòng import, trước cả khi phục vụ được request nào.

**Vì sao bạn chưa thấy lỗi:** `uv run` mặc định cài **cả** dev group cho project local. Môi
trường dev đang che giấu một lỗi production. Đây là loại bug tệ nhất — máy bạn xanh, server đỏ.

**Bài tập:** chuyển `httpx` sang đúng nhóm.
Câu hỏi kèm theo: `pytest` và `ruff` có nên chuyển theo không? Còn `uvicorn` thì sao — nó đang
ở nhóm ①, đúng hay sai? (Gợi ý: bạn có gọi `import uvicorn` trong code không, và ai là người
chạy `uvicorn` lúc production?)

**Verify:**
```bash
uv sync --no-dev
uv run --no-dev python -c "import src.main; print('OK')"
uv sync            # nhớ chạy lại để khôi phục môi trường dev
```
Trước khi sửa: `ModuleNotFoundError: No module named 'httpx'`. Sau khi sửa: in `OK`.

---

## Phần C — Bonus (không thuộc 5 lỗi, tự cân nhắc)

1. **HTTP method của health check.** [src/health/router.py](src/health/router.py) đang dùng
   `@router.post`. Quy ước cho endpoint chỉ đọc trạng thái là `GET` — nó *idempotent* và
   *safe*, nên load balancer, k8s probe, uptime monitor đều mặc định gọi `GET`. Dùng `POST`
   thì hạ tầng không probe được.

2. **Trailing slash.** Prefix `/health` + path `/` → route thật là `/api/v1/health/`.
   Gọi `/api/v1/health` (không slash cuối) sẽ bị redirect 307. Muốn không có slash thì đặt
   `@router.get("")`. Thử cả hai và xem status code khác nhau thế nào.

3. **`.env` đang bật debug.** File `.env` có `DEBUG=true` → [src/main.py:20](src/main.py#L20)
   cho `docs_url="/docs"`. Hiểu vì sao: `SettingsConfigDict(env_file=".env")` ở
   [src/config.py:5](src/config.py#L5) khiến pydantic-settings đọc file đó và map tên biến
   **không phân biệt hoa thường** (`DEBUG` → `debug`).
   Lưu ý: `env_file=".env"` là **đường dẫn tương đối theo CWD**, không phải theo vị trí file
   `config.py`. Chạy uvicorn từ thư mục khác là settings im lặng dùng giá trị mặc định.
   Thử: `cd src && uv run uvicorn main:app` rồi xem `/docs` còn không.

4. **`.env` đã được gitignore** ([.gitignore:11](.gitignore#L11)) — đúng. Nhưng nên thêm một
   file `.env.example` (có commit) liệt kê các biến cần thiết mà không chứa giá trị thật, để
   người clone repo biết phải tạo gì.

5. **Chưa có test nào.** [tests/](tests/) mới chỉ có `__init__.py` rỗng. Bài tập mở rộng: viết
   `tests/test_health.py` dùng `TestClient`. Nhớ dùng dạng `with TestClient(app) as client:`
   để lifespan thực sự chạy (xem lại lỗi #4).

---

## Phần D — Quy trình verify tổng thể

Chạy theo thứ tự, mỗi bước qua rồi mới sang bước sau:

```bash
# 1. Hết lỗi import (#1, #2, #3)
uv run python -c "from src.main import app; print('import OK')"

# 2. Router gắn đúng — phải thấy /api/v1/health/ trong danh sách
uv run python -c "
from src.main import app
for r in app.routes:
    print(getattr(r, 'path', r))
"

# 3. Endpoint trả lời
uv run python -c "
from fastapi.testclient import TestClient
from src.main import app
with TestClient(app) as c:
    r = c.post('/api/v1/health/')
    print(r.status_code, r.text)
"

# 4. Lifespan đã chạy (#4) — phải in ra một AsyncClient
uv run python -c "
from fastapi.testclient import TestClient
from src.main import app
with TestClient(app) as c:
    print(app.state.http)
"

# 5. Không phụ thuộc dev group (#5)
uv sync --no-dev && uv run --no-dev python -c "import src.main; print('prod OK')" ; uv sync

# 6. Chạy thật
uv run uvicorn src.main:app --reload    # mở http://127.0.0.1:8000/docs
```

**Nhiễu vô hại cần biết:** với starlette 1.6.0, `TestClient` in ra
`StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated`.
Đó là cảnh báo nội bộ của thư viện, không phải lỗi của bạn — bỏ qua.
