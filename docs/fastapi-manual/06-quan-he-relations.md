# Chương 6 — Quan hệ giữa các bảng

> **Mục tiêu:** dựng đủ bốn kiểu quan hệ của Voxel, và quan trọng hơn: **nhìn thấy** vấn đề N+1
> bằng mắt thay vì nghe kể.

🔒 *Trùng bước 10–11 trong lộ trình.*

---

## 6.1 Bản đồ quan hệ Voxel

```
User ──1:1── Profile
 │
 ├──1:N── Asset ──N:N── Category
 │           │
 │           └──1:N── Review
 │
 └──1:N── Order ──1:N── OrderItem ──N:1── Asset
                        (có thêm cột price_at_purchase → association object)
```

| Kiểu | Ví dụ | Khoá ngoại nằm ở |
|---|---|---|
| 1:1 | `User` ↔ `Profile` | bảng con (`profiles.user_id`, `unique`) |
| 1:N | `User` → `Asset` | bảng "nhiều" (`assets.owner_id`) |
| N:N | `Asset` ↔ `Category` | bảng nối `asset_categories` |
| N:N có dữ liệu | `Order` ↔ `Asset` qua `OrderItem` | bảng nối là **model thật** |

---

## 6.2 Một-một: `User` ↔ `Profile`

```python
# src/auth/models.py
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base

if TYPE_CHECKING:                      # chỉ chạy khi type checker đọc, không lúc runtime
    from src.assets.models import Asset


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="buyer")
    is_active: Mapped[bool] = mapped_column(default=True)

    profile: Mapped["Profile | None"] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        uselist=False,                 # ← thứ biến 1:N thành 1:1
    )
    assets: Mapped[list["Asset"]] = relationship(
        back_populates="owner",
        cascade="all, delete-orphan",
    )


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,                   # ← ràng buộc thật ở tầng DB
    )
    display_name: Mapped[str] = mapped_column(String(80))
    bio: Mapped[str | None] = mapped_column(String(500), default=None)
    avatar_key: Mapped[str | None] = mapped_column(String(255), default=None)

    user: Mapped["User"] = relationship(back_populates="profile")
```

### Ba chi tiết quyết định đúng/sai

**`uselist=False`** nói với SQLAlchemy: phía này chỉ có một object, không phải list. Thiếu nó,
`user.profile` trả về `[Profile]` thay vì `Profile`.

**`unique=True` trên `user_id`** là ràng buộc **thật** ở tầng DB. `uselist=False` chỉ là chuyện
của Python — không có `unique`, DB vẫn cho phép hai profile cùng một user, và bạn có dữ liệu
hỏng mà ORM không biết. **Luôn khai cả hai.**

**`cascade="all, delete-orphan"`** — xoá user thì xoá luôn profile, và gỡ profile khỏi user
(`user.profile = None`) cũng xoá bản ghi mồ côi. Đây là cascade ở tầng **ORM**;
`ondelete="CASCADE"` là cascade ở tầng **DB**. Chúng khác nhau:

| | Ai thực hiện | Có hiệu lực khi |
|---|---|---|
| `cascade="all, delete-orphan"` | SQLAlchemy (Python) | Xoá qua `db.delete(user)` |
| `ondelete="CASCADE"` | PostgreSQL | Mọi cách xoá, kể cả `DELETE` bằng SQL thô |

Khai cả hai là cách an toàn: ORM xử lý đúng, và DB vẫn giữ toàn vẹn khi ai đó chạy SQL tay.

### Bẫy 6.1 — Import vòng giữa hai file models

`auth/models.py` cần `Asset`, `assets/models.py` cần `User`. Import thẳng hai chiều →
`ImportError: cannot import name ... (most likely due to a circular import)`.

Cách xử lý (đã dùng ở trên):

1. Import thật đặt trong `if TYPE_CHECKING:` — chỉ type checker đọc, runtime bỏ qua.
2. Annotation viết dạng **chuỗi**: `Mapped[list["Asset"]]`.
3. SQLAlchemy phân giải tên `"Asset"` lúc cấu hình mapper, qua registry của `Base` — nên nó chỉ
   cần **cả hai class đã được import ở đâu đó** trước lần dùng đầu tiên, không cần import lẫn
   nhau.

