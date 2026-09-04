# Chương 4 — Dependency Injection

> **Mục tiêu:** hiểu `Depends` thật sự làm gì, dựng được `get_db` đúng cách, và biết ánh xạ 4
> loại provider + 3 injection scope của NestJS sang FastAPI.

---

## 4.1 `Depends` không phải DI container

Câu này quan trọng đến mức đáng lặp lại từ chương 2.

NestJS có một **container**: nó quét metadata lúc khởi động, dựng đồ thị phụ thuộc, khởi tạo
mọi provider theo đúng thứ tự, giữ instance trong bộ nhớ, rồi tiêm vào constructor.

FastAPI **không có gì như vậy**. `Depends(f)` chỉ nói đúng một câu:

> "Trước khi chạy hàm này, hãy gọi `f()`, và đưa kết quả vào tham số đó."

Không đăng ký, không đồ thị toàn cục, không vòng đời do framework quản lý. Nó là **hàm gọi
hàm**, chỉ khác ở chỗ FastAPI biết cách gọi hộ và biết dọn dẹp sau khi xong.

```python
from typing import Annotated
from fastapi import Depends


def get_pagination(skip: int = 0, limit: int = 20) -> dict:
    return {"skip": skip, "limit": min(limit, 100)}


@router.get("")
def list_assets(page: Annotated[dict, Depends(get_pagination)]):
    return service.list_assets(**page)
```

`skip` và `limit` của `get_pagination` **tự động trở thành query param của endpoint** và xuất
hiện trong `/docs`. Dependency không chỉ trả giá trị — nó *mở rộng chữ ký của endpoint*. Đây là
điểm không có tương đương ở Nest.

### Vì sao dùng `Annotated`

Hai cách viết tương đương về hành vi:

```python
def list_assets(page: dict = Depends(get_pagination)): ...              # cũ
def list_assets(page: Annotated[dict, Depends(get_pagination)]): ...    # nên dùng
```

`Annotated` hơn ở ba điểm:

1. **Tái sử dụng được**: `DbSession = Annotated[Session, Depends(get_db)]` rồi dùng khắp nơi.
2. **Không chiếm chỗ giá trị mặc định**, nên đặt được tham số có default sau nó.
3. **Hàm gọi trực tiếp được trong test** — `list_assets(page={"skip": 0})` chạy bình thường,
   trong khi cách cũ truyền vào một object `Depends`.

Tài liệu chính thức nói thẳng: *"Prefer to use the `Annotated` version if possible."*

Voxel định nghĩa các alias dùng chung ở một chỗ:

```python
# src/dependencies.py
from typing import Annotated
from fastapi import Depends
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .database import get_db

DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
```

Router chỉ còn:

```python
@router.get("")
def list_assets(db: DbSession, settings: AppSettings): ...
```

---

## 4.2 Dependency có `yield` — setup và teardown

Đây là cơ chế quan trọng nhất của cả chương.

```python
# src/database.py
def get_db():
    db = SessionLocal()
    try:
        yield db          # ← giá trị này được tiêm vào endpoint
    finally:
        db.close()        # ← chạy SAU KHI response đã sinh xong
```

**Trình tự thực thi cho một request:**

```
1. get_db() chạy tới yield        → mở session
2. endpoint chạy                  → dùng session
3. response được tạo và serialize → object ORM vẫn sống được ở bước này
4. phần sau yield chạy            → đóng session
5. response gửi đi
```

Bước 3 nằm **trước** bước 4 là chi tiết then chốt: response được serialize khi session còn mở,
nên lazy loading trong `response_model` vẫn hoạt động (chương 6 bàn kỹ vì sao *nên tránh* dựa
vào điều này).

**So với NestJS:** không có tương đương trực tiếp. Nest dùng `OnModuleDestroy` cho vòng đời
app, hoặc Interceptor cho vòng đời request. Dependency có `yield` gộp cả hai vai trò một cách
gọn hơn nhiều.

### Nên commit ở đâu?

Hai trường phái:

```python
# A) Commit trong dependency — tiện, nhưng che mờ ranh giới giao dịch
def get_db():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# B) Commit trong service — rõ ràng hơn, Voxel chọn cách này
def create_asset(db: Session, payload: AssetCreate) -> Asset:
    asset = Asset(**payload.model_dump())
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset
```

Cách B thắng vì **service quyết định đâu là ranh giới một giao dịch**. Một endpoint có thể gọi
ba service; cách A biến cả ba thành một transaction khổng lồ mà không ai chủ ý.

### Bẫy 4.1 — Ném `HTTPException` sau `yield` không có tác dụng

```python
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        if db.dirty:
            raise HTTPException(500, "Có thay đổi chưa commit")   # ← vô ích
```

Sau `yield`, response **đã sinh xong**. Ném `HTTPException` lúc này không đổi được response nữa
— nó chỉ tạo ra lỗi server 500 thô hoặc bị nuốt. Mọi kiểm tra ảnh hưởng tới response phải nằm
**trước** `yield`.

---

