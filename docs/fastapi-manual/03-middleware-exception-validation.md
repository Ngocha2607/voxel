# Chương 3 — Middleware, Exception & Validation

> **Mục tiêu:** thay 4 khối `try/except` lặp lại ở chương 2 bằng một handler đăng ký một lần;
> hiểu ba loại middleware và khi nào dùng loại nào.

NestJS có bốn thứ riêng biệt: **Middleware**, **Guard**, **Pipe**, **Exception Filter**, cộng
thêm **Interceptor**. FastAPI gộp chúng vào ba cơ chế:

| NestJS | FastAPI | Chương |
|---|---|---|
| Middleware | Middleware ASGI / `@app.middleware("http")` | 3.1 |
| Exception Filter | `@app.exception_handler(...)` | 3.2 |
| Pipe (validate) | Pydantic — tự động | 3.3 |
| Pipe (transform) | `Annotated[..., AfterValidator]` | 3.3 |
| Guard | `Depends` trả về hoặc ném lỗi | 4 |
| Interceptor | Middleware hoặc dependency có `yield` | 3.1 / 4 |

---

## 3.1 Middleware

### Ba cách viết, chọn cái nào

**Cách 1 — decorator, ngắn nhất:**

```python
# src/main.py
import time
import uuid

from fastapi import Request


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = str(uuid.uuid4())
    start = time.perf_counter()

    response = await call_next(request)

    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time"] = f"{elapsed_ms:.2f}ms"
    return response
```

**Cách 2 — class `BaseHTTPMiddleware`**, khi cần tham số cấu hình:

```python
# src/middleware.py
from starlette.middleware.base import BaseHTTPMiddleware


class TimingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, slow_threshold_ms: float = 500.0) -> None:
        super().__init__(app)
        self.slow_threshold_ms = slow_threshold_ms

    async def dispatch(self, request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed = (time.perf_counter() - start) * 1000
        if elapsed > self.slow_threshold_ms:
            logger.warning("Request chậm: %s %s — %.0fms", request.method, request.url.path, elapsed)
        return response


# src/main.py
app.add_middleware(TimingMiddleware, slow_threshold_ms=300)
```

**Cách 3 — ASGI thuần**, nhanh nhất, khó nhất:

```python
class RawASGIMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # ... thao tác trực tiếp với scope/receive/send
        await self.app(scope, receive, send)
```

**Chọn thế nào:** cách 1 cho hầu hết trường hợp. Cách 2 khi cần tham số. Cách 3 chỉ khi cách 1–2
gây vấn đề hiệu năng đo được — `BaseHTTPMiddleware` có chi phí thật (nó dựng thêm một
`anyio` task group cho mỗi request và buffer response).

### Middleware có sẵn cần biết

```python
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,   # KHÔNG dùng ["*"] khi allow_credentials=True
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["voxel.example.com", "*.voxel.example.com"])
```

### Thứ tự middleware — ngược với trực giác

```python
app.add_middleware(A)   # thêm trước
app.add_middleware(B)   # thêm sau
```

Request đi qua: **B → A → route**. Response đi ngược lại: **route → A → B**.

**Cơ chế:** mỗi `add_middleware` **bọc bên ngoài** stack hiện có, giống `middleware(app)` lồng
nhau. Cái thêm sau cùng nằm ngoài cùng nên chạm request trước tiên. Nest ngược lại — middleware
đăng ký theo thứ tự chạy. Nhớ nhầm chỗ này thì CORS đặt sai chỗ và không hiểu vì sao preflight
hỏng.

### Bẫy 3.1 — Middleware không bắt được exception của route

```python
@app.middleware("http")
async def catch_all(request, call_next):
    try:
        return await call_next(request)
    except Exception:
        return JSONResponse({"error": "oops"}, status_code=500)   # ← gần như không chạy
```

**Cơ chế:** Starlette đặt `ExceptionMiddleware` **bên trong cùng**, sát route. Mọi exception
route ném ra đã bị nó bắt và biến thành response trước khi tới middleware của bạn. Middleware
chỉ thấy exception khi `ExceptionMiddleware` cũng không xử lý nổi (hoặc lỗi xảy ra trong chính
middleware khác).

Muốn bắt lỗi toàn cục → dùng **exception handler** (mục 3.2), không phải middleware.

---

## 3.2 Exception handler — xoá đống `try/except`

Nhắc lại router chương 2:

```python
@router.get("/{asset_id}", response_model=AssetRead)
def get_asset(asset_id: int):
    try:
        return service.get_asset(asset_id)
    except AssetNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
```

Lặp lại ở 4 endpoint, và sẽ lặp ở 40 endpoint nữa. Thay bằng handler đăng ký một lần.

