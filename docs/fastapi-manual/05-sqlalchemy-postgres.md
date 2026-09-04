# Chương 5 — SQLAlchemy 2.0 + PostgreSQL

> **Mục tiêu:** thay kho dữ liệu trong bộ nhớ ở chương 2 bằng PostgreSQL thật, viết CRUD theo
> phong cách SQLAlchemy **2.0** (không phải 1.4 như phần lớn blog trên mạng), và phân trang
> đúng cách.

🔒 *Trùng bước 5 và 8–9 trong lộ trình.*

---

## 5.1 Vì sao là SQLAlchemy đồng bộ

Quyết định này đã chốt trong `CLAUDE.md`, nhưng cần hiểu lý do vì nó ảnh hưởng tới mọi dòng
code sau đây.

| | Đồng bộ (`create_engine`) | Bất đồng bộ (`create_async_engine`) |
|---|---|---|
| Route khai báo | `def` | `async def` |
| Lazy loading | ✅ hoạt động | ❌ **cấm** — `MissingGreenlet` |
| Thông báo lỗi khi sai | rõ ràng | `MissingGreenlet: greenlet_spawn has not been called` |
| Hiệu năng | FastAPI đẩy sang threadpool | cao hơn khi rất nhiều kết nối đồng thời |

Dòng `MissingGreenlet` là lý do chính. Nó xuất hiện khi bạn chạm vào một quan hệ chưa nạp, và
**không nói gì về nguyên nhân thật** — người mới sẽ đi tìm "greenlet là gì" thay vì hiểu ra
"quan hệ này chưa được nạp". Với dự án học, đó là cái giá quá đắt.

Đổi lại, mọi route đụng DB phải khai `def`, và FastAPI tự đẩy sang threadpool.

---

## 5.2 Dựng Postgres bằng Docker

```yaml
# docker-compose.yml
services:
  pg_db:
    image: postgres:17-alpine
    container_name: fastapi_pg_db
    restart: unless-stopped
    environment:
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      POSTGRES_DB: ${POSTGRES_DB}
    ports:
      - "${POSTGRES_PORT}:5432"      # 5433:5432 — tránh đụng Postgres cài sẵn trên máy
    volumes:
      - pg_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 20s

volumes:
  pg_data:
```

```bash
docker compose up -d
docker compose ps        # cả hai cột STATUS phải là (healthy), không chỉ Up
```

> **Bẫy 5.1 — sửa `docker-compose.yml` không tác động tới container đang chạy.** Phải
> `docker compose up -d` để tạo lại. Dùng `docker compose config` để xem file YAML đã được diễn
> giải ra sao — nó phát hiện ngay lỗi thụt lề khiến một khối rơi nhầm sang service khác.

### Driver: vì sao `psycopg` chứ không `psycopg2`

```
postgresql+psycopg://user:pass@localhost:5433/voxel     ← psycopg 3
postgresql+psycopg2://...                                ← psycopg 2, KHÔNG dùng
postgresql://...                                         ← mặc định là psycopg2
```

`psycopg2-binary` chưa có wheel cho Python 3.14, nên sẽ cố build từ nguồn và hỏng trên Windows.
`psycopg[binary]` (bản 3) có wheel sẵn. Nhớ ghi rõ `+psycopg` trong URL, nếu không SQLAlchemy
đi tìm psycopg2.

---

## 5.3 `database.py` — ba object nền

