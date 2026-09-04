# Chương 2 — Xây REST API

> **Mục tiêu:** dựng domain `assets` đầy đủ CRUD, **chưa đụng database** — dữ liệu để trong bộ
> nhớ. Mục đích là tách bạch ba trách nhiệm: router, schema, service.

🔒 *Chương này trùng nội dung bước 6–7 trong lộ trình. Nếu đang làm dở, đọc mục 2.1–2.3 rồi
dừng.*

---

## 2.1 Ba khái niệm của Nest và tương ứng ở FastAPI

| NestJS | FastAPI | Khác biệt cốt lõi |
|---|---|---|
| `@Module()` | **package Python** (`src/assets/`) | Không có class module, không khai báo `imports`/`providers`. Thư mục *là* module. |
| `@Controller()` | `APIRouter()` | Là **object**, không phải class. Không có DI qua constructor. |
| `@Injectable()` service | hàm hoặc class thường trong `service.py` | Không có decorator, không có container. Muốn dùng thì `import` rồi gọi. |
| DTO + `class-validator` | Pydantic `BaseModel` | Validate là **hệ quả của kiểu**, không phải decorator gắn thêm. |

Điểm gây sốc lớn nhất cho người từ Nest:

> **FastAPI không có DI container.** `Depends` không phải container — nó là cơ chế *khai báo
> tham số hàm được tính thế nào*, hiệu lực trong phạm vi một request. Không có singleton toàn
> cục do framework quản lý, không có `@Injectable`, không có `providers: []`.

Muốn singleton? Dùng `@lru_cache` trên hàm factory (như `get_settings` trong Voxel). Đó là toàn
bộ "container" bạn có, và trong 95% trường hợp là đủ. Chương 4 mổ kỹ.

---

## 2.2 `schemas.py` — hình dạng dữ liệu

Bắt đầu từ schema, không phải từ router. Định nghĩa dữ liệu trước thì router và service chỉ còn
là chỗ nối dây.

```python
# src/assets/schemas.py
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class AssetFormat(StrEnum):
    OBJ = "obj"
    FBX = "fbx"
    GLB = "glb"
    BLEND = "blend"


class AssetBase(BaseModel):
    """Các trường người dùng nhập được — dùng chung cho create và update."""

    title: str = Field(min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price: Decimal = Field(ge=0, decimal_places=2)
    format: AssetFormat
    polygon_count: int = Field(gt=0, description="Số polygon của model")


class AssetCreate(AssetBase):
    """Body của POST /assets. Không có id — server tự sinh."""


class AssetUpdate(BaseModel):
    """Body của PATCH /assets/{id}. Mọi trường đều tuỳ chọn."""

    title: str | None = Field(default=None, min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    format: AssetFormat | None = None
    polygon_count: int | None = Field(default=None, gt=0)


class AssetRead(AssetBase):
    """Hình dạng trả về cho client. Có thêm trường server sinh."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
```

### Vì sao tách ba schema thay vì dùng một

Vì ba mục đích khác nhau, và ép chung một class là nguồn gốc của cả một họ lỗ hổng bảo mật:

| Schema | Dùng ở đâu | Nếu gộp chung thì sao |
|---|---|---|
| `AssetCreate` | body của POST | Client gửi được `id`, `created_at` — **mass assignment** |
| `AssetUpdate` | body của PATCH | Mọi trường thành bắt buộc, PATCH hoá thành PUT |
| `AssetRead` | response | Lộ trường nội bộ (`owner_id`, `cost_price`, `hashed_password`) |

Nest bù chỗ này bằng `PartialType(CreateDto)` từ `@nestjs/mapped-types`. Python không cần thư
viện: kế thừa `BaseModel` là đủ. Nếu ngại lặp, sinh `AssetUpdate` tự động:

```python
# Cách gọn hơn khi nhiều trường — nhưng mất gợi ý kiểu trong IDE
AssetUpdate = create_model(
    "AssetUpdate",
    **{name: (field.annotation | None, None) for name, field in AssetBase.model_fields.items()},
)
```