### Bước 1 — Lớp lỗi nền có sẵn mã HTTP

```python
# src/exceptions.py  (cấp gốc, dùng chung mọi domain)
from fastapi import status


class VoxelError(Exception):
    """Lớp cha của mọi lỗi nghiệp vụ trong Voxel."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "internal_error"

    def __init__(self, message: str, **context) -> None:
        self.message = message
        self.context = context
        super().__init__(message)


class NotFoundError(VoxelError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class ConflictError(VoxelError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


class PermissionDeniedError(VoxelError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "permission_denied"
```

### Bước 2 — Lỗi domain kế thừa lớp nền

```python
# src/assets/exceptions.py
from src.exceptions import ConflictError, NotFoundError


class AssetNotFound(NotFoundError):
    code = "asset_not_found"

    def __init__(self, asset_id: int) -> None:
        super().__init__(f"Không tìm thấy asset {asset_id}", asset_id=asset_id)


class DuplicateAssetTitle(ConflictError):
    code = "duplicate_asset_title"

    def __init__(self, title: str) -> None:
        super().__init__(f"Đã tồn tại asset với tiêu đề {title!r}", title=title)
```

### Bước 3 — Đăng ký handler một lần

```python
# src/main.py
from fastapi.responses import JSONResponse

from .exceptions import VoxelError


@app.exception_handler(VoxelError)
async def voxel_error_handler(request: Request, exc: VoxelError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "context": exc.context,
            }
        },
    )
```

**Cơ chế:** FastAPI dò handler theo **cây kế thừa (MRO)**. Đăng ký cho `VoxelError` là bắt được
mọi lớp con — `AssetNotFound`, `DuplicateAssetTitle`, và mọi lỗi domain viết sau này. Không phải
sửa `main.py` mỗi lần thêm loại lỗi mới.

### Bước 4 — Router gọn lại

```python
@router.get("/{asset_id}", response_model=AssetRead)
def get_asset(asset_id: int):
    return service.get_asset(asset_id)          # hết try/except


@router.post("", response_model=AssetRead, status_code=201)
def create_asset(payload: AssetCreate):
    return service.create_asset(payload)
```

Bốn khối `try/except` biến mất. Service ném lỗi domain, handler dịch sang HTTP. Tầng nào lo
việc tầng đó.

**So với NestJS:** đây chính xác là `@Catch(HttpException)` + `ExceptionFilter`, chỉ khác là
FastAPI không cần class filter, chỉ cần một hàm.

### Đổi định dạng lỗi 422 của Pydantic

Mặc định lỗi validate trả `{"detail": [...]}`, khác hẳn định dạng `{"error": {...}}` ở trên.
API không nhất quán thì client phải xử lý hai kiểu:

```python
from fastapi.exceptions import RequestValidationError


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "Dữ liệu gửi lên không hợp lệ",
                "fields": [
                    {
                        "field": ".".join(str(p) for p in err["loc"][1:]),
                        "message": err["msg"],
                        "type": err["type"],
                    }
                    for err in exc.errors()
                ],
            }
        },
    )
```

`err["loc"]` có dạng `("body", "price")`; cắt phần tử đầu để client thấy `"price"` thay vì
`"body.price"`.

### Bẫy 3.2 — `HTTPException` không đi qua handler của bạn

`HTTPException` được `ExceptionMiddleware` xử lý riêng bằng handler mặc định. Muốn thống nhất
định dạng, ghi đè nó luôn:

```python
from fastapi.exceptions import HTTPException as FastAPIHTTPException


@app.exception_handler(FastAPIHTTPException)
async def http_exception_handler(request: Request, exc: FastAPIHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": "http_error", "message": exc.detail}},
        headers=getattr(exc, "headers", None),
    )
```

Nhớ giữ `headers` — nếu bỏ, header `WWW-Authenticate` của lỗi 401 mất, và luồng OAuth2 hỏng
(chương 7).

---

## 3.3 Validation — Pydantic thay cho Pipes

Nest cần `ValidationPipe` bật thủ công ở `main.ts`:

```typescript
app.useGlobalPipes(new ValidationPipe({ whitelist: true, transform: true }));
```

FastAPI **không có bước này**. Validate luôn bật, vì nó là hệ quả của việc đọc type hint. Không
có cách tắt.

### Ba tầng validate

**Tầng 1 — kiểu và ràng buộc, khai báo:**

```python
from pydantic import Field

price: Decimal = Field(ge=0, decimal_places=2)
title: str = Field(min_length=3, max_length=120)
email: EmailStr                                    # cần email-validator
tags: list[str] = Field(default_factory=list, max_length=10)
```