```python
# src/database.py
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings

settings = get_settings()

# 1. Engine — pool kết nối, tạo MỘT LẦN cho cả app
engine = create_engine(
    settings.postgres_url,
    pool_pre_ping=True,     # kiểm tra kết nối còn sống trước khi dùng
    pool_size=5,
    max_overflow=10,
    echo=settings.debug,    # in SQL ra console khi debug — công cụ chẩn đoán số 1
)

# 2. Nhà máy sinh session
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


# 3. Base — mọi model kế thừa
class Base(DeclarativeBase):
    pass


# 4. Dependency cấp session cho từng request
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

### Ba tham số dễ hiểu sai

**`pool_pre_ping=True`** — gửi `SELECT 1` trước mỗi lần lấy kết nối từ pool. Không có nó, sau
khi Postgres restart hoặc kết nối bị firewall cắt, request đầu tiên nhận
`OperationalError: server closed the connection unexpectedly`. Chi phí một round-trip nhỏ, đổi
lấy việc không phải debug lỗi lúc 2 giờ sáng.

**`autoflush=False`** — mặc định SQLAlchemy tự `flush()` (gửi INSERT/UPDATE xuống DB) trước mỗi
query. Điều đó gây ra những lần ghi ở thời điểm bạn không ngờ tới, giữa chừng một hàm. Tắt đi
thì việc ghi chỉ xảy ra khi bạn gọi `flush()` hoặc `commit()` — dễ suy luận hơn nhiều.

**`expire_on_commit=False`** — quan trọng nhất. Mặc định, sau `commit()` mọi object bị đánh dấu
"hết hạn"; chạm vào bất kỳ thuộc tính nào sẽ kích hoạt một query mới để nạp lại.

```python
asset = create_asset(db, payload)
db.commit()
return asset          # với expire_on_commit=True: query lại DB để đọc asset.id
                      #                            và nổ nếu session đã đóng
```

Triệu chứng khi để mặc định:

```
DetachedInstanceError: Instance <Asset at 0x...> is not bound to a Session;
attribute refresh operation cannot proceed
```

Tắt nó đi, object giữ nguyên giá trị đã nạp sau commit. Đánh đổi: nếu DB thay đổi giá trị bằng
trigger/default, bạn phải `db.refresh(obj)` thủ công để thấy.

---

## 5.4 Model: cú pháp 2.0

Phần lớn tài liệu trên mạng vẫn viết theo kiểu 1.x. Nhận diện nhanh:

```python
# ❌ Kiểu 1.x — vẫn chạy nhưng không có kiểu, đừng học theo
class Asset(Base):
    id = Column(Integer, primary_key=True)
    title = Column(String(120), nullable=False)

# ✅ Kiểu 2.0 — Mapped[] cho type checker biết kiểu thật
class Asset(Base):
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
```

Model đầy đủ của Voxel:

```python
# src/assets/models.py
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from src.database import Base


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120), index=True)
    slug: Mapped[str] = mapped_column(String(140), unique=True)
    description: Mapped[str | None] = mapped_column(Text, default=None)

    # Numeric(10, 2) → NUMERIC trong Postgres, ánh xạ sang Decimal của Python
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    format: Mapped[str] = mapped_column(String(10))
    polygon_count: Mapped[int]

    file_key: Mapped[str | None] = mapped_column(String(255), default=None)
    is_published: Mapped[bool] = mapped_column(default=False)

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_assets_owner_published", "owner_id", "is_published"),
    )

    def __repr__(self) -> str:
        return f"<Asset {self.id} {self.title!r}>"
```

### Bốn quy tắc suy ra kiểu

| Viết | SQLAlchemy hiểu |
|---|---|
| `Mapped[int]` | `INTEGER NOT NULL` |
| `Mapped[str \| None]` | `VARCHAR NULL` — dấu `\| None` **quyết định `nullable`** |
| `Mapped[str]` không có `mapped_column(String(n))` | `VARCHAR` không giới hạn (Postgres cho phép) |
| `Mapped[Decimal]` | phải khai rõ `Numeric(10, 2)`, nếu không sẽ là `NUMERIC` không chính xác |

**`default=` và `server_default=` khác nhau:**

| | Ai sinh giá trị | Thấy trong migration | Áp dụng cho dữ liệu cũ |
|---|---|---|---|
| `default=False` | Python, lúc `INSERT` | ❌ không | ❌ |
| `server_default=func.now()` | PostgreSQL | ✅ có | ✅ |

Với `created_at`, luôn dùng `server_default` — nếu không, thêm cột vào bảng đã có dữ liệu sẽ để
lại một loạt `NULL`.

### Bẫy 5.2 — Model không được import thì Alembic sinh migration rỗng

`Base.metadata` chỉ biết những model **đã được import ít nhất một lần**. Nên `alembic/env.py`
phải import chúng — nhưng import không dùng tới thì `ruff --fix` xoá mất:

```python
# alembic/env.py
from src.database import Base
from src.assets.models import Asset      # noqa: F401  ← BẮT BUỘC có noqa
from src.auth.models import User         # noqa: F401