Với dự án đang học, **viết tay rõ ràng hơn**. Dùng `create_model` khi đã có 20 trường.

### `model_config = ConfigDict(from_attributes=True)`

Bật cái này thì Pydantic đọc được **object thường** (như SQLAlchemy model), không chỉ dict:

```python
asset_orm = db.get(Asset, 1)            # object SQLAlchemy
AssetRead.model_validate(asset_orm)     # chạy được nhờ from_attributes
```

Không bật thì lỗi:

```
ValidationError: Input should be a valid dictionary or instance of AssetRead
```

Chương 5 dùng liên tục. Với Pydantic v1 cũ, cấu hình này tên là `orm_mode` — mọi bài blog trước
2023 đều viết `orm_mode`, đã đổi tên.

---

## 2.3 `service.py` — logic nghiệp vụ

Service **không biết HTTP tồn tại**. Không `Request`, không `HTTPException`, không status code.
Nó nhận dữ liệu Python, trả về dữ liệu Python, và ném exception của riêng domain.

```python
# src/assets/exceptions.py
class AssetError(Exception):
    """Lớp cha cho mọi lỗi của domain assets."""


class AssetNotFound(AssetError):
    def __init__(self, asset_id: int) -> None:
        self.asset_id = asset_id
        super().__init__(f"Không tìm thấy asset {asset_id}")


class DuplicateAssetTitle(AssetError):
    def __init__(self, title: str) -> None:
        self.title = title
        super().__init__(f"Đã tồn tại asset với tiêu đề {title!r}")
```

```python
# src/assets/service.py
from datetime import UTC, datetime
from itertools import count

from .exceptions import AssetNotFound, DuplicateAssetTitle
from .schemas import AssetCreate, AssetRead, AssetUpdate

# Kho tạm trong bộ nhớ — chương 5 thay bằng PostgreSQL
_assets: dict[int, AssetRead] = {}
_id_seq = count(1)


def list_assets(skip: int = 0, limit: int = 20) -> list[AssetRead]:
    return list(_assets.values())[skip : skip + limit]


def get_asset(asset_id: int) -> AssetRead:
    if asset_id not in _assets:
        raise AssetNotFound(asset_id)
    return _assets[asset_id]


def create_asset(payload: AssetCreate) -> AssetRead:
    if any(a.title == payload.title for a in _assets.values()):
        raise DuplicateAssetTitle(payload.title)

    asset = AssetRead(
        id=next(_id_seq),
        created_at=datetime.now(UTC),
        **payload.model_dump(),
    )
    _assets[asset.id] = asset
    return asset


def update_asset(asset_id: int, payload: AssetUpdate) -> AssetRead:
    current = get_asset(asset_id)
    # exclude_unset: chỉ lấy trường client THẬT SỰ gửi lên
    changes = payload.model_dump(exclude_unset=True)
    updated = current.model_copy(update=changes)
    _assets[asset_id] = updated
    return updated


def delete_asset(asset_id: int) -> None:
    get_asset(asset_id)  # ném AssetNotFound nếu không có
    del _assets[asset_id]
```

### `exclude_unset=True` — chi tiết quyết định PATCH đúng hay sai

Ba trạng thái khác nhau mà người mới hay gộp làm một:

| Client gửi | `model_dump()` | `model_dump(exclude_unset=True)` |
|---|---|---|
| `{"title": "X"}` | `{"title": "X", "price": None, ...}` | `{"title": "X"}` |
| `{"description": null}` | `{..., "description": None, ...}` | `{"description": None}` |
| `{}` | tất cả `None` | `{}` |

Không có `exclude_unset`, một PATCH chỉ đổi `title` sẽ **xoá sạch mọi trường khác về `None`**.
Lỗi này im lặng và chỉ phát hiện khi mất dữ liệu thật.

Cần phân biệt "không gửi" với "gửi null" nữa thì thêm `exclude_none=False` và một sentinel —
nhưng thường là dấu hiệu API đang thiết kế quá phức tạp.

### Hàm hay class?

Voxel dùng **hàm module-level**. Lý do:

- Không có state cần giữ giữa các lần gọi (state nằm ở DB session, truyền vào từng lần).
- Test đơn giản hơn: `import` rồi gọi, không phải khởi tạo.
- Python có module-level namespace, không cần class chỉ để gom hàm.

Class hợp lý khi service cần giữ cấu hình (ví dụ `S3Service(bucket=..., client=...)`) —
[Phụ lục B](B-upload-file-minio.md) dùng class vì lý do đó.

Nest bắt buộc class vì DI container của nó làm việc với constructor. Python không có ràng buộc
đó, đừng bê thói quen sang.

---

## 2.4 `router.py` — tầng HTTP

```python
# src/assets/router.py
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from . import service
from .exceptions import AssetNotFound, DuplicateAssetTitle
from .schemas import AssetCreate, AssetRead, AssetUpdate

router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("", response_model=list[AssetRead])
def list_assets(
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return service.list_assets(skip=skip, limit=limit)


@router.get("/{asset_id}", response_model=AssetRead)
def get_asset(asset_id: int):
    try:
        return service.get_asset(asset_id)
    except AssetNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("", response_model=AssetRead, status_code=status.HTTP_201_CREATED)
def create_asset(payload: AssetCreate):
    try:
        return service.create_asset(payload)
    except DuplicateAssetTitle as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.patch("/{asset_id}", response_model=AssetRead)
def update_asset(asset_id: int, payload: AssetUpdate):
    try:
        return service.update_asset(asset_id, payload)
    except AssetNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(asset_id: int) -> None:
    try:
        service.delete_asset(asset_id)
    except AssetNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
```

Nhìn vào đống `try/except` lặp lại 4 lần — nó **thừa**. Chương 3 xoá sạch bằng
`exception_handler` đăng ký một lần cho cả app. Ở đây viết ra để thấy rõ ranh giới: *service
ném lỗi domain, router dịch sang mã HTTP*.

### Đăng ký router

```python
# src/assets/__init__.py
from .router import router as assets_router

__all__ = ["assets_router"]
```

```python
# src/main.py
from .assets import assets_router

app.include_router(assets_router, prefix=settings.api_prefix)
```

Đường dẫn cuối cùng ghép từ ba mảnh: `/api/v1` (main) + `/assets` (router) + `/{asset_id}`
(decorator) → `/api/v1/assets/1`.

---

## 2.5 Kiểm chứng

```bash
uv run fastapi dev src/main.py
```

```bash
# 1. Tạo asset — mong đợi 201 kèm body có id và created_at
curl -X POST http://127.0.0.1:8000/api/v1/assets \
  -H "Content-Type: application/json" \
  -d '{"title":"Low-poly Tree","price":"12.50","format":"glb","polygon_count":842}'

# 2. Lấy danh sách — mong đợi mảng 1 phần tử
curl http://127.0.0.1:8000/api/v1/assets

# 3. Lấy asset không tồn tại — mong đợi 404, KHÔNG phải 500
curl -i http://127.0.0.1:8000/api/v1/assets/999

# 4. Validate sai — mong đợi 422 kèm chỉ rõ trường nào sai
curl -i -X POST http://127.0.0.1:8000/api/v1/assets \
  -H "Content-Type: application/json" \
  -d '{"title":"ab","price":-5,"format":"stl","polygon_count":0}'
```

Lệnh 4 phải trả về 422 với **ba** lỗi cùng lúc (title quá ngắn, price âm, format không hợp lệ,
polygon_count không > 0 — thực ra là bốn):

```json
{
  "detail": [
    {"type": "string_too_short", "loc": ["body", "title"], "msg": "String should have at least 3 characters"},
    {"type": "greater_than_equal", "loc": ["body", "price"], "msg": "Input should be greater than or equal to 0"},
    {"type": "enum", "loc": ["body", "format"], "msg": "Input should be 'obj', 'fbx', 'glb' or 'blend'"},
    {"type": "greater_than", "loc": ["body", "polygon_count"], "msg": "Input should be greater than 0"}
  ]
}
```