## 4.3 Sub-dependency và cache trong một request

Dependency gọi dependency khác, tuỳ ý sâu bao nhiêu tầng:

```python
# src/auth/dependencies.py
def get_token(authorization: Annotated[str | None, Header()] = None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise NotAuthenticatedError("Thiếu Bearer token")
    return authorization.removeprefix("Bearer ")


def get_current_user(db: DbSession, token: Annotated[str, Depends(get_token)]) -> User:
    payload = decode_token(token)
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise NotAuthenticatedError("Token không hợp lệ")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
```

```python
@router.post("/assets")
def create_asset(payload: AssetCreate, db: DbSession, user: CurrentUser): ...
```

**Cache mặc định trong phạm vi request:** nếu `get_current_user` xuất hiện ở 3 chỗ trong cùng
một request (endpoint + 2 dependency khác), FastAPI chỉ chạy nó **một lần** và tái dùng kết
quả. Không có nó, mỗi request sẽ query bảng `users` ba lần.

Tắt cache khi cần giá trị mới mỗi lần:

```python
def new_uuid() -> str:
    return str(uuid.uuid4())


@router.post("")
def create(a: Annotated[str, Depends(new_uuid, use_cache=False)],
           b: Annotated[str, Depends(new_uuid, use_cache=False)]):
    assert a != b       # với use_cache=True (mặc định) thì a == b
```

---

## 4.4 Dependency ở cấp router và cấp app — tương đương Guard

Khi dependency chỉ để **chặn**, không cần giá trị trả về:

```python
# Cả router yêu cầu đăng nhập
router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(get_current_user)],
)

# Hoặc cả app
app = FastAPI(dependencies=[Depends(verify_api_key)])

# Hoặc một endpoint
@router.delete("/{asset_id}", dependencies=[Depends(require_admin)])
def delete_asset(asset_id: int): ...
```

Đây là tương đương gần nhất với `@UseGuards(...)` của Nest. Dependency vẫn chạy đầy đủ; giá trị
trả về bị bỏ đi.

### Dependency có tham số — class có `__call__`

Nest viết `@Roles('admin')`. FastAPI không có decorator nhận tham số, nên dùng **class gọi
được**:

```python
# src/auth/dependencies.py
class RequireRole:
    def __init__(self, *roles: str) -> None:
        self.roles = set(roles)

    def __call__(self, user: CurrentUser) -> User:
        if user.role not in self.roles:
            raise PermissionDeniedError(
                f"Cần quyền {' hoặc '.join(sorted(self.roles))}", required=sorted(self.roles)
            )
        return user


require_seller = RequireRole("seller", "admin")
require_admin = RequireRole("admin")
```

```python
@router.post("", dependencies=[Depends(require_seller)])
def create_asset(payload: AssetCreate, db: DbSession): ...
```

**Cơ chế:** FastAPI kiểm tra callable bất kỳ, không riêng hàm. Với instance của class, nó đọc
chữ ký của `__call__` để biết cần tiêm gì (`user: CurrentUser`). `__init__` chạy **một lần lúc
import**, `__call__` chạy **mỗi request**. Đây chính là cách "truyền tham số cho dependency".

---

## 4.5 Ánh xạ Provider và Scope của NestJS

### Bốn kiểu provider

| NestJS | FastAPI | Ví dụ trong Voxel |
|---|---|---|
| `useClass` (mặc định) | `Depends(TheClass)` hoặc hàm factory | `Depends(RequireRole("admin"))` |
| `useValue` | hằng số module, hoặc `app.state.x` | `settings` |
| `useFactory` | hàm thường trả về giá trị | `get_settings()` |
| `useExisting` (bí danh) | gán biến: `alias = original` | `DbSession` |

```python
# useValue — hằng số cấp module, đơn giản nhất
ALLOWED_FORMATS = frozenset({"obj", "fbx", "glb", "blend"})

# useFactory + singleton
@lru_cache
def get_s3_client() -> Minio:
    s = get_settings()
    return Minio(s.minio_endpoint, s.minio_user, s.minio_password, secure=False)

S3Client = Annotated[Minio, Depends(get_s3_client)]
```

### Ba injection scope

| Nest scope | Ý nghĩa | Cách làm ở FastAPI |
|---|---|---|
| `DEFAULT` (singleton) | Một instance cho cả app | `@lru_cache` trên hàm factory |
| `REQUEST` | Một instance mỗi request | `Depends(f)` thường (mặc định) |
| `TRANSIENT` | Instance mới mỗi lần tiêm | `Depends(f, use_cache=False)` |

**Vì sao `@lru_cache` cho ra singleton:** lần gọi đầu chạy thân hàm và lưu kết quả; các lần sau
trả lại đúng object cũ. Với hàm không tham số, cache chỉ có một ô. `get_settings` của Voxel
dùng đúng cơ chế này — đọc `.env` một lần, không phải mỗi request.

```python
@lru_cache
def get_settings() -> Settings:
    return Settings()
```