target_metadata = Base.metadata
```

Không có `# noqa: F401`, ruff xoá dòng import → `Base.metadata` rỗng → Alembic sinh migration
**rỗng và không báo lỗi gì**. Đây là lỗi âm thầm nhất trong cả repo.

Cách chắc chắn hơn: gom import vào một file `src/models.py` và import file đó ở `env.py`.

---

## 5.5 CRUD theo phong cách 2.0

### Nhận diện API cũ và mới

```python
# ❌ Legacy Query API (1.x) — vẫn chạy, sẽ bị bỏ ở 2.1+
db.query(Asset).filter(Asset.id == 1).first()
db.query(Asset).filter_by(owner_id=5).all()

# ✅ select() 2.0
db.execute(select(Asset).where(Asset.id == 1)).scalar_one_or_none()
db.scalars(select(Asset).where(Asset.owner_id == 5)).all()
```

Học `select()` ngay từ đầu. `db.query()` sẽ khiến bạn phải học lại lần nữa.

### Service đầy đủ

```python
# src/assets/service.py
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .exceptions import AssetNotFound, DuplicateAssetSlug
from .models import Asset
from .schemas import AssetCreate, AssetUpdate


def get_asset(db: Session, asset_id: int) -> Asset:
    asset = db.get(Asset, asset_id)          # db.get() tra theo khoá chính, có cache identity map
    if asset is None:
        raise AssetNotFound(asset_id)
    return asset


def list_assets(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 20,
    owner_id: int | None = None,
    search: str | None = None,
) -> tuple[list[Asset], int]:
    stmt = select(Asset).where(Asset.is_published.is_(True))

    if owner_id is not None:
        stmt = stmt.where(Asset.owner_id == owner_id)
    if search:
        stmt = stmt.where(Asset.title.ilike(f"%{search}%"))

    # Đếm tổng TRƯỚC khi áp offset/limit
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    items = db.scalars(stmt.order_by(Asset.created_at.desc()).offset(skip).limit(limit)).all()
    return list(items), total


def create_asset(db: Session, payload: AssetCreate, owner_id: int) -> Asset:
    asset = Asset(**payload.model_dump(), owner_id=owner_id)
    db.add(asset)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()                        # BẮT BUỘC — session hỏng nếu không rollback
        raise DuplicateAssetSlug(payload.slug) from exc
    db.refresh(asset)                        # nạp lại id, created_at do DB sinh
    return asset


def update_asset(db: Session, asset_id: int, payload: AssetUpdate) -> Asset:
    asset = get_asset(db, asset_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(asset, field, value)
    db.commit()
    db.refresh(asset)
    return asset


def delete_asset(db: Session, asset_id: int) -> None:
    asset = get_asset(db, asset_id)
    db.delete(asset)
    db.commit()
```

### `db.get()` hay `select()`?

```python
db.get(Asset, 1)                                        # tra khoá chính
db.scalars(select(Asset).where(Asset.slug == "x")).one_or_none()   # tra cột khác
```

`db.get()` kiểm tra **identity map** trước: nếu object đã nạp trong session này, nó trả về ngay
mà **không đụng DB**. Với khoá chính, luôn dùng `db.get()`.

### Bốn cách lấy kết quả — chọn sai là lỗi

| Gọi | Trả về | Nếu 0 dòng | Nếu >1 dòng |
|---|---|---|---|
| `.scalars(stmt).all()` | `list` | `[]` | ok |
| `.scalars(stmt).first()` | object hoặc `None` | `None` | lấy dòng đầu |
| `.scalars(stmt).one()` | object | ❌ `NoResultFound` | ❌ `MultipleResultsFound` |
| `.scalars(stmt).one_or_none()` | object hoặc `None` | `None` | ❌ `MultipleResultsFound` |

Với truy vấn theo cột `unique`, dùng `one_or_none()`: nó **nổ khi dữ liệu sai giả định** thay vì
âm thầm lấy dòng đầu. `first()` che giấu lỗi trùng dữ liệu.

`scalars()` bóc lớp `Row` để trả thẳng object. Không có nó, bạn nhận `[(Asset,), (Asset,)]`.

---

## 5.6 Router nối vào service