Nếu quên bước 3 (không file nào import `Asset`), lỗi xuất hiện muộn và khó hiểu:

```
InvalidRequestError: expression 'Asset' failed to locate a name ('Asset').
If this is a class name, consider adding this relationship() to the
<class 'src.auth.models.User'> class after both dependent classes have been defined.
```

Cách chữa gọn: một file `src/models.py` import mọi model, và `alembic/env.py` cùng `main.py`
import file đó.

---

## 6.3 Một-nhiều: `Asset` → `Review`

```python
# src/assets/models.py
class Asset(Base):
    __tablename__ = "assets"
    # ... các cột ở chương 5 ...

    owner: Mapped["User"] = relationship(back_populates="assets")
    reviews: Mapped[list["Review"]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        order_by="Review.created_at.desc()",
    )


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("asset_id", "user_id", name="uq_review_asset_user"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_review_rating"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rating: Mapped[int]
    comment: Mapped[str | None] = mapped_column(String(1000), default=None)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    asset: Mapped["Asset"] = relationship(back_populates="reviews")
    user: Mapped["User"] = relationship()
```

### `back_populates` hay `backref`?

```python
# backref — ngắn, tự tạo phía kia
reviews: Mapped[list["Review"]] = relationship(backref="asset")

# back_populates — dài hơn, khai rõ cả hai phía
reviews: Mapped[list["Review"]] = relationship(back_populates="asset")   # ở Asset
asset: Mapped["Asset"] = relationship(back_populates="reviews")          # ở Review
```

**Luôn dùng `back_populates`.** Với `backref`, thuộc tính `review.asset` xuất hiện từ hư không —
đọc file `Review` không thấy nó ở đâu, IDE không gợi ý, type checker không biết. `back_populates`
tốn thêm một dòng và đổi lại code đọc được.

### Ràng buộc nên đặt ở DB, không chỉ ở Pydantic

`CheckConstraint("rating BETWEEN 1 AND 5")` trùng với `Field(ge=1, le=5)` bên Pydantic. Không
thừa: Pydantic chỉ bảo vệ đường đi qua API. Script seed, migration, hay ai đó gõ SQL tay đều đi
vòng qua nó. Ràng buộc ở DB là tuyến cuối cùng.

---

## 6.4 Nhiều-nhiều: `Asset` ↔ `Category`

Khi bảng nối **không có dữ liệu riêng**, khai bằng `Table` thay vì model:

```python
from sqlalchemy import Column, ForeignKey, Table

asset_categories = Table(
    "asset_categories",
    Base.metadata,
    Column("asset_id", ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True),
    Column("category_id", ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True),
)


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)

    assets: Mapped[list["Asset"]] = relationship(
        secondary=asset_categories, back_populates="categories"
    )


class Asset(Base):
    # ...
    categories: Mapped[list["Category"]] = relationship(
        secondary=asset_categories, back_populates="assets"
    )
```

Khoá chính gộp `(asset_id, category_id)` khiến DB tự chặn việc gắn trùng một category hai lần.

### Gán quan hệ khi tạo asset

```python
def create_asset(db: Session, payload: AssetCreate, owner_id: int) -> Asset:
    categories = db.scalars(
        select(Category).where(Category.id.in_(payload.category_ids))
    ).all()

    if len(categories) != len(set(payload.category_ids)):
        found = {c.id for c in categories}
        raise CategoryNotFound(sorted(set(payload.category_ids) - found))

    asset = Asset(
        **payload.model_dump(exclude={"category_ids"}),
        owner_id=owner_id,
        categories=list(categories),        # gán thẳng list object, SQLAlchemy tự chèn bảng nối
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset
```

Việc kiểm tra `len(categories) != len(set(...))` là bắt buộc: `IN (1, 999)` chỉ trả về category
1, và nếu không kiểm tra thì client gửi id rác sẽ được **im lặng bỏ qua**.

### Schema trả về có quan hệ lồng nhau

```python
class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str


class AssetRead(AssetBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    categories: list[CategoryRead] = []      # Pydantic tự đọc asset.categories
```

---