**Tầng 2 — `field_validator`, kiểm tra một trường:**

```python
from pydantic import field_validator


class AssetCreate(AssetBase):
    @field_validator("title")
    @classmethod
    def title_khong_duoc_toan_khoang_trang(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("title không được toàn khoảng trắng")
        return cleaned          # giá trị trả về THAY THẾ giá trị gốc — đây là "transform pipe"
```

**Tầng 3 — `model_validator`, kiểm tra nhiều trường liên quan nhau:**

```python
from pydantic import model_validator


class AssetCreate(AssetBase):
    @model_validator(mode="after")
    def kiem_tra_gia_va_giay_phep(self):
        if self.license == "cc0" and self.price > 0:
            raise ValueError("Model giấy phép CC0 phải miễn phí")
        return self
```

`mode="after"` chạy sau khi từng trường đã validate xong (nên `self.price` chắc chắn là
`Decimal` hợp lệ). `mode="before"` chạy trên dữ liệu thô — dùng khi cần chuẩn hoá input trước,
ví dụ nhận cả `"12.5"` lẫn `12.5`.

### Validator tái dùng bằng `Annotated`

Cách gọn nhất khi một quy tắc dùng ở nhiều schema:

```python
from typing import Annotated
from pydantic import AfterValidator


def _must_be_slug(v: str) -> str:
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", v):
        raise ValueError("phải là slug: chỉ chữ thường, số và dấu gạch ngang")
    return v


Slug = Annotated[str, AfterValidator(_must_be_slug)]


class AssetCreate(AssetBase):
    slug: Slug                    # dùng lại ở CategoryCreate, CollectionCreate...
```

Đây là tương đương gần nhất với **custom Pipe** của Nest, nhưng gắn vào *kiểu* chứ không vào
*tham số*, nên đi theo dữ liệu tới mọi nơi.

### Chặn trường lạ — tương đương `whitelist: true`

```python
class AssetCreate(AssetBase):
    model_config = ConfigDict(extra="forbid")
```

| `extra=` | Client gửi trường lạ thì |
|---|---|
| `"ignore"` (mặc định) | Bỏ qua im lặng |
| `"forbid"` | Trả 422 |
| `"allow"` | Giữ lại trong model |

Với schema **input**, `"forbid"` gần như luôn đúng: nó biến lỗi gõ nhầm tên trường (`titel`)
từ "im lặng mất dữ liệu" thành "422 chỉ đúng chỗ sai".

---

## 3.4 Rate limit và security header

Hai thứ cùng thuộc tầng middleware, cùng bị bỏ quên cho tới khi có sự cố.

### Rate limit

FastAPI **không có sẵn**. Nest có `@nestjs/throttler`; ở đây dùng `slowapi`:

```bash
uv add slowapi
```

```python
# src/limiter.py
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address, default_limits=["300/minute"])
```

```python
# src/main.py
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
```

```python
@router.post("/login")
@limiter.limit("5/minute")
def login(request: Request, form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession):
    ...
```

Ba chi tiết bắt buộc, sai một cái là im lặng không có tác dụng:

1. **`request: Request` phải có trong chữ ký endpoint.** `slowapi` lấy IP từ đó. Thiếu thì lỗi
   lúc chạy.
2. **Decorator route nằm TRÊN `@limiter.limit`.** Ngược lại thì giới hạn không được áp.
3. **Đằng sau proxy phải đổi `key_func`** — nếu không, mọi request trông như đến từ **một** IP
   (chính nginx), và một người dùng làm cả hệ thống bị chặn:

```python
def client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    return forwarded.split(",")[0].strip() if forwarded else get_remote_address(request)

limiter = Limiter(key_func=client_ip)
```

Chỉ tin `X-Forwarded-For` khi app **chỉ** nhận kết nối từ proxy của bạn (chương 12) — header
này client tự đặt được.

Mức giới hạn nên khác nhau theo mức độ tốn kém của endpoint:

| Endpoint | Giới hạn | Vì sao |
|---|---|---|
| `POST /auth/login` | 5/phút | Chống dò mật khẩu |
| `POST /auth/2fa/verify` | 5/phút | Mã 6 số chỉ có 1 triệu khả năng |
| `POST /auth/forgot-password` | 3/giờ | Chống spam hộp thư người khác |
| `POST /auth/register` | 10/giờ | Chống tạo tài khoản hàng loạt |
| `GET /assets` | 300/phút | Duyệt bình thường |
| Endpoint gọi LLM | 20/giờ | Mỗi lời gọi tốn tiền thật |

