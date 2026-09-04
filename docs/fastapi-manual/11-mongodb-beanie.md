# Chương 11 — MongoDB với Beanie

> **Mục tiêu:** dùng MongoDB cho phần dữ liệu **không hợp với bảng** của Voxel, và hiểu vì sao
> chương này là chương duy nhất trong sách viết `async def`.

---

## 11.1 Dùng MongoDB cho việc gì trong Voxel

Không thay Postgres. Postgres giữ dữ liệu có ràng buộc: user, đơn hàng, tiền. Mongo nhận hai
loại dữ liệu mà bảng quan hệ xử lý kém:

**1. Nhật ký sự kiện** — mỗi lượt xem, tải, tìm kiếm là một document. Ghi rất nhiều, đọc theo
khoảng thời gian, không cần JOIN, không cần transaction:

```json
{"type": "asset.viewed", "asset_id": 42, "user_id": 7, "at": "2026-09-04T10:00:00Z",
 "ctx": {"referrer": "google", "device": "mobile"}}
```

**2. Metadata kỹ thuật của model 3D** — mỗi định dạng có tập thuộc tính khác nhau. `.glb` có
`animations`, `morph_targets`; `.blend` có `modifiers`, `scene_collections`; `.obj` gần như
không có gì. Làm bằng bảng quan hệ sẽ là 40 cột toàn `NULL`, hoặc EAV — cả hai đều tệ.

```json
{"asset_id": 42, "format": "glb",
 "meta": {"animations": ["idle", "walk"], "materials": 3, "textures": [{"name": "diffuse", "size": 2048}]}}
```

Đó là ranh giới đúng: **Postgres cho dữ liệu có hình dạng cố định và ràng buộc; Mongo cho dữ
liệu có hình dạng thay đổi và khối lượng lớn.**

---

## 11.2 Dựng MongoDB

```yaml
# docker-compose.yml — thêm service
  mongo:
    image: mongo:8
    container_name: voxel_mongo
    restart: unless-stopped
    environment:
      MONGO_INITDB_ROOT_USERNAME: ${MONGO_USER}
      MONGO_INITDB_ROOT_PASSWORD: ${MONGO_PASSWORD}
      MONGO_INITDB_DATABASE: voxel_events
    ports:
      - "27018:27017"          # 27018 để tránh đụng Mongo cài sẵn
    volumes:
      - mongo_data:/data/db
    healthcheck:
      test: ["CMD", "mongosh", "--quiet", "--eval", "db.adminCommand('ping').ok"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 20s

volumes:
  mongo_data:
```

```bash
docker compose up -d mongo
docker compose ps mongo        # phải (healthy)
```

```bash
uv add beanie
```

`beanie` kéo theo `pymongo>=4.11` và `pydantic>=2.4`. Không kéo `motor` — xem mục tiếp theo.

---

## 11.3 Beanie 2.x đã bỏ Motor

Đây là thay đổi lớn và **mọi hướng dẫn viết trước 2026 đều sai** ở chỗ này.

MongoDB đã ngừng phát triển `motor` (driver async cũ) và đưa API async vào thẳng `pymongo`.
Beanie 2.0 đi theo:

| Beanie 1.x (cũ) | Beanie 2.x (hiện tại) |
|---|---|
| `from motor.motor_asyncio import AsyncIOMotorClient` | `from pymongo import AsyncMongoClient` |
| `Document.get_motor_collection()` | `Document.get_pymongo_collection()` |
| `get_settings().motor_db` | `get_settings().pymongo_db` |
| `init_beanie(..., multiprocessing_mode=...)` | tham số đã **bị bỏ** |

Thấy `AsyncIOMotorClient` trong một bài blog → bài đó đã cũ, kiểm tra lại mọi thứ khác trong đó.

---

## 11.4 Định nghĩa Document