## 6.5 Bảng nối có dữ liệu: `Order` → `OrderItem`

Đơn hàng phải lưu **giá tại thời điểm mua** — giá asset đổi sau này không được làm sai lịch sử
đơn. Bảng nối cần cột riêng, nên nó là model thật:

```python
class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )
    user: Mapped["User"] = relationship()


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (UniqueConstraint("order_id", "asset_id", name="uq_order_asset"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"))
    price_at_purchase: Mapped[Decimal] = mapped_column(Numeric(10, 2))   # ← lý do tồn tại

    order: Mapped["Order"] = relationship(back_populates="items")
    asset: Mapped["Asset"] = relationship()
```

Chú ý `asset_id` **không** có `ondelete="CASCADE"`: xoá một asset không được phép xoá lịch sử
đơn hàng. Thực tế nên chặn xoá asset đã bán (`ondelete="RESTRICT"`) hoặc chuyển sang xoá mềm
(`is_deleted`).

---

## 6.6 N+1 — vấn đề quan trọng nhất chương này

### Nhìn thấy nó

Bật `echo=True` trong `create_engine`, rồi chạy:

```python
assets = db.scalars(select(Asset).limit(10)).all()
for a in assets:
    print(a.owner.email)          # ← chạm vào quan hệ chưa nạp
```

Console in ra:

```sql
SELECT assets.id, ... FROM assets LIMIT 10;          -- 1 câu
SELECT users.id, ... FROM users WHERE users.id = 1;  -- +1
SELECT users.id, ... FROM users WHERE users.id = 2;  -- +1
...                                                   -- tổng 11 câu
```

**1 + N = 11 lần round-trip.** Với 100 asset là 101 câu. Endpoint chạy 20ms lúc dev (10 dòng
seed) và 3 giây trên production. Đây là lỗi hiệu năng phổ biến nhất của mọi ORM.

### Chữa: nạp sẵn quan hệ

```python
from sqlalchemy.orm import joinedload, selectinload

stmt = (
    select(Asset)
    .options(
        selectinload(Asset.categories),   # N:N và 1:N → selectinload
        joinedload(Asset.owner),          # N:1 và 1:1 → joinedload
    )
    .limit(10)
)
```

Còn đúng **2 câu SQL** (một cho assets + owner qua JOIN, một cho categories qua `IN`).

### Chọn chiến lược nào

| Chiến lược | SQL sinh ra | Dùng cho | Cảnh báo |
|---|---|---|---|
| `select` (mặc định) | 1 câu mỗi lần chạm | không dùng trong vòng lặp | nguồn gốc N+1 |
| `selectinload` | 1 câu phụ `WHERE id IN (...)` | **1:N, N:N** | mặc định nên chọn |
| `joinedload` | LEFT JOIN trong cùng câu | **N:1, 1:1** | nhân bản dòng nếu dùng cho 1:N |
| `raise` | ném lỗi ngay | phòng thủ | xem bên dưới |
| `noload` | luôn trả rỗng | trường hợp đặc biệt | dễ gây hiểu nhầm |

**Vì sao `joinedload` sai cho 1:N:** một asset có 5 review thì JOIN trả về 5 dòng cho cùng
asset đó. SQLAlchemy gộp lại đúng, nhưng nếu có `LIMIT 10` thì limit áp lên **dòng đã nhân
bản** — bạn nhận về 2 asset thay vì 10. Muốn dùng phải thêm `.unique()` và đổi cách phân trang.
`selectinload` không có vấn đề này.

### Phòng thủ: `lazy="raise"`

Cách hiệu quả nhất là **biến N+1 từ lỗi hiệu năng thành lỗi crash**, để nó lộ ra ngay lúc dev:

```python
reviews: Mapped[list["Review"]] = relationship(
    back_populates="asset",
    lazy="raise_on_sql",         # chạm vào mà chưa nạp → nổ ngay
)
```

```
InvalidRequestError: 'Asset.reviews' is not available due to lazy='raise_on_sql'
```

Giờ mọi chỗ quên `selectinload` đều đỏ lúc chạy test, thay vì âm thầm chậm trên production.
Đánh đổi: phải khai `options(...)` ở mọi truy vấn cần quan hệ — đúng ra là *ưu điểm*, vì nó ép
bạn nghĩ về dữ liệu mình thật sự cần.