Mặc định `slowapi` đếm trong bộ nhớ tiến trình — **4 worker nghĩa là giới hạn thật cao gấp 4
lần**, đúng vấn đề của `ConnectionManager` ở chương 14. Dùng chung Redis để đếm:

```python
limiter = Limiter(key_func=client_ip, storage_uri=settings.redis_url)
```

### Security header

Mấy dòng này rẻ nhất trong cả cuốn sách:

```python
# src/middleware.py
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}


@app.middleware("http")
async def them_security_header(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    if get_settings().is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response
```

| Header | Chặn được gì |
|---|---|
| `X-Content-Type-Options: nosniff` | Trình duyệt đoán kiểu file — một file người dùng tải lên bị chạy như HTML/JS |
| `X-Frame-Options: DENY` | Clickjacking: nhúng trang của bạn vào iframe rồi lừa bấm |
| `Referrer-Policy` | Rò URL (kèm token trên query string — Bẫy 20.2) sang bên thứ ba |
| `Strict-Transport-Security` | Hạ cấp HTTPS về HTTP |

`HSTS` **chỉ bật trên production**: bật ở local sẽ khiến trình duyệt nhớ và ép `https://localhost`
trong nhiều tháng, rất khó gỡ.

API thuần JSON thì chưa cần `Content-Security-Policy` — nhưng nếu phục vụ `/docs` ra Internet
thì có, và nhớ rằng Swagger UI tải script từ CDN (Bẫy 10.4).

---

## 3.5 Kiểm chứng

```bash
# 1. Header do middleware thêm
curl -i http://127.0.0.1:8000/api/v1/health | grep -i "x-request-id\|x-process-time"

# 2. Lỗi domain đi qua handler — mong đợi 404 với body {"error": {...}}
curl -s http://127.0.0.1:8000/api/v1/assets/999 | python -m json.tool

# 3. Lỗi validate — mong đợi 422 với body {"error": {"fields": [...]}}
curl -s -X POST http://127.0.0.1:8000/api/v1/assets \
  -H "Content-Type: application/json" -d '{"title":"ab"}' | python -m json.tool

# 4. Trường lạ bị chặn (nếu bật extra="forbid")
curl -s -X POST http://127.0.0.1:8000/api/v1/assets \
  -H "Content-Type: application/json" \
  -d '{"title":"Cây thông","price":"1.00","format":"glb","polygon_count":10,"hacker":"x"}'
```

**Mutation test cho handler** — cách duy nhất biết handler thật sự chạy:

```python
# Tạm sửa src/main.py: đổi status_code=exc.status_code thành status_code=418
# Chạy lại lệnh 2. Nếu vẫn thấy 404 → handler KHÔNG chạy, một cái gì đó đã bắt lỗi trước.
# Nhớ hoàn nguyên.
```

---

## 3.6 Bẫy

### Bẫy 3.3 — `BaseHTTPMiddleware` và `BackgroundTasks`

`BaseHTTPMiddleware` đọc hết response body trước khi trả về. Với `StreamingResponse` lớn
(chương B — tải file model 3D), nó **nạp toàn bộ file vào RAM**. Middleware ASGI thuần không có
vấn đề này. Nếu Voxel serve file trực tiếp, kiểm tra chỗ này trước khi lên production.

### Bẫy 3.4 — CORS đặt sau middleware ném lỗi

Nếu một middleware khác ném exception trước khi `CORSMiddleware` kịp thêm header, trình duyệt
báo lỗi CORS trong khi lỗi thật là 500. Thêm `CORSMiddleware` **sau cùng** (để nó nằm ngoài
cùng) là cách an toàn.

### Bẫy 3.5 — `raise ValueError` trong validator, không phải `HTTPException`

```python
@field_validator("title")
@classmethod
def check(cls, v):
    raise HTTPException(400, "sai")      # ← SAI
    raise ValueError("sai")              # ← đúng
```

Pydantic chỉ hiểu `ValueError` / `AssertionError`; nó gom lại thành 422 có cấu trúc. Ném
`HTTPException` từ trong validator khiến lỗi thoát ra ngoài vòng validate, mất thông tin
`loc`, và Pydantic có thể bọc nó thành lỗi khó đọc.

---

## 3.7 Tự kiểm

1. `app.add_middleware(A)` rồi `app.add_middleware(B)` — request chạm cái nào trước? Vì sao?
2. Vì sao `try/except` trong middleware không bắt được lỗi route ném ra?
3. Đăng ký handler cho `VoxelError` thì `AssetNotFound` có được bắt không? Cơ chế nào?
4. Trong `field_validator` phải ném loại exception nào, và vì sao không phải `HTTPException`?

→ [Chương 4: Dependency Injection](04-dependency-injection.md)