```python
# src/events/documents.py
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import pymongo
from beanie import Document, Indexed
from pydantic import BaseModel, Field


class AssetEvent(Document):
    type: Literal["asset.viewed", "asset.downloaded", "asset.searched"]
    asset_id: Annotated[int, Indexed()]
    user_id: int | None = None
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ctx: dict[str, Any] = Field(default_factory=dict)

    class Settings:
        name = "asset_events"                 # tên collection
        indexes = [
            [("asset_id", pymongo.ASCENDING), ("at", pymongo.DESCENDING)],   # index kép
            [("at", pymongo.DESCENDING)],
        ]


class TextureInfo(BaseModel):
    name: str
    size: int
    format: str = "png"


class AssetMetadata(Document):
    asset_id: Annotated[int, Indexed(unique=True)]
    format: str
    animations: list[str] = []
    materials: int = 0
    textures: list[TextureInfo] = []
    raw: dict[str, Any] = Field(default_factory=dict)     # phần không lường trước

    class Settings:
        name = "asset_metadata"
```

`Document` kế thừa `BaseModel` của Pydantic, nên **mọi thứ đã học ở chương 2 vẫn đúng**:
validate, `Field`, model lồng nhau, `model_dump()`. Đây là điểm mạnh lớn nhất của Beanie so với
`pymongo` thuần — không phải viết hai lớp (dict trong DB, model trong code).

Trường `raw: dict` là chỗ hứng dữ liệu chưa có schema. Có nó thì dữ liệu lạ không làm hỏng
insert, và bạn quan sát rồi mới nâng lên thành field chính thức khi hình dạng đã rõ.

---

## 11.5 Khởi tạo trong `lifespan`

```python
# src/main.py
from contextlib import asynccontextmanager

from beanie import init_beanie
from pymongo import AsyncMongoClient

from .events.documents import AssetEvent, AssetMetadata


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    client = AsyncMongoClient(settings.mongo_url)

    await init_beanie(
        database=client[settings.mongo_db],
        document_models=[AssetEvent, AssetMetadata],
    )
    app.state.mongo = client

    yield

    await client.close()


app = FastAPI(lifespan=lifespan, ...)
```

`init_beanie` **bắt buộc chạy trước** mọi truy vấn — nó gắn collection vào từng class Document
và tạo index đã khai trong `Settings`. Quên nó thì:

```
CollectionWasNotInitialized
```

...ngay lần gọi đầu tiên. Đây cũng là lý do test Mongo phải gọi `init_beanie` trong fixture
(mục 11.8).

**Quên `document_models=[...]` một class** cũng cho ra đúng lỗi trên, chỉ với class bị bỏ sót —
dễ bỏ qua khi thêm document mới.

---

## 11.6 CRUD

```python
# src/events/service.py
from beanie.operators import GTE, In


async def log_event(type_: str, asset_id: int, user_id: int | None, **ctx) -> AssetEvent:
    event = AssetEvent(type=type_, asset_id=asset_id, user_id=user_id, ctx=ctx)
    await event.insert()
    return event


async def get_metadata(asset_id: int) -> AssetMetadata | None:
    return await AssetMetadata.find_one(AssetMetadata.asset_id == asset_id)


async def recent_events(asset_id: int, limit: int = 50) -> list[AssetEvent]:
    return await (
        AssetEvent.find(AssetEvent.asset_id == asset_id)
        .sort(-AssetEvent.at)              # dấu trừ = giảm dần
        .limit(limit)
        .to_list()
    )


async def upsert_metadata(asset_id: int, data: dict) -> AssetMetadata:
    existing = await AssetMetadata.find_one(AssetMetadata.asset_id == asset_id)
    if existing:
        await existing.set(data)           # UPDATE một phần, không ghi đè cả document
        return existing
    return await AssetMetadata(asset_id=asset_id, **data).insert()


async def count_downloads_since(since: datetime) -> int:
    return await AssetEvent.find(
        AssetEvent.type == "asset.downloaded",
        GTE(AssetEvent.at, since),
    ).count()
```

`AssetEvent.asset_id == 42` không so sánh gì cả — nó **dựng ra truy vấn** `{"asset_id": 42}`.
Cùng cơ chế với `select(Asset).where(Asset.id == 1)` của SQLAlchemy: toán tử bị nạp chồng để
sinh biểu thức.

### Aggregation