```python
# src/assets/router.py
from src.dependencies import DbSession

router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("", response_model=AssetPage)
def list_assets(
    db: DbSession,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    search: Annotated[str | None, Query(max_length=100)] = None,
):
    items, total = service.list_assets(db, skip=skip, limit=limit, search=search)
    return AssetPage(items=items, total=total, skip=skip, limit=limit)


@router.post("", response_model=AssetRead, status_code=201)
def create_asset(payload: AssetCreate, db: DbSession, user: CurrentUser):
    return service.create_asset(db, payload, owner_id=user.id)
```

```python
# src/assets/schemas.py
class AssetPage(BaseModel):
    items: list[AssetRead]
    total: int
    skip: int
    limit: int
```

Chú ý: service trả về **object SQLAlchemy**, `response_model=AssetRead` chuyển sang JSON nhờ
`from_attributes=True`. Không cần map tay.

---

## 5.7 Repository pattern — có cần không?

Sách Nest dạy repository vì TypeORM ép: `@InjectRepository(Song)` rồi
`this.songRepository.find()`.

SQLAlchemy **đã là** repository — `Session` chính là Unit of Work, `select()` là query builder.
Bọc thêm một lớp `AssetRepository` nữa thường chỉ để chuyển tiếp lời gọi:

```python
# Lớp bọc vô nghĩa — 90% trường hợp
class AssetRepository:
    def __init__(self, db: Session):
        self.db = db

    def find_all(self):
        return self.db.scalars(select(Asset)).all()      # không thêm giá trị gì
```

**Chỉ nên thêm repository khi:** cần đổi nguồn dữ liệu (Postgres → API ngoài) mà không sửa
service, hoặc cần mock ở tầng dữ liệu trong unit test mà không dựng DB.

Với Voxel, `service.py` nhận `db: Session` là đủ. Ít lớp hơn, dễ đọc hơn. Đây là chỗ **không
nên** bê nguyên thói quen Nest sang.

---

## 5.8 Phân trang

### Offset/limit — cách sách Nest dùng

```python
stmt = select(Asset).order_by(Asset.created_at.desc()).offset(skip).limit(limit)
```

Đơn giản, nhảy được tới trang bất kỳ. Nhược điểm: `OFFSET 100000` buộc Postgres quét và bỏ đi
100.000 dòng — chậm dần theo số trang. Và nếu có dòng mới chèn vào giữa lúc người dùng lật
trang, dòng cuối trang 1 sẽ lặp lại ở đầu trang 2.

### Keyset (cursor) — dùng khi dữ liệu lớn

```python
def list_assets_keyset(db: Session, *, after_id: int | None = None, limit: int = 20):
    stmt = select(Asset).order_by(Asset.id.desc()).limit(limit)
    if after_id is not None:
        stmt = stmt.where(Asset.id < after_id)
    return db.scalars(stmt).all()
```

Luôn nhanh như nhau bất kể trang thứ mấy, và không lặp dòng. Đổi lại: không nhảy tới "trang 50"
được. Với API công khai, đây là lựa chọn đúng.

### Dùng `fastapi-pagination` cho gọn

```bash
uv add fastapi-pagination
```

```python
from fastapi_pagination import Page, add_pagination
from fastapi_pagination.ext.sqlalchemy import paginate

add_pagination(app)          # trong main.py


@router.get("")
def list_assets(db: DbSession) -> Page[AssetRead]:
    return paginate(db, select(Asset).order_by(Asset.created_at.desc()))
```

Thư viện tự thêm query param `page`/`size`, tự đếm tổng, tự bọc response. Đánh đổi: thêm một
phụ thuộc, và định dạng response do thư viện quyết định. Với dự án học, **viết tay một lần**
(mục 5.5) rồi mới dùng thư viện — để biết nó thay bạn làm gì.

---

## 5.9 Sắp xếp theo tham số — chỗ dễ tạo lỗ hổng

```python
# ❌ TUYỆT ĐỐI KHÔNG
stmt = stmt.order_by(text(f"{sort_by} {order}"))     # SQL injection
```

`text()` nhúng chuỗi thô vào SQL. Client gửi `sort_by=id; DROP TABLE assets--` là xong.

