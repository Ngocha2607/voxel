# Chương 10 — Tài liệu API với OpenAPI

> **Mục tiêu:** biến `/docs` từ "trang tự sinh trông cũng được" thành tài liệu thật sự dùng
> được — có ví dụ, có mã lỗi, có nút Authorize chạy đúng.

Sách Nest có cả một chương cài `@nestjs/swagger`, thêm `@ApiProperty()` vào từng field, bật
plugin trong `nest-cli.json`. FastAPI **không có bước nào trong số đó**: OpenAPI sinh sẵn từ
type hint. Chương này nói về phần *còn lại* — những gì type hint không tự suy ra được.

---

## 10.1 Ba đường dẫn có sẵn

| Đường dẫn | Là gì |
|---|---|
| `/docs` | Swagger UI — thử API trực tiếp |
| `/redoc` | ReDoc — đọc dễ hơn, không thử được |
| `/openapi.json` | Đặc tả gốc — thứ sinh ra hai cái trên |

`/openapi.json` mới là sản phẩm thật. Từ nó sinh được client TypeScript, collection Postman,
mock server, test hợp đồng.

```python
app = FastAPI(
    title="Voxel API",
    version=settings.version,
    summary="Sàn giao dịch model 3D",
    description="""
API của Voxel.

## Phân quyền
* **buyer** — mua và tải model
* **seller** — đăng bán model của mình
* **admin** — toàn quyền
""",
    docs_url="/docs" if settings.debug else None,      # ẩn trên production
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
    contact={"name": "Voxel Team", "email": "dev@voxel.example"},
    license_info={"name": "MIT"},
)
```

`description` nhận **Markdown** và hiển thị ngay đầu trang docs.

### Bẫy 10.1 — Ẩn `/docs` mà quên `/openapi.json`

Đặt `docs_url=None` nhưng để `openapi_url` mặc định thì đặc tả **vẫn công khai** — ai cũng tải
được toàn bộ danh sách endpoint. Ẩn thì ẩn cả ba.

Mà thật ra: ẩn docs là *security through obscurity*, không phải bảo mật. Nó chỉ có ích để giảm
bề mặt bị dò. Endpoint vẫn phải tự bảo vệ bằng xác thực.

---

## 10.2 Metadata cho endpoint

```python
@router.post(
    "",
    response_model=AssetRead,
    status_code=status.HTTP_201_CREATED,
    summary="Đăng bán một model 3D",
    description="Tạo asset mới thuộc sở hữu của người dùng đang đăng nhập. Cần quyền `seller`.",
    response_description="Asset vừa tạo",
    responses={
        403: {"model": ErrorResponse, "description": "Không đủ quyền"},
        409: {"model": ErrorResponse, "description": "Slug đã tồn tại"},
        422: {"model": ValidationErrorResponse, "description": "Dữ liệu không hợp lệ"},
    },
)
def create_asset(payload: AssetCreate, db: DbSession, user: SellerUser):
    """
    Đăng bán một model 3D.

    Các bước:

    1. Kiểm tra `slug` chưa tồn tại
    2. Gắn `owner_id` từ token
    3. Liên kết các category theo `category_ids`
    """
    return service.create_asset(db, payload, owner_id=user.id)
```

Docstring cũng thành `description` — nhưng chỉ khi **không** truyền `description=`. Chọn một
trong hai, đừng viết cả hai rồi thắc mắc sao docstring không hiện.

`responses={}` là thứ FastAPI không tự suy ra được: nó biết trường hợp thành công (từ
`response_model`), không biết endpoint này ném lỗi gì. Khai báo ra thì client biết cần xử lý mã
nào.

```python
# src/schemas.py — dùng chung
class ErrorDetail(BaseModel):
    code: str
    message: str
    context: dict = {}


class ErrorResponse(BaseModel):
    error: ErrorDetail
```

Khớp đúng định dạng lỗi đã dựng ở chương 3. Tài liệu và hành vi thật khớp nhau — đó là điểm
mấu chốt.

### Gom nhóm bằng tags

```python
# src/main.py
app = FastAPI(
    openapi_tags=[
        {"name": "auth", "description": "Đăng ký, đăng nhập, 2FA"},
        {"name": "assets", "description": "Model 3D: đăng bán, tìm kiếm, tải"},
        {"name": "orders", "description": "Giỏ hàng và đơn mua"},
        {"name": "health", "description": "Kiểm tra tình trạng dịch vụ"},
    ]
)
```

Thứ tự trong `openapi_tags` quyết định thứ tự nhóm trong `/docs`. Không khai thì xếp theo thứ
tự gặp — nghĩa là ngẫu nhiên theo mắt người đọc.