```python
async def top_assets(days: int = 7, limit: int = 10) -> list[dict]:
    since = datetime.now(UTC) - timedelta(days=days)
    return await AssetEvent.aggregate([
        {"$match": {"type": "asset.viewed", "at": {"$gte": since}}},
        {"$group": {"_id": "$asset_id", "views": {"$sum": 1}}},
        {"$sort": {"views": -1}},
        {"$limit": limit},
    ]).to_list()
```

Đây là chỗ Mongo thắng rõ rệt: thống kê trên hàng triệu event mà không đụng gì tới Postgres —
và không làm chậm bảng đơn hàng.

---

## 11.7 Quan hệ: `Link` và `fetch_links`

Tương đương `populate()` của Mongoose (sách Nest dùng ở chương MongoDB):

```python
from beanie import Link


class Comment(Document):
    body: str
    metadata: Link[AssetMetadata]        # lưu DBRef, không nhúng cả document

    class Settings:
        name = "comments"


# Không nạp — metadata là Link, chưa có dữ liệu
comment = await Comment.find_one(Comment.body == "hay")

# Nạp kèm
comment = await Comment.find_one(Comment.body == "hay", fetch_links=True)
print(comment.metadata.format)           # giờ mới truy cập được
```

**Cân nhắc:** Mongo không có JOIN thật; `fetch_links` sinh `$lookup`, chậm hơn nhiều so với JOIN
của Postgres. Trong Mongo, **nhúng (embed)** thường đúng hơn tham chiếu — `TextureInfo` ở trên
là model nhúng, không phải `Link`, và đó là lựa chọn có chủ ý.

Quy tắc thô: dữ liệu luôn đọc cùng nhau và không dùng lại ở nơi khác → nhúng. Ngược lại → tham
chiếu, hoặc để nó ở Postgres.

---

## 11.8 `async def` — chương duy nhất

Mọi chương khác của sách dùng `def` vì SQLAlchemy đồng bộ. Beanie **chỉ có** API bất đồng bộ,
nên endpoint đụng Mongo phải là `async def`:

```python
@router.get("/{asset_id}/events")
async def list_events(asset_id: int, limit: int = 50):        # async
    return await service.recent_events(asset_id, limit)
```

### Bẫy 11.1 — Trộn SQLAlchemy đồng bộ vào endpoint async

```python
@router.get("/{asset_id}/full")
async def full(asset_id: int, db: DbSession):
    asset = db.get(Asset, asset_id)                  # ❌ đồng bộ, CHẶN EVENT LOOP
    events = await service.recent_events(asset_id)
    return {"asset": asset, "events": events}
```

Endpoint này chạy đúng và **không báo lỗi gì**. Nó chỉ làm cả server đứng hình trong lúc chờ
Postgres, vì event loop bị chiếm. Ba cách xử lý, theo thứ tự ưu tiên:

```python
# A) Tách thành hai endpoint — đơn giản nhất, thường là đúng nhất
# B) Đẩy phần đồng bộ sang threadpool
from starlette.concurrency import run_in_threadpool

asset = await run_in_threadpool(db.get, Asset, asset_id)

# C) Gom về một loại: hoặc async cả hai (SQLAlchemy async), hoặc sync cả hai (pymongo sync)
```

Voxel chọn A: các endpoint Mongo nằm ở router riêng (`/analytics`, `/metadata`), không trộn với
router Postgres. Ranh giới rõ ràng, không phải nhớ quy tắc.

---

## 11.9 Test với Mongo

```python
# tests/conftest.py
import pytest_asyncio
from beanie import init_beanie
from pymongo import AsyncMongoClient


@pytest_asyncio.fixture
async def mongo_db():
    client = AsyncMongoClient("mongodb://root:pass@localhost:27018")
    db = client["voxel_test"]
    await init_beanie(database=db, document_models=[AssetEvent, AssetMetadata])
    yield db
    await client.drop_database("voxel_test")     # dọn sạch sau mỗi test
    await client.close()
```

```bash
uv add --dev pytest-asyncio
```

```toml
# pyproject.toml
[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"        # không phải gắn @pytest.mark.asyncio cho từng test
```

