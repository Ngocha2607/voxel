# LEARNING.md — Voxel: lỗi đã gặp và cơ chế đằng sau

Sổ tay tra cứu cho dự án này, gom từ bước 1 đến bước 5.
Cập nhật lần cuối: **2026-08-31** · Môi trường: Python 3.14.5 · fastapi 0.141.1 ·
starlette 1.6.0 · SQLAlchemy 2.0.52 · psycopg 3.3.4 · uv · PostgreSQL 17 · MinIO.

## Cách dùng lại tài liệu này

- **Đang gặp lỗi** → mở [Bảng tra nhanh](#bảng-tra-nhanh-theo-triệu-chứng), tìm triệu chứng,
  nhảy tới mục cơ chế.
- **Muốn ôn lại** → đọc [Bảy nguyên tắc](#bảy-nguyên-tắc), rồi lướt phần I xem lại từng lỗi.
- **Quên đang làm tới đâu** → xem [phần J](#j--checklist-và-lệnh-verify).

Mỗi lỗi đều ghi theo cùng một khuôn: **triệu chứng → cơ chế → cách phát hiện → cách sửa**.
Phần "cách phát hiện" luôn là một lệnh chạy được, vì suy luận suông đã vài lần dẫn tới kết
luận sai — kể cả của người review.

---

## Bảng tra nhanh theo triệu chứng

| Triệu chứng | Nhiều khả năng là | Mục |
|---|---|---|
| `AttributeError: module '...' has no attribute '...'` ngay sau một dòng `from package import X` | Submodule fallback | [B4](#b4-cơ-chế-submodule-fallback-) |
| `ModuleNotFoundError: No module named 'config'` | Absolute import + `sys.path` khác nhau theo cách chạy | [B1](#b1-syspath-và-cách-khởi-động-quyết-định-import) |
| `ModuleNotFoundError: No module named 'psycopg2'` | Thiếu `+psycopg` trong chuỗi kết nối | [G1](#g1-psycopg2-binary--đã-hết-thời) |
| Migration Alembic sinh ra **rỗng** | `Base.metadata` chưa có model nào được import | [B5](#b5-import-vì-tác-dụng-phụ--noqa-f401) |
| Hàm đã viết nhưng không bao giờ chạy | Định nghĩa ≠ đăng ký | [C1](#c1-định-nghĩa-không-phải-là-đăng-ký) |
| Test luôn xanh dù xoá code | Lệnh setup chạy lúc import chứ không lúc test | [C2](#c2-dòng-ở-cấp-module-chạy-lúc-import) |
| `uv sync` đòi gỡ hàng chục gói | `[tool.*]` chèn vào giữa `[project]` trong TOML | [D1](#d1-toml-một-dòng-tên-bảng-kết-thúc-bảng-trước) |
| Container `unhealthy`, log `command not found` | Khối `healthcheck` thụt lề nhầm service | [D2](#d2-yaml-thụt-lề-sai-vẫn-là-yaml-hợp-lệ) |
| Sửa `docker-compose.yml` mà không thấy gì đổi | Container chưa được tạo lại | [E1](#e1-container-đọc-cấu-hình-một-lần-lúc-được-tạo) |
| App "tự nhiên treo" sau vài trăm lỗi | Rò connection do thiếu `finally: close()` | [E2](#e2-session-phải-được-trả-lại-kể-cả-khi-lỗi) |
| App chạy máy mình, chết trên server | Import một gói thuộc nhóm dev | [C3](#c3-nhóm-dev-che-giấu-lỗi-production) |
| Code chạy trên 3.14, lỗi `NameError` trên 3.13 | Annotation được hoãn đánh giá (PEP 649) | [G5](#g5-python-314-hoãn-đánh-giá-annotation) |

---

## Bảy nguyên tắc

Đây là phần đáng nhớ nhất. Bảy điều này lặp lại ở gần như mọi lỗi bên dưới.

1. **Traceback đọc từ dưới lên.** Dòng cuối là loại lỗi. Nếu frame cuối nằm trong `.venv/`,
   đừng đọc code thư viện — lỗi nằm ở **thứ bạn truyền vào** thư viện. Nhìn ngược lên frame
   gần nhất thuộc code của mình.

2. **Bug im lặng nguy hiểm hơn bug ồn ào.** Lỗi làm app không khởi động thì mất 5 phút. Lỗi
   khiến `uv sync` xoá 24 gói, hoặc khiến một test không bao giờ fail, sống nhiều tuần và nổ
   vào lúc bất tiện nhất. Khi mọi thứ "vẫn chạy", hãy hỏi *chạy đúng vì lý do đúng, hay đúng
   vì may?*

3. **Warning không phải rác để cuộn qua.** `PytestConfigWarning: Unknown config option:
   dependencies` đã chỉ thẳng vào lỗi TOML nghiêm trọng nhất của dự án, in ra ở mỗi lần chạy
   test, và bị bỏ qua. Khi một công cụ nói "tôi thấy một khoá lạ", nghĩa là có thứ nằm sai chỗ.

4. **Linter xanh không có nghĩa là code đúng.** Ruff bỏ qua kiểm tra `__all__` trong file
   `__init__.py`, nên `__all__ = ["health-router"]` (gạch ngang) lọt lưới hoàn toàn. Linter là
   tấm lưới có lỗ; cần biết lỗ nằm ở đâu.

5. **Chạy thật để lấy bằng chứng.** Mọi kết luận trong tài liệu này đều đến từ một lệnh chạy
   được, không phải từ suy đoán. Vài lần suy đoán đã sai: có lần tưởng route không được đăng
   ký (thật ra FastAPI mới bọc chúng trong `_IncludedRouter`), có lần tưởng MinIO thiếu
   healthcheck (thật ra `grep` cắt mất).

6. **Test không thể fail thì tệ hơn không có test**, vì nó tạo niềm tin sai. Phép thử: *cố ý
   phá thứ mà test đang bảo vệ. Nếu vẫn xanh, test đó vô nghĩa.*

7. **Môi trường dev che giấu lỗi production.** `uv run` cài cả nhóm dev; container đang chạy
   giữ cấu hình cũ; `.venv` giữ gói đã bị xoá khỏi khai báo. Ba lỗi thật của dự án này đều
   thuộc dạng "máy mình xanh, chỗ khác đỏ".

---

## A. Đọc traceback

```
File ".../fastapi/routing.py", line 3272, in include_router
    assert not router._contains_router(self), (
AttributeError: module 'src.health.router' has no attribute '_contains_router'
```

Ba thông tin cần bóc ra, theo thứ tự:

1. **Loại lỗi** — `AttributeError`, không phải `ImportError`. Nghĩa là import đã xong, lỗi nằm
   ở lúc *dùng* thứ vừa import.
2. **Chủ ngữ** — `module 'src.health.router'`. Từ đắt giá nhất là chữ **`module`**: bạn kỳ vọng
   một `APIRouter`, Python nói nó là một *module*. Sai **kiểu dữ liệu**, không phải sai logic.
3. **Frame cuối thuộc code của ai** — `.venv/.../fastapi/routing.py` là code thư viện. Lỗi hiếm
   khi nằm trong thư viện.

Ba loại lỗi hay bị lẫn:

| Lỗi | Nghĩa là | Sửa ở đâu |
|---|---|---|
| `ModuleNotFoundError` | Không tìm thấy **file/package** | `sys.path`, tên module, đã cài chưa |
| `ImportError` | Tìm thấy module nhưng **không có tên đó bên trong** | dòng `from X import Y`, sai `Y` |
| `NameError` | **Chưa hề import**, hoặc gõ sai tên biến | thêm import / sửa chính tả |

---

## B. Python tìm module như thế nào

### B1. `sys.path` và cách khởi động quyết định import

Khi gặp `import X`, Python duyệt các thư mục trong `sys.path` và lấy cái khớp đầu tiên.
`sys.path[0]` được đặt **khác nhau tuỳ cách khởi động** — đây là điều gây bối rối nhất:

| Lệnh | `sys.path[0]` là |
|---|---|
| `python pkg/show.py` | `demo/pkg` — thư mục chứa **file script** |
| `python -m pkg.show` | `demo` — **thư mục hiện hành** |

uvicorn nằm ở nhóm thứ hai. Trong `uvicorn/main.py` có đúng một dòng
`sys.path.insert(0, app_dir)`, với `--app-dir` mặc định là chuỗi rỗng — mà `""` trong
`sys.path` nghĩa là CWD.

**Hệ quả:** `from config import get_settings` chạy được với `python src/main.py` nhưng chết với
`uvicorn src.main:app`. Cùng một dòng code, lúc chạy lúc không — không do code, mà do **cách
khởi động**.

**Cách tránh:** dùng relative import (`from .config import ...`). Nó neo vào vị trí file trong
package, không phụ thuộc `sys.path`, nên ổn định qua mọi cách chạy. Đánh đổi: `python
src/main.py` sẽ hỏng — và đó là **chủ ý**, nó ép chỉ có một cách chạy duy nhất.

### B2. Package, module, và cái tên trùng nhau

```
src/                    ← package  'src'
├── config.py           ← module   'src.config'
└── health/             ← package  'src.health'
    └── router.py       ← module   'src.health.router'
```

Chú ý: `src.health.router` là **tên một module**, mà bên trong file đó lại có **một biến cũng
tên `router`**. Hai thứ khác kiểu, trùng tên. Đây là hạt giống của lỗi ở B4.

### B3. `src/__init__.py` phải để rỗng

Có lúc `src/__init__.py` từng chứa:

```python
from .config import get_settings
from .database import Base
```

**Đo được hậu quả:**

```bash
uv run python -c "
import sys, src.health.router
print('src.database đã nạp?', 'src.database' in sys.modules)"
# → True
```

Chỉ import cái router health mà đã kéo theo SQLAlchemy và tạo engine. Vì `src/__init__.py`
chạy **mỗi lần bất kỳ thứ gì dưới `src` được import** — nó nằm trên đường đi của tất cả.
Hậu quả cụ thể: một bài test chỉ gọi `/health` cũng đòi đủ mọi biến `POSTGRES_*`.

**Sự bất đối xứng cần nhớ** — cùng một kỹ thuật re-export, hai kết quả trái ngược:

| File | Re-export | Vì sao |
|---|---|---|
| `src/health/__init__.py` | **Tốt** | Định nghĩa bộ mặt công khai của *một* domain. Ai không dùng `health` thì không trả giá. Đổi cấu trúc bên trong `health/` mà `main.py` không phải sửa. |
| `src/__init__.py` | **Xấu** | Là gốc của mọi import. Đặt gì vào đây là bắt cả dự án nạp nó. |

### B4. Cơ chế submodule fallback ⭐

Phần ít người biết nhất, và là nguyên nhân trực tiếp của lỗi lớn nhất ở bước 1.

Với `from package import X`, Python làm **hai bước, theo thứ tự**:

1. Chạy `package/__init__.py`, rồi tìm tên `X` trong namespace của package.
2. **Nếu không thấy** → thử import submodule tên `X` (file `package/X.py`). Có thì gán chính
   *module* đó cho tên `X`.

Bước 2 **không báo lỗi**. Nó lặng lẽ đưa cho bạn một thứ khác kiểu.

Thí nghiệm đã chạy thật:

```
shop/
├── __init__.py
└── cart.py        (nội dung:  cart = "TOI LA OBJECT cart")
```

```bash
# __init__.py rỗng:
python -c "from shop import cart; print(type(cart))"
# <class 'module'>

# __init__.py chứa:  from .cart import cart
python -c "from shop import cart; print(type(cart))"
# <class 'str'>
```

Cùng một dòng, hai kết quả khác kiểu hoàn toàn. Khác biệt duy nhất nằm ở `__init__.py`.

**Trong dự án này:** `from .health import router` với `health/__init__.py` rỗng → `router` trỏ
tới *file .py*, không phải object `APIRouter`. `include_router()` nhận module → nổ.

**Cách sửa đã chọn** (tốt hơn cách gợi ý ban đầu là import thẳng):

```python
# src/health/__init__.py
from .router import router as health_router
__all__ = ["health_router"]
```

**Vì sao đặt alias `health_router` chứ không để trần là `router`:** bước 6 sẽ có `auth`, bước 8
có `catalog`. Nếu `main.py` import cả ba về cùng tên `router` thì **cái sau đè cái trước, mất
route mà không lỗi nào báo**.

**Verify:**
```bash
uv run python -c "from src.health import health_router; print(type(health_router))"
# phải là <class 'fastapi.routing.APIRouter'>, không phải <class 'module'>
```

### B5. Import vì tác dụng phụ — `# noqa: F401`

Alembic sinh migration bằng cách so sánh `Base.metadata` với database thật. Mà `Base.metadata`
**chỉ chứa bảng của những model đã được import**. Model chưa được nạp → metadata rỗng →
Alembic sinh file migration **rỗng**, `upgrade` chạy thành công, không lỗi gì hết.

Cách xử lý — một file gom:

```python
# src/models.py
from src.auth.models import User  # noqa: F401
```

rồi `alembic/env.py` import file này trước dòng `target_metadata = Base.metadata`.

**`# noqa: F401` là bắt buộc, không phải cho gọn mắt.** Ruff thấy `User` import mà không dùng
nên sẽ **xoá nó** khi chạy `ruff check --fix` — và migration lại rỗng. Đây là combo khó chịu:
công cụ lint phá công cụ migration. Dòng `noqa` vừa chặn ruff, vừa nói cho người đọc biết
import này tồn tại vì **tác dụng phụ**.

### B6. Cái bẫy `__all__` mà linter không bắt

Đã từng viết `__all__ = ["health-router"]` — **gạch ngang** thay vì gạch dưới.

```bash
uv run ruff check --select F822 src
# All checks passed!          ← ruff KHÔNG bắt

uv run python -c "from src.health import *"
# AttributeError: module 'src.health' has no attribute 'health-router'.
# Did you mean: 'health_router'?      ← chỉ Python bắt
```

F822 là quy tắc chuyên bắt tên trong `__all__` không tồn tại, nhưng ruff **cố ý bỏ qua file
`__init__.py`** vì ở đó người ta hay re-export bằng cách động. `__all__` chỉ có tác dụng với
`from ... import *`, nên nếu không ai dùng `import *` thì lỗi này nằm im mãi mãi.

---

## C. Import-time hay runtime?

Nhóm lỗi này có chung một gốc: **nhầm lẫn giữa lúc Python đọc file và lúc code thực sự chạy.**

### C1. Định nghĩa không phải là đăng ký

Đã từng viết trọn vẹn một hàm `lifespan` có `@asynccontextmanager`, rồi:

```python
app = FastAPI(title=..., version=..., docs_url=...)   # thiếu lifespan=lifespan
```

Hàm tồn tại, đúng cú pháp, không cảnh báo nào — và **không bao giờ chạy**. `app.state.http`
không bao giờ được gán, chỉ nổ khi request đầu tiên chạm tới.

Cùng loại với việc thêm `healthcheck` vào compose mà không tạo lại container ([E1](#e1-container-đọc-cấu-hình-một-lần-lúc-được-tạo)).

> Cách sửa cuối cùng là **xoá** cả `lifespan` lẫn `import httpx`, không phải gắn nó vào. Bước 1
> chưa có tài nguyên nào cần mở/đóng. Thêm lại khi thật sự cần. Nguyên tắc: *chưa cần thì
> chưa làm.*

Nhắc lại `lifespan` để dùng sau này:

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    ...          # chạy 1 lần lúc app KHỞI ĐỘNG
    yield        # app phục vụ request trong suốt lúc "đứng" ở đây
    ...          # chạy 1 lần lúc app TẮT
```

Chỗ đặt tài nguyên sống suốt vòng đời app: connection pool, HTTP client. Lý do không tạo
`httpx.AsyncClient` mỗi request: mỗi client giữ pool TCP riêng, tạo mới liên tục là mất hết
lợi ích tái dùng kết nối.

Lưu ý: `@app.on_event("startup")` đã bị khai tử từ FastAPI 0.93, và **nếu truyền `lifespan`
thì mọi `on_event` bị bỏ qua trong im lặng**. Đừng trộn hai kiểu.

### C2. Dòng ở cấp module chạy lúc import

Bản đầu của test override:

```python
app.dependency_overrides[get_settings] = fake_settings   # ← cấp module

def test_dependency_overrides(...): ...

app.dependency_overrides.clear()                          # ← cũng cấp module
```

pytest **nạp toàn bộ file test trước, rồi mới chạy test**. Nên: đặt override → xoá ngay lập
tức → mãi sau mới tới lượt test chạy.

**Bằng chứng đo được:**
```
>>> dependency_overrides lúc TEST ĐANG CHẠY: {}
```

Test xanh, nhưng xanh **y hệt như khi không có override nào**. Nó không thể fail.

**Cách sửa — fixture có `yield`**, vì fixture bọc quanh test chứ không chạy lúc import:

```python
@pytest.fixture
def override_settings():
    app.dependency_overrides[get_settings] = fake_settings
    yield                                    # test chạy ở đây
    app.dependency_overrides.clear()


@pytest.mark.usefixtures("override_settings")
def test_override_doi_duoc_settings(client, health_url):
    assert client.get(health_url).json()["app_name"] == "TestVoxel"


def test_khong_override_thi_ra_gia_tri_that(client, health_url):
    assert client.get(health_url).json()["app_name"] == get_settings().app_name
```

Test thứ hai chứng minh teardown đã dọn sạch. Cặp này mới thực sự kiểm tra được thứ gì đó.

**Hai cách khai báo fixture:**

```python
def test_x(override_settings, client): ...          # nhận qua tham số — khi cần GIÁ TRỊ
@pytest.mark.usefixtures("override_settings")       # khi chỉ cần TÁC DỤNG PHỤ
def test_x(client): ...
```

Fixture này `yield` không kèm giá trị, nên `usefixtures` đúng ý định hơn và tránh tham số thừa.

> **Bẫy nên tránh:** `@pytest.fixture(autouse=True)` tự chạy cho mọi test mà không phải khai
> báo. Tiện, nhưng làm test đổi hành vi bởi thứ không xuất hiện ở đâu trong file. Với override
> thì đừng dùng.

### C3. Nhóm dev che giấu lỗi production

`pyproject.toml` có hai khu vực khác bản chất:

```toml
[project]
dependencies = [...]     # ① CẦN để app CHẠY. Đi theo app khi deploy.

[dependency-groups]
dev = [...]              # ② Chỉ cần khi PHÁT TRIỂN. KHÔNG đi theo app.
```

Đã từng `import httpx` trong `src/main.py` trong khi `httpx` nằm ở ②. Máy mình xanh vì
`uv run` cài cả nhóm dev. Deploy production (`uv sync --no-dev`) sẽ chết ngay ở dòng import,
trước khi phục vụ được request nào.

**Verify:**
```bash
uv sync --no-dev
uv run --no-dev python -c "import src.main; print('prod OK')"
uv sync          # nhớ chạy lại để khôi phục môi trường dev
```

---

## D. File cấu hình: có cú pháp mà không có ngữ nghĩa

Hai lỗi nặng nhất của dự án đều thuộc nhóm này. Điểm chung: **file vẫn hợp lệ hoàn toàn**, công
cụ không có cách nào biết ý định của bạn.

### D1. TOML — một dòng `[tên bảng]` kết thúc bảng trước

Đã từng chèn `[tool.pytest.ini_options]` vào **giữa** khối `[project]`. Trong TOML không có dấu
đóng bảng; mọi khoá viết sau một dòng `[...]` thuộc về bảng đó cho tới dòng `[...]` kế tiếp.

Nên `dependencies` rơi vào `[tool.pytest.ini_options]`:

```bash
uv run python -c "
import tomllib; d = tomllib.load(open('pyproject.toml','rb'))
print('[project].dependencies:', 'dependencies' in d['project'])"
# → False
```

**Hậu quả thật:**
```
uv sync --dry-run
  →  Resolved 15 packages · Would uninstall 24 packages
     (fastapi, sqlalchemy, alembic, psycopg, pydantic, uvicorn, starlette...)
```

Dự án vẫn chạy **chỉ vì các gói đã nằm sẵn trong `.venv`**. Nổ vào lần `uv sync` tới, hoặc lúc
clone sang máy khác, hoặc trên CI.

**Và pytest đã cảnh báo:** `PytestConfigWarning: Unknown config option: dependencies` — in ra ở
mỗi lần chạy test, bị cuộn qua.

**Quy tắc:** mọi section `[tool.*]` luôn thêm vào **cuối file**, không bao giờ chèn vào giữa.

**Verify:** `uv sync --dry-run` phải in `Would make no changes`.

### D2. YAML — thụt lề sai vẫn là YAML hợp lệ

Khối `healthcheck` từng nằm dưới `minio:` thay vì `pg_db:`. Hậu quả kép: Postgres không có
healthcheck nào, còn MinIO chạy `pg_isready` — một lệnh của Postgres không tồn tại trong image
MinIO.

```bash
docker inspect fastapi_minio --format '{{range .State.Health.Log}}{{.ExitCode}} {{.Output}}{{end}}'
# exit=127 /bin/sh: pg_isready: command not found     (lặp lại mãi)
```

**Docker không hề báo lỗi.** YAML không biết `pg_isready` thuộc về Postgres — với nó, khối đó
chỉ là dữ liệu gắn vào service nào mà thụt lề chỉ tới. Thụt sai một cấp là block nhảy sang cha
khác và file vẫn hợp lệ.

**Công cụ phát hiện:**
```bash
docker compose config     # in ra cấu hình đã giải biến, thấy ngay khối nào thuộc service nào
```
Chạy nó **trước mỗi lần `up`** khi vừa sửa YAML.

Healthcheck đúng cho từng image (đã kiểm: MinIO có `curl`, không có `mc`):

```yaml
  pg_db:
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
  minio:
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:9000/minio/health/live"]
```

Giữ thụt lề **đều tay** trong file YAML — nó chính là cách phòng đúng con bug này.

---

## E. Vòng đời tài nguyên

### E1. Container đọc cấu hình một lần, lúc được tạo

Đã thêm `healthcheck` cho MinIO vào `docker-compose.yml`, nhưng `docker compose ps` vẫn hiện
`Up` không kèm `(healthy)` — vì container được tạo **trước khi** khối đó xuất hiện. Sửa YAML
không tác động tới container đang chạy.

```bash
docker compose up -d     # Compose thấy config đổi và tự tạo lại service đó
```

Cùng họ với [C1](#c1-định-nghĩa-không-phải-là-đăng-ký): viết ra thứ gì đó không có nghĩa là nó
đã được áp dụng.

### E2. Session phải được trả lại, kể cả khi lỗi

```python
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()      # ← bắt buộc
```

Nếu route ném exception mà không có `finally`, session không được trả về pool. Mỗi request lỗi
rò một connection; sau vài trăm lỗi thì pool cạn. Triệu chứng là app **"tự nhiên treo"** mà log
không nói gì — rất khó lần ra nguyên nhân.

### E3. Ba tham số của tầng database và lý do

| Tham số | Vì sao |
|---|---|
| `pool_pre_ping=True` | Kiểm tra connection còn sống trước khi dùng. Tránh lỗi "server closed the connection" sau khi máy ngủ dậy hoặc DB restart. |
| `expire_on_commit=False` | Mặc định là `True`: sau `commit()`, mọi object bị đánh dấu hết hạn, nên chạm vào bất kỳ thuộc tính nào sẽ **âm thầm bắn thêm một truy vấn** — và nếu session đã đóng thì nổ. Đặt `False` để object giữ nguyên giá trị sau commit, đúng thứ cần khi trả object về cho router. |
| `autoflush=False` | Tránh SQLAlchemy tự gửi lệnh xuống DB vào những lúc bất ngờ. |

### E4. Named volume — dữ liệu sống qua `down`

Phép thử đã làm: tạo bucket `voxel` trên MinIO console → `docker compose down` → `up -d` →
bucket vẫn còn.

```bash
MSYS_NO_PATHCONV=1 docker exec fastapi_minio ls -la /data
# thấy thư mục voxel
```

Nếu quên khai báo volume, container vẫn chạy bình thường và **không có dấu hiệu gì** — cho tới
ngày `docker compose down` làm bay sạch database. Đây là lý do phép thử này bắt buộc.

*(Ghi chú Git Bash trên Windows: `docker exec ... ls /data` bị dịch `/data` thành đường dẫn
Windows. Thêm `MSYS_NO_PATHCONV=1` phía trước.)*

### E5. liveness và readiness là hai thứ khác nhau

Đã từng thêm `db = Depends(get_db)` vào `/health` mà không dùng tới `db`. **Bằng chứng nó không
hề chạm DB:**

```bash
POSTGRES_PORT=9999 uv run pytest    # → 2 passed
```

`SessionLocal()` chỉ tạo object, không mở kết nối cho tới truy vấn đầu tiên. Nên endpoint vừa
vô dụng vừa gây hiểu nhầm: nhìn như đang kiểm tra DB, thực ra không.

| Loại probe | Kiểm tra gì | Vì sao |
|---|---|---|
| **liveness** (`/health`) | Chỉ bản thân process | Nếu nó kiểm tra DB, DB chớp một cái là K8s giết luôn pod — trong khi app hoàn toàn khoẻ |
| **readiness** (`/health/ready`) | Cả phụ thuộc bên ngoài | Tạm ngừng nhận traffic, nhưng không restart |

Một health check trả `"ok"` trong khi database đã chết **còn tệ hơn không có health check**,
vì load balancer tin nó và tiếp tục đẩy người dùng vào một instance hỏng.

Khi cần cái thứ hai, nó phải **thực sự chạy** `db.execute(text("SELECT 1"))` chứ không chỉ nhận
tham số.

---

## F. Test có răng

### F1. Mutation testing — cách kiểm tra test có giá trị không

Độ phủ (coverage) không trả lời được câu "test của tôi có giá trị gì không": một dòng được
*chạy qua* không có nghĩa là nó được *kiểm tra*. Mutation testing thì trả lời được — cố tình
phá code rồi xem test có bắt được không.

Đã làm với hai bản đột biến của `test_dependency_overrides.py`:

```
Gỡ dòng đặt override    → test_dependency_overrides ĐỎ:  assert 'Voxel' == 'TestVoxel'
Gỡ dòng .clear()        → test_without_overrides   ĐỎ:  assert 'TestVoxel' == 'Voxel'
```

Cả hai fail đúng lý do khi bị phá → test có răng. Trước đó (bản ở [C2](#c2-dòng-ở-cấp-module-chạy-lúc-import))
xoá gì cũng vẫn xanh.

**Làm thủ công cũng được và nên làm:** xoá tạm một dòng, chạy `pytest`, thấy đỏ, khôi phục.
Mất 30 giây và cho biết test có đáng tin không.

### F2. Bộ khung test không cần mở cổng

```python
# tests/conftest.py
@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as c:      # dạng `with` để lifespan thực sự chạy
        yield c
```

Dùng `with TestClient(app) as c:` chứ không phải `TestClient(app)` trần — nếu không, lifespan
không chạy và sinh ra lỗi rất khó hiểu.

Đừng ghép URL bằng chuỗi cứng. Lấy prefix từ settings:

```python
@pytest.fixture(scope="session")
def health_url() -> str:
    return f"{get_settings().api_prefix}{health_router.prefix}"
```

### F3. Quyết định đã đảo: giữ `TestClient`, bỏ `pytest-asyncio`

Ban đầu định dùng `httpx.AsyncClient` + `ASGITransport` để né cảnh báo
`StarletteDeprecationWarning: install httpx2`. **Đã rút lại.** Lý do: đó là warning chứ không
phải lỗi, `uv.lock` ghim version nên nó không tự vỡ, còn toàn bộ code là đồng bộ — viết
`async def test_...` cho code đồng bộ là thêm một tầng khái niệm không đổi lấy được gì.

Vấn đề thật không phải `TestClient`, mà là từng giữ **cả hai**: `pytest-asyncio` +
`asyncio_mode = "auto"` đã cài và cấu hình nhưng không có một test async nào. Cấu hình chết.

Khi nào thật sự cần async (bước 16 — gọi LLM chạy nền) thì thêm lại.

---

## G. Tutorial cũ hơn thư viện

Nhóm này gây mất thời gian nhiều nhất, vì phần lớn kết quả tìm được trên mạng đều **sai theo
cách trông rất thuyết phục**.

### G1. `psycopg2-binary` đã hết thời

| Cũ (tutorial hay dạy) | Nay |
|---|---|
| `psycopg2-binary` | `psycopg[binary]` (psycopg 3) |
| `postgresql://...` | `postgresql+psycopg://...` |

Trên Python 3.14, `psycopg2-binary` nhiều khả năng không có bản dựng sẵn → `uv add` cố biên
dịch từ mã nguồn rồi chết vì Windows không có `pg_config`, với thông báo lỗi dài và không liên
quan gì tới nguyên nhân thật.

Thiếu `+psycopg` trong chuỗi kết nối → `ModuleNotFoundError: psycopg2` (SQLAlchemy đi tìm
driver đời 2).

### G2. `passlib` → `pwdlib`

passlib ngừng phát triển từ 2020, và bản 1.7.4 vỡ với `bcrypt >= 4.1` bằng một lỗi không gợi ý
gì về nguyên nhân. FastAPI đã đổi tài liệu chính thức sang `pwdlib`. Dùng
`uv add "pwdlib[argon2]"` — đã kiểm chứng resolve sạch trên Python 3.14 (pwdlib 0.3.1 +
argon2-cffi 25.1.0). Argon2 là thuật toán thắng Password Hashing Competition.

### G3. SQLAlchemy 1.x → 2.0

Dùng `Mapped[...]` + `mapped_column(...)`, **không phải** `Column(...)`. Và
`class Base(DeclarativeBase): pass`, không phải `declarative_base()`.

### G4. Compose v1 → v2

- `docker compose` (dấu cách) chứ không phải `docker-compose` (gạch nối)
- **Không** thêm dòng `version: "3.8"` — khoá này đã lỗi thời, chỉ sinh cảnh báo
- Khối `networks` thường thừa: Compose tự tạo mạng mặc định, các service đã gọi nhau bằng tên
- `restart: unless-stopped` cho dev, không phải `always` (nếu không container tự bật mỗi lần
  Docker Desktop khởi động)

### G5. Python 3.14 hoãn đánh giá annotation

Đã từng dùng `TestClient` trong annotation mà quên import. Trên 3.14 vẫn chạy nhờ PEP 649
(annotation được hoãn đánh giá); trên 3.13 trở xuống là `NameError` ngay. Ruff bắt được bằng
`F821`. Đừng dựa vào việc "chạy trên máy mình".

### G6. `B008` gặp FastAPI

Ruff báo `B008 Do not perform function call in argument defaults` cho `Depends()` ở giá trị mặc
định. Cách viết hiện đại dập luôn cảnh báo này:

```python
def health_check(settings: Annotated[Settings, Depends(get_settings)]):
```

---

## H. Đặt tên là thiết bị an toàn

| Thay vì | Dùng | Vì sao |
|---|---|---|
| cột `password` | `hashed_password` | Dòng `user.password = body.password` trông hoàn toàn bình thường. Dòng `user.hashed_password = body.password` trông **sai ngay khi đọc lướt**. Đặt tên sao cho cái sai nhìn ra được. |
| `def test():` cho route | `def health_check():` | Tên hàm route trở thành `operationId` trong OpenAPI — client sinh code từ đó |
| `import router` | `import router as health_router` | Tránh domain sau đè domain trước, mất route không lỗi nào báo |
| `default=` cho `created_at` | `server_default=func.now()` | `default` do Python sinh, chỉ chạy khi đi qua SQLAlchemy. Ai đó `INSERT` bằng SQL trực tiếp thì cột rỗng. `server_default` để DB tự lo — đúng với mọi đường vào. |
| `id` tự tăng | `Uuid` | `/users/1`, `/users/2` cho phép dò tuần tự, và id thứ 47 tiết lộ shop mới có 47 khách |
| `return "API done"` | `return {"status": "ok"}` | Thêm field vào object không phá client; đổi từ string sang object thì có |

Về HTTP: health check phải là **`GET`** — probe của K8s, load balancer, uptime monitor đều gọi
GET, và POST theo ngữ nghĩa nghĩa là "có thay đổi gì đó".

Về đường dẫn: `prefix="/health"` + path `"/"` cho ra `/api/v1/health/` **có dấu gạch cuối** →
client gọi thiếu sẽ bị 307 redirect, và một số proxy xử lý 307 kèm body rất tệ. Đặt
`@router.get("")` cho ra `/api/v1/health` sạch.

---

## I. Nhật ký lỗi theo bước

| # | Bước | Lỗi | Mục |
|---|---|---|---|
| 1 | 1 | `from .health import router` lấy về module, app không khởi động | [B4](#b4-cơ-chế-submodule-fallback-) |
| 2 | 1 | `import httpx` trong code chạy thật, nhưng httpx ở nhóm dev | [C3](#c3-nhóm-dev-che-giấu-lỗi-production) |
| 3 | 1 | `lifespan` định nghĩa nhưng không truyền vào `FastAPI()` | [C1](#c1-định-nghĩa-không-phải-là-đăng-ký) |
| 4 | 1 | Health check dùng `POST`, trả về string, hàm tên `test()` | [H](#h--đặt-tên-là-thiết-bị-an-toàn) |
| 5 | 1 | Commit code chưa chạy thử lần nào | [J](#j--checklist-và-lệnh-verify) |
| 6 | 2 | `healthcheck` thụt lề dưới nhầm service, exit 127 | [D2](#d2-yaml-thụt-lề-sai-vẫn-là-yaml-hợp-lệ) |
| 7 | 2 | Sửa compose nhưng chưa tạo lại container | [E1](#e1-container-đọc-cấu-hình-một-lần-lúc-được-tạo) |
| 8 | 3 | `src/__init__.py` re-export làm mọi import kéo theo SQLAlchemy | [B3](#b3-srcinitpy-phải-để-rỗng) |
| 9 | 3 | `__all__ = ["health-router"]` gạch ngang, ruff không bắt | [B6](#b6-cái-bẫy-__all__-mà-linter-không-bắt) |
| 10 | 4 | `[tool.pytest.ini_options]` chèn giữa `[project]`, mất `dependencies` | [D1](#d1-toml-một-dòng-tên-bảng-kết-thúc-bảng-trước) |
| 11 | 4 | Test override chạy lúc import → không thể fail | [C2](#c2-dòng-ở-cấp-module-chạy-lúc-import) |
| 12 | 4 | `Depends(get_db)` trong `/health` không dùng tới | [E5](#e5-liveness-và-readiness-là-hai-thứ-khác-nhau) |
| 13 | 4 | Giữ cả `pytest-asyncio` lẫn `TestClient` — cấu hình chết | [F3](#f3-quyết-định-đã-đảo-giữ-testclient-bỏ-pytest-asyncio) |

**Xu hướng đáng chú ý:** lỗi bước 1 làm app không khởi động — đọc traceback là ra. Lỗi bước 4
khiến code **vẫn xanh, vẫn chạy**, chỉ lộ ra khi chạy đúng lệnh để hỏi. Độ khó tăng dần theo
đúng hướng cần.

---

## J. Checklist và lệnh verify

### Trước mỗi commit

```bash
uv run pytest              # xanh
uv run ruff check          # sạch
uv sync --dry-run          # phải là "Would make no changes"
docker compose ps          # cả hai container (healthy)
uv run uvicorn src.main:app --reload    # mở /docs, bấm thử ít nhất một endpoint
```

Mục cuối là mục hay bị bỏ nhất. Bước 1 đã commit với message *"buoc 1: khung du an chay duoc"*
trong khi app **không khởi động nổi** — chỉ cần mở `/docs` một lần là thấy.

### Lệnh chẩn đoán hay dùng

```bash
# App có import được không
uv run python -c "from src.main import app; print('OK')"

# Danh sách route thật (FastAPI mới bọc router trong _IncludedRouter,
# nên đọc từ OpenAPI schema mới chính xác)
uv run python -c "
from src.main import app
for p, ops in app.openapi()['paths'].items():
    for m in ops: print(m.upper(), p)"

# Cấu trúc TOML có đúng không
uv run python -c "
import tomllib; d = tomllib.load(open('pyproject.toml','rb'))
print(list(d['project'].keys()))"

# Compose: khối nào thuộc service nào
docker compose config

# Vì sao container unhealthy
docker inspect <ten_container> --format '{{range .State.Health.Log}}{{.ExitCode}} {{.Output}}{{end}}'

# App có thật sự chạm DB không
POSTGRES_PORT=9999 uv run pytest

# Có phụ thuộc nhầm nhóm dev không
uv sync --no-dev && uv run --no-dev python -c "import src.main; print('prod OK')" ; uv sync
```

### Tiến độ

Bước 1–4 xong. Đang ở **bước 5**: bảng `User` + migration đầu tiên có nội dung.
Lộ trình đầy đủ 16 bước: https://claude.ai/code/artifact/25c2c889-84b5-47cd-b9b0-6ea3a8675ddb

Ghi tiếp vào file này sau mỗi bước — mục I là bảng để thêm dòng, mục A–H là nơi thêm cơ chế mới.