---

## 10.3 Ví dụ trong tài liệu

Ví dụ tốt tiết kiệm cho người dùng API nhiều thời gian hơn mọi đoạn mô tả.

### Ví dụ gắn vào schema

```python
class AssetCreate(AssetBase):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "title": "Cây thông low-poly",
                    "slug": "cay-thong-low-poly",
                    "description": "Model cây thông tối giản, hợp game mobile",
                    "price": "12.50",
                    "format": "glb",
                    "polygon_count": 842,
                    "category_ids": [1, 3],
                }
            ]
        }
    )
```

### Nhiều ví dụ cho một tham số

```python
@router.post("")
def create_asset(
    payload: Annotated[
        AssetCreate,
        Body(openapi_examples={
            "mien_phi": {
                "summary": "Model miễn phí",
                "description": "Giá 0, giấy phép CC0",
                "value": {"title": "Khối lập phương", "slug": "khoi-lap-phuong",
                          "price": "0.00", "format": "obj", "polygon_count": 12},
            },
            "tra_phi": {
                "summary": "Model trả phí, nhiều polygon",
                "value": {"title": "Xe sedan chi tiết", "slug": "xe-sedan",
                          "price": "49.00", "format": "fbx", "polygon_count": 180_000},
            },
            "sai": {
                "summary": "Dữ liệu sai — để thử lỗi 422",
                "value": {"title": "ab", "price": -1, "format": "stl", "polygon_count": 0},
            },
        }),
    ],
    db: DbSession,
    user: SellerUser,
):
    ...
```

Swagger UI hiện dropdown chọn ví dụ. Ví dụ **"sai"** đặc biệt có ích: người dùng API thấy ngay
lỗi trông thế nào mà không phải tự bịa dữ liệu hỏng.

---

## 10.4 Nút Authorize

Đây là lý do chương 7 phải dùng `OAuth2PasswordRequestForm` thay vì nhận JSON.

```python
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login")
```

Khi một endpoint phụ thuộc (dù gián tiếp) vào `oauth2_scheme`, FastAPI:

1. thêm biểu tượng 🔒 vào endpoint đó trong `/docs`,
2. thêm `securitySchemes` vào `openapi.json`,
3. bật nút **Authorize** ở góc trên.

Bấm Authorize → nhập email/mật khẩu → Swagger UI gọi `tokenUrl`, lấy `access_token`, và **tự
đính header `Authorization: Bearer ...` vào mọi request sau đó**. Không phải copy-dán token.

`tokenUrl` là đường dẫn **tương đối, không có dấu `/` đầu**: `api/v1/auth/login`. Ghi
`/api/v1/auth/login` vẫn thường chạy, nhưng sai chuẩn và hỏng khi app đặt sau reverse proxy có
`root_path`.

### Hiện cả API key

```python
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
```

Xuất hiện thành ô nhập thứ hai trong hộp thoại Authorize.

---

## 10.5 Tuỳ biến đặc tả

### `operation_id` — quyết định tên hàm khi sinh client

Mặc định FastAPI sinh `operation_id` dài và xấu:
`create_asset_api_v1_assets_post`. Client sinh từ đó có tên hàm y hệt.

```python
# src/main.py — chạy sau khi đã gắn hết router
def dat_lai_operation_id(app: FastAPI) -> None:
    for route in app.routes:
        if isinstance(route, APIRoute):
            route.operation_id = route.name      # → "create_asset"


dat_lai_operation_id(app)
```

Điều kiện: **tên hàm phải là duy nhất trong toàn app**. Trùng tên thì FastAPI cảnh báo
`Duplicate Operation ID` và client sinh ra sẽ đè lên nhau.

### Ẩn endpoint nội bộ

```python
@router.post("/reindex", include_in_schema=False)
def reindex(user: AdminUser):
    ...
```

Endpoint vẫn hoạt động, chỉ không xuất hiện trong đặc tả.

### Sửa thẳng `openapi.json`

```python
from fastapi.openapi.utils import get_openapi


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema

    schema = get_openapi(
        title=app.title, version=app.version, routes=app.routes,
    )
    schema["info"]["x-logo"] = {"url": "https://voxel.example/logo.png"}
    schema["servers"] = [
        {"url": "https://api.voxel.example", "description": "Production"},
        {"url": "http://localhost:8000", "description": "Local"},
    ]
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi
```

Nhớ giữ đoạn cache `if app.openapi_schema` — không có nó, đặc tả bị dựng lại mỗi lần mở `/docs`
(tốn kém với app nhiều route).

---

## 10.6 Dùng đặc tả để sinh client

Đây là phần trả lại giá trị lớn nhất cho người từ frontend sang:

```bash
# Xuất đặc tả ra file
uv run python -c "
import json
from src.main import app
print(json.dumps(app.openapi(), ensure_ascii=False, indent=2))
" > openapi.json

# Sinh client TypeScript (chạy bằng npx, không cần cài)
npx openapi-typescript openapi.json -o frontend/src/api/schema.d.ts
```

Frontend có kiểu chính xác cho mọi endpoint, tự động cập nhật khi backend đổi. Đây là thứ mà
dự án Nest + frontend thường phải dựng bằng tay hoặc dùng monorepo chia sẻ type.

### Kiểm tra thay đổi phá vỡ tương thích trong CI

```bash
# Lưu openapi.json vào repo, và fail CI nếu nó đổi mà không ai chủ ý
uv run python -c "...xuất đặc tả..." > /tmp/openapi.new.json
diff <(python -m json.tool openapi.json) <(python -m json.tool /tmp/openapi.new.json) \
  || { echo "Đặc tả API đã đổi — commit lại openapi.json nếu là chủ ý"; exit 1; }
```

---

## 10.7 Kiểm chứng

```bash
# 1. Đặc tả hợp lệ và parse được
curl -s http://127.0.0.1:8000/openapi.json | python -m json.tool > /dev/null && echo "JSON hợp lệ"

# 2. Đếm endpoint đã tài liệu hoá
curl -s http://127.0.0.1:8000/openapi.json | python -c "
import json,sys
spec = json.load(sys.stdin)
paths = spec['paths']
print(f'{len(paths)} đường dẫn, {sum(len(v) for v in paths.values())} thao tác')
for p, ops in paths.items():
    for m, op in ops.items():
        if not op.get('summary'):
            print(f'  THIẾU summary: {m.upper()} {p}')
"

# 3. Security scheme có mặt
curl -s http://127.0.0.1:8000/openapi.json | python -c "
import json,sys; print(json.load(sys.stdin)['components'].get('securitySchemes'))"

# 4. Mở /docs, bấm Authorize, đăng nhập, gọi GET /auth/me — phải trả 200
```

Đoạn kiểm tra thiếu `summary` ở lệnh 2 đưa vào CI được, biến "tài liệu đầy đủ" thành thứ đo
được thay vì lời hứa.

---

## 10.8 Bẫy

### Bẫy 10.2 — `response_model` không khớp thực tế trả về

```python
@router.get("/{asset_id}", response_model=AssetRead)
def get_asset(asset_id: int, db: DbSession):
    return {"id": asset_id, "ten": "..."}      # thiếu trường bắt buộc
```

FastAPI validate **response** theo `response_model`. Thiếu trường → **500** với
`ResponseValidationError`, không phải 200 với dữ liệu thiếu. Đó là hành vi đúng (lỗi lộ ra ngay)
nhưng dễ gây bối rối vì lỗi 500 ở endpoint mà "code trông có vẻ đúng".

### Bẫy 10.3 — Endpoint không có `response_model`

Không khai thì đặc tả ghi kiểu trả về là `{}` — client sinh ra sẽ có kiểu `any`, và toàn bộ giá
trị của việc dùng OpenAPI biến mất. Đồng thời **không có bộ lọc trường**, nên object ORM trả
thẳng ra ngoài kèm mọi thứ trong đó.

Quy tắc: mọi endpoint đều có `response_model` hoặc annotation `->`.

### Bẫy 10.4 — `/docs` trắng trang khi không có mạng

Swagger UI mặc định tải JS/CSS từ CDN `cdn.jsdelivr.net`. Môi trường nội bộ chặn Internet sẽ
thấy trang trắng. Tự phục vụ file tĩnh:

```python
from fastapi.openapi.docs import get_swagger_ui_html

app = FastAPI(docs_url=None)      # tắt mặc định
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/docs", include_in_schema=False)
def custom_docs():
    return get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=f"{app.title} — docs",
        swagger_js_url="/static/swagger-ui-bundle.js",
        swagger_css_url="/static/swagger-ui.css",
    )
```

---

## 10.9 Tự kiểm

1. Vì sao ẩn `/docs` mà để `/openapi.json` là vô nghĩa?
2. `responses={409: ...}` cho biết điều gì mà FastAPI không tự suy ra được?
3. `tokenUrl` trong `OAuth2PasswordBearer` ảnh hưởng tới hành vi runtime của API không?
4. Trả về dict thiếu trường so với `response_model` thì client nhận mã gì?
5. Đổi `operation_id` mang lại lợi ích gì, và điều kiện để làm được?

→ [Chương 11: MongoDB với Beanie](11-mongodb-beanie.md)