Pydantic **gom hết lỗi rồi báo một lần**, không dừng ở lỗi đầu tiên. Client sửa một lượt thay
vì thử-sai bốn vòng.

Cuối cùng: mở `/docs`, bấm **Try it out** trên `POST /assets`. Schema request, ví dụ, enum
dropdown — tất cả sinh từ code, không viết dòng tài liệu nào.

---

## 2.6 Bẫy

### Bẫy 2.1 — Thứ tự route: route tĩnh phải đứng trước route động

```python
@router.get("/{asset_id}")     # ← khớp trước
def get_asset(asset_id: int): ...

@router.get("/featured")       # ← KHÔNG BAO GIỜ chạy tới
def featured(): ...
```

FastAPI khớp route **theo thứ tự đăng ký**, dừng ở cái đầu tiên khớp. `/featured` khớp
`/{asset_id}` trước → thử ép `"featured"` sang `int` → **422**, không phải 404.

Sửa: khai báo `/featured` **lên trên**. Đây là hành vi của Starlette, giống Express, khác Nest
(Nest cũng theo thứ tự khai báo — nhưng ở Nest lỗi này ít gặp hơn vì controller thường gom
route tĩnh lên đầu theo thói quen).

### Bẫy 2.2 — `response_model` là bộ lọc, không phải chỉ là tài liệu

```python
@router.get("/{asset_id}", response_model=AssetRead)
def get_asset(asset_id: int):
    return service.get_asset_with_secrets(asset_id)  # có cost_price, owner_email
```

Trường nào không có trong `AssetRead` sẽ bị **cắt khỏi response**. Đây là tính năng bảo mật
quan trọng nhất và cũng là nguồn của câu hỏi "sao API mất trường?".

Từ FastAPI 0.89, annotation ở `->` cũng có tác dụng tương đương:

```python
def get_asset(asset_id: int) -> AssetRead:   # tương đương response_model=AssetRead
```

Dùng cái nào cũng được, **nhưng đừng dùng cả hai cùng lúc với hai kiểu khác nhau** —
`response_model` thắng, và đọc code sẽ hiểu nhầm.

Trường hợp bắt buộc dùng `response_model=`: khi hàm trả về thứ không khớp annotation, ví dụ trả
`JSONResponse` hoặc object ORM trong khi muốn tài liệu ghi `AssetRead`.

### Bẫy 2.3 — `status_code=204` mà vẫn `return`

```python
@router.delete("/{asset_id}", status_code=204)
def delete_asset(asset_id: int):
    service.delete_asset(asset_id)
    return {"ok": True}      # ← lỗi
```

HTTP 204 nghĩa là **No Content**. Trả body cùng 204 khiến một số client (và cả starlette ở vài
phiên bản) báo lỗi. Khai báo `-> None` và không return gì.

### Bẫy 2.4 — Giá tiền dùng `float`

```python
price: float          # ← SAI cho tiền tệ
price: Decimal        # ← đúng
```

`0.1 + 0.2 == 0.30000000000000004`. Với sàn thương mại điện tử, sai số này thành lỗi đối soát.
`Decimal` khớp với kiểu `NUMERIC` của Postgres (chương 5) và Pydantic serialize ra JSON dạng
chuỗi `"12.50"` để không mất chính xác khi qua JavaScript.

Nếu bắt buộc trả số cho client:
`price: Annotated[Decimal, PlainSerializer(float, return_type=float)]` — nhưng chỉ khi đã hiểu
rõ mình đánh đổi cái gì.

---

## 2.7 Tự kiểm

1. Vì sao `AssetCreate` và `AssetRead` phải là hai class khác nhau? Nêu một lỗ hổng cụ thể nếu gộp.
2. `model_dump()` và `model_dump(exclude_unset=True)` khác nhau thế nào trong PATCH?
3. Đặt `@router.get("/featured")` sau `@router.get("/{asset_id}")` thì client nhận mã lỗi gì? Vì sao là mã đó chứ không phải 404?
4. `service.py` được phép `import HTTPException` không? Vì sao?

→ [Chương 3: Middleware, Exception & Validation](03-middleware-exception-validation.md)