```python
async def test_log_event(mongo_db):
    await log_event("asset.viewed", asset_id=1, user_id=None, referrer="google")

    events = await AssetEvent.find(AssetEvent.asset_id == 1).to_list()
    assert len(events) == 1
    assert events[0].ctx["referrer"] == "google"


async def test_metadata_asset_id_la_unique(mongo_db):
    from pymongo.errors import DuplicateKeyError

    await AssetMetadata(asset_id=1, format="glb").insert()
    with pytest.raises(DuplicateKeyError):
        await AssetMetadata(asset_id=1, format="obj").insert()
```

Test thứ hai đáng giá: nó chứng minh `Indexed(unique=True)` **thật sự** tạo unique index trong
Mongo, chứ không chỉ là chú thích trong code. Không có `init_beanie`, index không được tạo, và
test này đỏ.

---

## 11.10 Kiểm chứng

```bash
# 1. Mongo khoẻ và đăng nhập được
docker compose exec mongo mongosh -u root -p pass --quiet --eval "db.adminCommand('ping')"

# 2. Collection và index đã được Beanie tạo
docker compose exec mongo mongosh -u root -p pass voxel_events --quiet --eval "
db.getCollectionNames();
db.asset_events.getIndexes();
"

# 3. Ghi và đọc qua API
curl -X POST http://127.0.0.1:8000/api/v1/assets/1/view
curl http://127.0.0.1:8000/api/v1/assets/1/events

# 4. Đếm document
docker compose exec mongo mongosh -u root -p pass voxel_events --quiet --eval "
db.asset_events.countDocuments()"
```

Lệnh 2 quan trọng nhất: nếu `getIndexes()` chỉ trả về index `_id` mặc định, nghĩa là
`init_beanie` chưa chạy hoặc `Settings.indexes` khai sai — và mọi truy vấn của bạn đang **quét
toàn bộ collection**.

---

## 11.11 Bẫy còn lại

### Bẫy 11.2 — `ObjectId` không serialize được

Khoá chính của Mongo là `ObjectId`, không phải `int`, và `json.dumps` không hiểu nó:

```
TypeError: Object of type ObjectId is not JSON serializable
```

Beanie có sẵn `PydanticObjectId` xử lý việc này:

```python
from beanie import PydanticObjectId


class EventRead(BaseModel):
    id: PydanticObjectId = Field(alias="_id")        # Mongo lưu tên là "_id"
    type: str
    at: datetime

    model_config = ConfigDict(populate_by_name=True)
```

### Bẫy 11.3 — Không có schema nghĩa là không có gì bảo vệ

Mongo nhận mọi document. Sai chính tả tên trường (`asset_di` thay vì `asset_id`) sẽ được chèn
vui vẻ, và mọi truy vấn sau đó bỏ sót document đó — **im lặng**. Beanie + Pydantic chặn được
chuyện này ở tầng Python, nhưng chỉ khi mọi thứ ghi vào DB đều đi qua Beanie. Script bên ngoài,
`mongosh`, ETL của người khác thì không.

Cần đảm bảo thật sự: dùng **JSON Schema validator** ở tầng Mongo (`db.createCollection` với
`validator`).

### Bẫy 11.4 — Không có transaction đa document (theo mặc định)

MongoDB hỗ trợ transaction nhưng **chỉ trên replica set**, không trên standalone như container
ở trên. Đừng thiết kế luồng cần "ghi hai collection cùng lúc hoặc không ghi gì". Dữ liệu cần
tính toàn vẹn giao dịch (đơn hàng, thanh toán) phải ở Postgres.

---

## 11.12 Tự kiểm

1. Ranh giới nào quyết định dữ liệu nào vào Postgres, dữ liệu nào vào Mongo?
2. Beanie 2.x dùng driver nào? Nhìn thấy `AsyncIOMotorClient` trong một bài blog thì kết luận gì?
3. Quên `init_beanie` hoặc quên khai một class trong `document_models` thì lỗi gì?
4. Endpoint `async def` gọi SQLAlchemy đồng bộ — hậu quả và ba cách xử lý?
5. Khi nào nên nhúng document, khi nào dùng `Link`?

→ [Chương 12: Deploy](12-deploy.md)