```python
# ✅ Danh sách trắng — ánh xạ chuỗi sang cột thật
SORTABLE = {
    "created_at": Asset.created_at,
    "price": Asset.price,
    "title": Asset.title,
    "polygon_count": Asset.polygon_count,
}


def apply_sort(stmt, sort_by: str = "created_at", order: str = "desc"):
    column = SORTABLE.get(sort_by)
    if column is None:
        raise ValidationError(f"Không sắp xếp được theo {sort_by!r}", allowed=sorted(SORTABLE))
    return stmt.order_by(column.desc() if order == "desc" else column.asc())
```

Chặt hơn nữa: khai kiểu tham số bằng `Literal`, để FastAPI trả 422 trước khi vào service:

```python
sort_by: Annotated[Literal["created_at", "price", "title"], Query()] = "created_at"
```

Cách này còn tự sinh dropdown trong `/docs`.

---

## 5.10 Kiểm chứng

```bash
# 1. Container khoẻ
docker compose ps                       # (healthy), không phải chỉ Up

# 2. Kết nối được từ Python
uv run python -c "
from src.database import engine
from sqlalchemy import text
with engine.connect() as c:
    print(c.execute(text('select version()')).scalar())
"

# 3. Bảng đã tồn tại
docker compose exec pg_db psql -U voxel -d voxel -c '\dt'

# 4. Tạo và đọc lại qua API
curl -X POST http://127.0.0.1:8000/api/v1/assets -H "Content-Type: application/json" \
  -d '{"title":"Low-poly Tree","slug":"low-poly-tree","price":"12.50","format":"glb","polygon_count":842}'
curl http://127.0.0.1:8000/api/v1/assets

# 5. Xem SQL thật sự chạy — bật echo=True rồi gọi lại endpoint
#    Đếm số câu SELECT. Nhiều hơn dự kiến → có N+1 (chương 6).
```

---

## 5.11 Bẫy

### Bẫy 5.3 — Quên `db.rollback()` sau `IntegrityError`

Sau khi một câu lệnh lỗi, transaction Postgres chuyển sang trạng thái aborted. Mọi lệnh tiếp
theo trên cùng session trả về:

```
InFailedSqlTransaction: current transaction is aborted,
commands ignored until end of transaction block
```

Bắt `IntegrityError` thì **luôn** `db.rollback()` trước khi ném lỗi domain.

### Bẫy 5.4 — `datetime.utcnow()`

```python
created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)     # ❌ deprecated
created_at: Mapped[datetime] = mapped_column(server_default=func.now())   # ✅
```

`datetime.utcnow()` bị deprecated từ Python 3.12 vì nó trả về datetime **naive** (không có
timezone) — nguồn gốc của lỗi lệch múi giờ. Nếu bắt buộc sinh ở Python, dùng
`datetime.now(UTC)`. Cần cột có timezone thì `mapped_column(DateTime(timezone=True))`.

### Bẫy 5.5 — `Numeric` trả về `Decimal`, JSON không có kiểu đó

Pydantic serialize `Decimal` thành **chuỗi** `"12.50"` để giữ chính xác. Frontend nhận `"12.50"`
chứ không phải `12.5`. Đây là hành vi đúng — đừng "sửa" bằng cách đổi sang `float`. Nếu client
bắt buộc cần số, khai rõ ý định:

```python
price: Annotated[Decimal, PlainSerializer(lambda v: float(v), return_type=float)]
```

### Bẫy 5.6 — `echo=True` trên production

In mọi câu SQL ra log, gồm cả giá trị tham số — nghĩa là **email và dữ liệu người dùng vào
log**. Buộc nó theo `settings.debug` như trong `database.py` ở trên.

---

## 5.12 Tự kiểm

1. Vì sao Voxel chọn SQLAlchemy đồng bộ? Thông báo lỗi nào là lý do chính?
2. `expire_on_commit=False` ngăn được lỗi gì? Đánh đổi là gì?
3. `db.get(Asset, 1)` và `select(Asset).where(Asset.id == 1)` khác nhau ở đâu?
4. `first()` và `one_or_none()` — dùng cái nào khi tra theo cột unique, vì sao?
5. Vì sao import model trong `alembic/env.py` phải có `# noqa: F401`?

→ [Chương 6: Quan hệ giữa các bảng](06-quan-he-relations.md)