### Bẫy 6.2 — `response_model` lồng nhau tự gây ra N+1

```python
class AssetRead(BaseModel):
    categories: list[CategoryRead] = []      # Pydantic đọc asset.categories
```

Pydantic chạm vào `asset.categories` cho **từng** asset lúc serialize → N+1 xảy ra **sau khi
service đã chạy xong**, ở tầng response. Nhìn code service không thấy gì sai cả.

Đây là lý do `lazy="raise_on_sql"` đáng giá: nó biến lỗi vô hình này thành 500 ngay lần chạy
đầu.

---

## 6.7 Kiểm chứng

```python
# tests/test_relations.py
def test_khong_co_n_plus_1(db_session, seed_10_assets):
    from sqlalchemy import event

    queries: list[str] = []
    event.listen(db_session.bind, "before_cursor_execute",
                 lambda conn, cur, stmt, *a: queries.append(stmt))

    assets = db_session.scalars(
        select(Asset).options(selectinload(Asset.categories), joinedload(Asset.owner)).limit(10)
    ).all()
    for a in assets:                      # chạm vào quan hệ
        _ = a.owner.email, len(a.categories)

    assert len(queries) <= 2, f"Có N+1: chạy {len(queries)} câu SQL\n" + "\n".join(queries)
```

Test này đáng giá hơn mọi lời khuyên trong chương: nó **đo** số câu SQL, và đỏ ngay khi ai đó
xoá mất `selectinload`.

```bash
uv run pytest tests/test_relations.py -q

# Mutation test: xoá selectinload(...) trong test trên → phải ĐỎ.
# Nếu vẫn xanh, listener chưa gắn đúng engine.
```

Kiểm tra ràng buộc DB thật sự tồn tại:

```bash
docker compose exec pg_db psql -U voxel -d voxel -c '\d reviews'
# phải thấy: "uq_review_asset_user" UNIQUE CONSTRAINT, "ck_review_rating" CHECK
```

---

## 6.8 Bẫy còn lại

### Bẫy 6.3 — `DetachedInstanceError` sau khi session đóng

```python
def get_asset_bad(asset_id: int) -> Asset:
    with SessionLocal() as db:
        return db.get(Asset, asset_id)      # session đóng ở đây

asset = get_asset_bad(1)
asset.categories        # 💥 DetachedInstanceError
```

Object ORM chỉ dùng được **trong phạm vi session của nó**. Đó là lý do `get_db` dùng `yield`:
session sống tới khi response đã serialize xong. Đừng tự mở/đóng session trong service.

### Bẫy 6.4 — Xoá cha không xoá con nếu thiếu cascade

Không có `cascade="all, delete-orphan"` và cũng không có `ondelete="CASCADE"`, `db.delete(user)`
sẽ:

- hoặc lỗi `ForeignKeyViolation`,
- hoặc tệ hơn — SQLAlchemy tự `UPDATE assets SET owner_id = NULL`, và nếu cột `NOT NULL` thì lỗi
  ở chỗ khác hẳn nơi bạn đang nhìn.

### Bẫy 6.5 — Đếm quan hệ bằng `len()`

```python
len(asset.reviews)                                    # nạp TOÀN BỘ review vào RAM
db.scalar(select(func.count()).where(Review.asset_id == asset.id))   # đếm ở DB
```

Với asset có 50.000 review, cách trên tải hết về chỉ để lấy một con số. Cần đếm thường xuyên
thì dùng `column_property` hoặc cột đếm sẵn cập nhật bằng trigger.

---

## 6.9 Tự kiểm

1. `uselist=False` và `unique=True` — vì sao 1:1 cần **cả hai**?
2. `cascade="all, delete-orphan"` khác `ondelete="CASCADE"` ở chỗ nào?
3. Vì sao `joinedload` sai với quan hệ 1:N khi có `LIMIT`?
4. `response_model` lồng nhau gây N+1 kiểu gì, dù service viết đúng?
5. `lazy="raise_on_sql"` đánh đổi cái gì để lấy cái gì?

→ [Chương 7: Authentication](07-authentication.md)