Cạm bẫy tương ứng: singleton sống suốt đời process, nên **không được giữ thứ có state theo
request** (DB session, user hiện tại). Đó là lý do `get_db` **không** có `@lru_cache`.

### Vòng đời cấp app: `lifespan`

Với tài nguyên cần mở lúc khởi động và đóng lúc tắt (tương đương `OnModuleInit` /
`OnModuleDestroy`):

```python
from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app: FastAPI):
    # startup
    app.state.http = httpx.AsyncClient(timeout=10)
    yield
    # shutdown
    await app.state.http.aclose()


app = FastAPI(lifespan=lifespan)
```

`@app.on_event("startup")` / `("shutdown")` đã **deprecated**. Ngoài ra: khai báo `lifespan`
thì các handler `on_event` cũ **không chạy nữa** — hoặc dùng cái này, hoặc dùng cái kia, không
trộn.

---

## 4.6 `dependency_overrides` — thứ Nest phải dựng cả TestingModule mới có

```python
# tests/conftest.py
def fake_settings():
    return get_settings().model_copy(update={"app_name": "TestVoxel"})


@pytest.fixture
def override_settings():
    app.dependency_overrides[get_settings] = fake_settings
    yield
    app.dependency_overrides.clear()
```

`app.dependency_overrides` là một **dict thường**: khoá là hàm gốc, giá trị là hàm thay thế.
FastAPI tra dict này trước khi gọi dependency thật.

Đây là công cụ test mạnh nhất của FastAPI. Nest cần `Test.createTestingModule({...})
.overrideProvider(X).useValue(Y).compile()`; FastAPI cần một dòng gán dict.

Dùng nhiều nhất để thay DB thật bằng DB test:

```python
@pytest.fixture
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
```

### Bẫy 4.2 — Quên `clear()`

`app` là object **toàn cục dùng chung mọi test**. Override mà không dọn thì test sau kế thừa
override của test trước — biểu hiện là *test chạy riêng thì xanh, chạy cả bộ thì đỏ*, hoặc tệ
hơn: *đỏ khi đổi thứ tự test*. Luôn `clear()` trong phần teardown của fixture.

---

## 4.7 Kiểm chứng

```python
# tests/test_dependencies.py
def test_dependency_cache_trong_mot_request(client):
    """get_current_user chỉ được gọi 1 lần dù xuất hiện ở nhiều chỗ."""
    calls = []

    def counting_dep():
        calls.append(1)
        return "x"

    app.dependency_overrides[get_current_user] = counting_dep
    client.get("/api/v1/assets")
    app.dependency_overrides.clear()

    assert len(calls) == 1
```

```bash
uv run pytest -q
```

**Mutation test:** xoá dòng `app.dependency_overrides.clear()` trong `conftest.py` rồi chạy
`uv run pytest`. Nếu **vẫn xanh**, bộ test chưa đủ chặt — chưa có test nào phát hiện được
override rò rỉ. Nhớ hoàn nguyên.

---

## 4.8 Bẫy

### Bẫy 4.3 — `Depends` không hoạt động ngoài route

```python
# src/assets/service.py
def create_asset(payload: AssetCreate, db: Session = Depends(get_db)):   # ← SAI
    ...
```

Gọi `service.create_asset(payload)` trực tiếp thì `db` nhận **object `Depends`**, không phải
`Session`, và lỗi sẽ là `AttributeError: 'Depends' object has no attribute 'add'`.

`Depends` chỉ được FastAPI diễn giải ở **hàm endpoint và các dependency của nó**. Service nhận
`db: Session` như tham số thường; router lấy session rồi truyền xuống.

### Bẫy 4.4 — Giá trị mặc định là object mutable

```python
def get_filters(tags: list[str] = []) -> list[str]:      # ← bom hẹn giờ
```

`[]` được tạo **một lần lúc định nghĩa hàm** và dùng chung mọi request. Một request `append`
vào đó thì request sau thấy dữ liệu thừa. Dùng `Query(default_factory=list)` hoặc `None` rồi
xử lý trong thân hàm.

### Bẫy 4.5 — Dependency đồng bộ trong endpoint async

Dependency khai `def` (đồng bộ) được FastAPI chạy trên threadpool, kể cả khi endpoint là
`async def` — nên nó **không** chặn event loop. Nhưng dependency khai `async def` mà bên trong
gọi code chặn thì chặn thật. Quy tắc giống chương 1: hàm nào có I/O đồng bộ thì khai `def`.

---

## 4.9 Tự kiểm

1. `Depends` khác DI container của Nest ở điểm nào? Nêu một hệ quả thực tế.
2. Vì sao `get_settings` có `@lru_cache` còn `get_db` thì không?
3. Trình tự thực thi của dependency có `yield`: phần sau `yield` chạy trước hay sau khi response được serialize?
4. Muốn dependency nhận tham số (như `@Roles('admin')`) thì làm thế nào?
5. Quên `app.dependency_overrides.clear()` gây ra triệu chứng gì?

→ [Chương 5: SQLAlchemy 2.0 + PostgreSQL](05-sqlalchemy-postgres.md)
