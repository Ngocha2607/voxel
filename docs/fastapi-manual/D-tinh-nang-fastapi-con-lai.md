# Phụ lục D — Các tính năng FastAPI còn lại

> Những mục trong [Advanced User Guide](https://fastapi.tiangolo.com/advanced/) mà Voxel không
> dùng tới nên không có chương riêng — nhưng bạn sẽ gặp trong dự án khác. Mỗi mục: cú pháp tối
> thiểu, khi nào dùng, và cái bẫy của nó.
>
> Bảng đối chiếu đầy đủ 31 mục ↔ chương trong sách nằm ở [mục D.18](#d18-đối-chiếu-toàn-bộ-advanced-user-guide).

---

## D.1 Cookie trong response

Hai cách, khác nhau ở chỗ có bị `response_model` lọc hay không.

```python
from fastapi import Response

@router.post("/login-cookie")
def login_cookie(response: Response, db: DbSession):
    token = create_access_token(...)
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,        # JS không đọc được → chống XSS
        secure=True,          # chỉ gửi qua HTTPS
        samesite="lax",       # chống CSRF ở mức cơ bản
        max_age=1800,
        path="/",
    )
    return {"status": "ok"}       # vẫn đi qua response_model bình thường
```

```python
from fastapi.responses import JSONResponse

@router.post("/login-cookie-2")
def login_cookie_2():
    response = JSONResponse(content={"status": "ok"})
    response.set_cookie(key="access_token", value="...", httponly=True)
    return response               # KHÔNG qua response_model — bạn tự chịu trách nhiệm hình dạng
```

Cách 1 gọn hơn và giữ được validate response. Cách 2 khi cần kiểm soát toàn bộ response.

`response: Response` **dùng được cả trong dependency** — tiện cho việc gia hạn cookie ở một chỗ
duy nhất.

> **Bẫy:** thiếu `httponly=True` là mở cửa cho XSS đọc token (Bẫy 7.8). Có cookie thì phải có
> chống CSRF: `samesite="lax"` chặn phần lớn, nhưng thao tác đổi tiền vẫn nên có CSRF token
> riêng. Và `secure=True` khiến cookie **không hoạt động trên `http://localhost`** — đặt theo
> `settings.is_production`.

---

## D.2 Đổi status code động

```python
from fastapi import Response, status

@router.put("/collections/{slug}", status_code=200)
def upsert_collection(slug: str, payload: CollectionUpsert, response: Response, db: DbSession):
    collection, vua_tao = service.upsert(db, slug, payload)
    if vua_tao:
        response.status_code = status.HTTP_201_CREATED
    return collection
```

Đúng cho `PUT` kiểu upsert: 201 khi tạo mới, 200 khi cập nhật. `response_model` vẫn chạy bình
thường.

---

## D.3 Trả `Response` trực tiếp

```python
from fastapi.responses import JSONResponse, Response

@router.get("/assets/{asset_id}/manifest")
def manifest(asset_id: int, db: DbSession):
    data = service.build_manifest(db, asset_id)
    return JSONResponse(content=data, headers={"X-Manifest-Version": "2"})


@router.get("/health/lite")
def health_lite():
    return Response(status_code=204)      # không body
```

> **Bẫy:** FastAPI trả nguyên object đó — **bỏ qua `response_model`**, bỏ qua việc chuyển đổi
> kiểu. `datetime` và `Decimal` trong `content` sẽ ném `TypeError` vì `json.dumps` không hiểu
> chúng. Tự chuyển trước, hoặc dùng `jsonable_encoder(data)`.

---

## D.4 Lớp response khác

| Lớp | Dùng cho | Ghi chú |
|---|---|---|
| `JSONResponse` | mặc định | |
| `ORJSONResponse` | JSON lớn, cần nhanh | cần `uv add orjson` |
| `HTMLResponse` | trả HTML | |
| `PlainTextResponse` | text, `/metrics` | |
| `RedirectResponse` | chuyển hướng | dùng ở [B.6](B-upload-file-minio.md) cho presigned URL |
| `StreamingResponse` | SSE, dữ liệu dài | dùng ở [22.6](22-tich-hop-llm.md) |
| `FileResponse` | gửi file từ đĩa | tự đặt `Content-Disposition` |

```python
from fastapi.responses import ORJSONResponse

app = FastAPI(default_response_class=ORJSONResponse)      # cho cả app

@router.get("/assets", response_class=ORJSONResponse)      # hoặc từng endpoint
def list_assets(): ...
```

`response_class` chỉ đổi **cách serialize**; `response_model` vẫn lọc trường như thường. Khác
với D.3 ở chỗ đó.

> **Bẫy:** `FileResponse` phục vụ file từ **đĩa của server**. Với Voxel, file model 3D nằm trên
> MinIO nên phải dùng presigned URL, không phải cái này ([B.1](B-upload-file-minio.md)).

---

## D.5 Nhiều status code trong một endpoint

```python
@router.put(
    "/orders/{order_id}/pay",
    response_model=OrderRead,
    responses={
        202: {"model": OrderRead, "description": "Đang chờ cổng thanh toán xác nhận"},
        409: {"model": ErrorResponse, "description": "Đơn đã thanh toán"},
    },
)
def pay(order_id: int, response: Response, db: DbSession):
    order, cho_xac_nhan = service.pay(db, order_id)
    if cho_xac_nhan:
        response.status_code = 202
    return order
```

`responses={}` là phần **tài liệu** ([10.2](10-openapi-swagger.md)); `response.status_code` là
phần **hành vi** (D.2). Cần cả hai — khai một cái thôi thì tài liệu và thực tế lệch nhau.

---

## D.6 Header trong response

```python
@router.get("/assets")
def list_assets(response: Response, db: DbSession):
    items, total = service.list_assets(db)
    response.headers["X-Total-Count"] = str(total)
    response.headers["Access-Control-Expose-Headers"] = "X-Total-Count"
    return items
```

> **Bẫy:** trình duyệt **không cho JS đọc** header tuỳ biến trong request cross-origin nếu
> thiếu `Access-Control-Expose-Headers`. Frontend sẽ thấy header "biến mất" trong khi `curl`
> vẫn thấy. Khai trong `CORSMiddleware(expose_headers=[...])` là gọn hơn ([3.1](03-middleware-exception-validation.md)).

---

## D.7 `openapi_extra`

Ghi thêm hoặc ghi đè phần OpenAPI mà FastAPI tự sinh.

```python
# Thêm extension riêng
@router.get("/assets", openapi_extra={"x-ratelimit": "300/minute"})
def list_assets(): ...
```

```python
# Khai schema body bằng tay khi endpoint đọc BYTE THÔ
@router.post(
    "/webhooks/payment",
    openapi_extra={
        "requestBody": {
            "content": {"application/json": {"schema": PaymentEvent.model_json_schema()}},
            "required": True,
        }
    },
)
async def nhan_webhook(request: Request):
    raw = await request.body()
    ...
```

Trường hợp thứ hai chính là thứ chương [26](26-webhook-thanh-toan.md) cần: `request: Request`
làm OpenAPI mất hình dạng body, `openapi_extra` trả lại nó. Cùng cách này dùng được cho body
không phải JSON (YAML, protobuf).

---

## D.8 Webhooks và Callbacks trong OpenAPI

**Cả hai chỉ sinh tài liệu. Không cái nào tạo route thật.**

```python
# Mô tả webhook Voxel GỬI ĐI
@app.webhooks.post("asset-sold")
def asset_sold(body: AssetSoldEvent):
    """Gửi POST tới URL người bán đăng ký khi model của họ bán được."""
```

```python
# Mô tả API mà BÊN THỨ BA phải hiện thực để nhận callback
callback_router = APIRouter()


@callback_router.post("{$callback_url}/asset-sold/{$request.body.asset_id}")
def asset_sold_callback(body: AssetSoldEvent) -> CallbackAck:
    pass          # thân hàm không bao giờ chạy


@router.post("/webhook-subscriptions", callbacks=callback_router.routes)
def subscribe(payload: SubscriptionCreate, callback_url: HttpUrl): ...
```

| | `app.webhooks` | `callbacks=` |
|---|---|---|
| Mô tả | Sự kiện của **cả hệ thống**, người dùng đăng ký qua dashboard | Callback gắn với **một endpoint cụ thể**, URL truyền vào lúc gọi |
| Đường dẫn | Tên sự kiện (`"asset-sold"`), không phải path | Biểu thức OpenAPI 3 (`{$callback_url}`, `{$request.body.id}`) |
| Truyền vào | decorator riêng | `callbacks=router.routes` (**`.routes`**, không phải router) |

Logic gửi thật — lưu URL, ký, gửi, thử lại — bạn tự viết, xem [26.11](26-webhook-thanh-toan.md).

---

## D.9 Sub-application (mount)

```python
v2 = FastAPI(title="Voxel API v2")


@v2.get("/assets")
def list_assets_v2(): ...


app.mount("/v2", v2)          # /v2/assets, và /v2/docs riêng
```

Mỗi sub-app có `/docs` và `/openapi.json` **riêng biệt** — đó là lý do chính để dùng nó: tách
hẳn tài liệu của hai phiên bản API.

> **Bẫy:** sub-app tự nhận `root_path` từ đường dẫn mount, nhưng nếu còn nằm sau reverse proxy
> nữa thì phải khai thêm ([12.5](12-deploy.md)). Với việc chỉ chia nhóm endpoint,
> `APIRouter(prefix=...)` đơn giản hơn nhiều — chỉ mount khi thật sự cần hai app độc lập.

---

## D.10 Nhúng ứng dụng WSGI (Flask / Django)

```python
from fastapi.middleware.wsgi import WSGIMiddleware
from flask import Flask

flask_app = Flask(__name__)


@flask_app.route("/legacy")
def legacy():
    return "Trang cũ"


app.mount("/legacy", WSGIMiddleware(flask_app))
```

Dùng khi chuyển dần một hệ cũ sang FastAPI: phần mới viết FastAPI, phần cũ giữ nguyên, chung một
tiến trình. Không có nhu cầu nào như vậy ở Voxel.

> **Bẫy:** ứng dụng WSGI là **đồng bộ**; mọi request vào đó chạy trên threadpool. Đừng mount
> phần chịu tải cao.

---

## D.11 HTTP Basic Auth

```python
import secrets

from fastapi.security import HTTPBasic, HTTPBasicCredentials

security = HTTPBasic()


def kiem_tra_basic(creds: Annotated[HTTPBasicCredentials, Depends(security)]) -> str:
    s = get_settings()
    ok_user = secrets.compare_digest(creds.username, s.metrics_user)
    ok_pass = secrets.compare_digest(creds.password, s.metrics_password.get_secret_value())
    if not (ok_user and ok_pass):
        raise HTTPException(401, "Sai thông tin", headers={"WWW-Authenticate": "Basic"})
    return creds.username


@router.get("/metrics", dependencies=[Depends(kiem_tra_basic)], include_in_schema=False)
def metrics(): ...
```

Hợp cho **endpoint vận hành nội bộ** — `/metrics`, trang trạng thái — nơi không muốn dựng cả
luồng JWT. Không dùng cho người dùng thật: trình duyệt hiện hộp thoại xấu và không đăng xuất
được.

`secrets.compare_digest` vì đúng lý lẽ ở [26.3](26-webhook-thanh-toan.md): so sánh chuỗi thường
rò rỉ thông tin qua thời gian phản hồi. **Phải kiểm tra cả hai** trước khi kết luận, đừng
`if not ok_user: raise` sớm.

---

## D.12 Templates (Jinja2Templates)

```python
from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory="src/templates")


@router.get("/xin-chao", response_class=HTMLResponse)
def trang_chao(request: Request):
    return templates.TemplateResponse(
        request=request, name="chao.html", context={"ten": "Hà"}
    )
```

Tham số `request` là **bắt buộc** — Jinja2Templates cần nó để dựng URL và flash message.

Voxel là API thuần, frontend riêng, nên không dùng. Chương [20](20-email-khoi-phuc-tai-khoan.md)
có dùng Jinja2 nhưng là `Environment` trực tiếp cho **email**, không phải `Jinja2Templates` cho
HTTP response — hai việc khác nhau.

---

## D.13 Dataclasses

```python
from dataclasses import dataclass, field

from pydantic.dataclasses import dataclass as pdataclass


@dataclass
class AssetOut:                       # dataclass chuẩn — dùng được làm response_model
    id: int
    title: str
    tags: list[str] = field(default_factory=list)


@pdataclass
class AssetIn:                        # dataclass của Pydantic — CÓ validate
    title: str
    price: Decimal
```

`@dataclass` chuẩn của Python dùng được ở `response_model`, nhưng **không có** `Field(ge=...)`,
`model_config`, `field_validator`, `model_dump(exclude_unset=True)` — tức mất gần hết những gì
sách này dựa vào từ chương 2. `pydantic.dataclasses.dataclass` có validate nhưng vẫn thiếu phần
lớn API của `BaseModel`.

Dùng khi phải tích hợp với code đã có sẵn dataclass. Với code mới thì `BaseModel`.

---

## D.14 Bytes trong JSON bằng Base64

```python
class ThumbnailIn(BaseModel):
    model_config = {"val_json_bytes": "base64"}       # giải mã khi NHẬN
    asset_id: int
    data: bytes


class ThumbnailOut(BaseModel):
    model_config = {"ser_json_bytes": "base64"}       # mã hoá khi TRẢ
    asset_id: int
    data: bytes
```

```
POST {"asset_id": 1, "data": "aGVsbG8="}     → body.data == b"hello"
```

JSON chỉ chứa được chuỗi UTF-8, không chứa byte thô — nên nhị phân phải qua Base64, và tốn thêm
~33% dung lượng.

> **Chỉ dùng khi buộc phải nhét nhị phân vào JSON.** Với ảnh và file model 3D, `UploadFile`
> hoặc presigned URL ([Phụ lục B](B-upload-file-minio.md)) đúng hơn nhiều. Trường hợp hợp lý:
> thumbnail nhỏ nhúng cùng metadata trong một request duy nhất.

---

## D.15 `strict_content_type`

**Bật mặc định từ FastAPI 0.132.0.** Body JSON phải kèm `Content-Type: application/json` mới
được parse.

```python
app = FastAPI(strict_content_type=False)      # tắt — chỉ khi có client cũ không gửi header
```

Vì sao nó tồn tại: trình duyệt **miễn preflight CORS** cho một số request không có
`Content-Type`, nên trang web của kẻ tấn công gửi được POST tới API nội bộ của bạn. Với API
không xác thực chạy trong mạng nội bộ, đó là lỗ hổng CSRF thật.

Voxel ghim `fastapi>=0.141.1` nên **đang bật rồi** — không phải làm gì. Chỉ cần biết nó tồn tại
để nếu một ngày client cũ gửi JSON không kèm header và bị từ chối, bạn biết ngay chỗ nào.

---

## D.16 Kiểu Python: `X | None` vs `Optional` vs `Union`

```python
name: str | None                    # ✅ Python 3.10+, sách này dùng xuyên suốt
name: Union[str, None]              # tương đương, cần khi không viết được `|`
name: Optional[str]                 # tương đương, NÊN TRÁNH — xem bên dưới
```

`Optional[str]` **không** có nghĩa "tham số này tuỳ chọn". Nó chỉ có nghĩa "giá trị có thể là
`None`". Tham số vẫn **bắt buộc** nếu không có giá trị mặc định:

```python
def f(name: Optional[str]): ...
f()              # ❌ lỗi — vẫn thiếu tham số
f(name=None)     # ✅
```

Chính sự nhầm lẫn đó là lý do tài liệu FastAPI khuyên dùng `Union[X, None]` thay `Optional[X]`,
và `X | None` khi được. Chỗ vẫn cần dạng `Union`: khi truyền kiểu vào tham số chứ không phải
annotation, ví dụ `response_model=Union[AssetRead, ErrorResponse]`.

---

## D.17 Async test

```python
import pytest
from httpx import ASGITransport, AsyncClient


@pytest.mark.anyio
async def test_health():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/api/v1/health")
    assert r.status_code == 200
```

Voxel **không dùng** cách này, và [13.2](13-testing.md) giải thích: toàn bộ code là đồng bộ nên
`async def test_` không đổi lấy được gì ngoài một lớp phức tạp. Cần nó khi bản thân code là
async — ví dụ test hàm Beanie ở [chương 11](11-mongodb-beanie.md), nơi sách dùng
`pytest-asyncio` với `asyncio_mode = "auto"`.

---

## D.18 Đối chiếu toàn bộ Advanced User Guide

31 mục của [fastapi.tiangolo.com/advanced](https://fastapi.tiangolo.com/advanced/), tra ngày
04/09/2026:

| # | Mục Advanced Guide | Trong sách |
|---|---|---|
| 1 | Stream Data | [22.6](22-tich-hop-llm.md) — SSE cho chat |
| 2 | Path Operation Advanced Configuration | [10.5](10-openapi-swagger.md) + [D.7](#d7-openapi_extra) |
| 3 | Additional Status Codes | [D.5](#d5-nhiều-status-code-trong-một-endpoint) |
| 4 | Return a Response Directly | [D.3](#d3-trả-response-trực-tiếp) |
| 5 | Custom Response | [D.4](#d4-lớp-response-khác) |
| 6 | Additional Responses in OpenAPI | [10.2](10-openapi-swagger.md) |
| 7 | Response Cookies | [D.1](#d1-cookie-trong-response) |
| 8 | Response Headers | [3.4](03-middleware-exception-validation.md) + [D.6](#d6-header-trong-response) |
| 9 | Response - Change Status Code | [D.2](#d2-đổi-status-code-động) |
| 10 | Advanced Dependencies | [4.4](04-dependency-injection.md) — class có `__call__` |
| 11 | Advanced Security → OAuth2 scopes | **[Chương 25](25-oauth2-scopes.md)** |
| 11 | Advanced Security → HTTP Basic Auth | [D.11](#d11-http-basic-auth) |
| 12 | Using the Request Directly | [3.4](03-middleware-exception-validation.md), [26.2](26-webhook-thanh-toan.md) |
| 13 | Using Dataclasses | [D.13](#d13-dataclasses) |
| 14 | Advanced Middleware | [3.1](03-middleware-exception-validation.md) |
| 15 | Sub Applications - Mounts | [D.9](#d9-sub-application-mount) |
| 16 | Behind a Proxy | [12.5](12-deploy.md) |
| 17 | Templates | [D.12](#d12-templates-jinja2templates) |
| 18 | WebSockets | [Chương 14](14-websocket.md) |
| 19 | Lifespan Events | [4.5](04-dependency-injection.md), [11.5](11-mongodb-beanie.md) |
| 20 | Testing WebSockets | [14.7](14-websocket.md) |
| 21 | Testing Events: lifespan | [13.3](13-testing.md) — Bẫy 13.1 |
| 22 | Testing Dependencies with Overrides | [4.6](04-dependency-injection.md), [13.3](13-testing.md) |
| 23 | Async Tests | [D.17](#d17-async-test) + [13.2](13-testing.md) (lý do không dùng) |
| 24 | Settings and Environment Variables | [Chương 9](09-configuration.md) |
| 25 | OpenAPI Callbacks | [D.8](#d8-webhooks-và-callbacks-trong-openapi) |
| 26 | OpenAPI Webhooks | [D.8](#d8-webhooks-và-callbacks-trong-openapi), [26.11](26-webhook-thanh-toan.md) |
| 27 | Including WSGI | [D.10](#d10-nhúng-ứng-dụng-wsgi-flask--django) |
| 28 | Generating SDKs | [10.6](10-openapi-swagger.md) |
| 29 | Advanced Python Types | [D.16](#d16-kiểu-python-x--none-vs-optional-vs-union) |
| 30 | JSON with Bytes as Base64 | [D.14](#d14-bytes-trong-json-bằng-base64) |
| 31 | Strict Content-Type Checking | [D.15](#d15-strict_content_type) |

Toàn bộ 31 mục đã có chỗ. Ngược lại, phần lớn nội dung sách này **không** nằm trong Advanced
Guide — cấu trúc dự án theo domain, Alembic, N+1, Celery, mypy/CI, Docker nhiều tầng, MinIO,
GraphQL, AI và eval. Hai tài liệu bù nhau: Advanced Guide tra **tính năng framework**, sách này
đi theo **một dự án**.
