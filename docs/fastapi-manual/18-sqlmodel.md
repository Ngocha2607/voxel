# Chương 18 — SQLModel (thay cho chương Prisma)

> **Mục tiêu:** hiểu vì sao chương Prisma của sách Nest **không có tương đương ở Python năm
> 2026**, và đánh giá SQLModel một cách trung thực — gồm cả lý do Voxel không dùng nó.

---

## 18.1 Prisma Client Python đã chết

Sách Nest dành cả chương cuối cho Prisma. Python từng có `prisma-client-py`. Tình trạng hôm nay:

| Sự việc | Thời điểm |
|---|---|
| Bản phát hành cuối (`prisma 0.15.0`) | **16/08/2024** |
| Tác giả thông báo ngừng phát triển | Issue #1073 |
| Prisma viết lại lõi từ Rust sang TypeScript | 2024–2025 |
| Client Go, Rust, Dart | cũng đã bị khai tử |

Lý do kỹ thuật: `prisma-client-py` chạy được là nhờ **query engine viết bằng Rust** mà Prisma
phát hành kèm. Khi Prisma bỏ engine đó để chuyển sang lõi TypeScript, client Python mất nền
tảng — muốn tiếp tục phải tự viết trình thông dịch truy vấn và driver DB riêng. Tác giả đánh
giá khối lượng đó vượt quá thời gian rảnh của một người, và dừng.

**Kết luận thực tế: đừng bắt đầu dự án Python mới với Prisma.** Hai năm không phát hành là đủ
để kết luận, không cần tranh cãi thêm.

Kiểm chứng bất cứ lúc nào:

```bash
uv run --no-project --with httpx python -c "
import httpx
d = httpx.get('https://pypi.org/pypi/prisma/json').json()
v = d['info']['version']
print(v, d['releases'][v][0]['upload_time'][:10])
"
```

---

## 18.2 Python có gì thay thế

| Thư viện | Kiểu | Tình trạng 09/2026 | Hợp với |
|---|---|---|---|
| **SQLAlchemy 2.0** | Data Mapper | Chuẩn công nghiệp, rất ổn định | Mọi dự án nghiêm túc |
| **SQLModel** | Bọc SQLAlchemy + Pydantic | `0.0.42` — vẫn 0.0.x sau 5 năm | Dự án nhỏ, CRUD nhiều |
| **Tortoise ORM** | Active Record, async | Ổn định | Người quen Django, cần async |
| **Piccolo** | Active Record, async | Ổn định, có admin UI | Cần trang quản trị sẵn |
| **Peewee** | Active Record | Rất ổn định | Script nhỏ, SQLite |

Thứ gần Prisma nhất về *cảm giác dùng* (type-safe, sinh code) không tồn tại ở Python — vì
Python không cần bước codegen: type hint đã là kiểu thật lúc chạy.

Chương này chọn **SQLModel** vì nó do cùng tác giả FastAPI viết, và vì bạn sẽ gặp nó trong
nhiều hướng dẫn.

---

## 18.3 SQLModel là gì

```bash
uv add sqlmodel
```

Một class vừa là **bảng SQLAlchemy** vừa là **model Pydantic**:

```python
from sqlmodel import Field, SQLModel


class Asset(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    title: str = Field(max_length=120, index=True)
    slug: str = Field(max_length=140, unique=True)
    price: Decimal = Field(max_digits=10, decimal_places=2)
    polygon_count: int
    owner_id: int = Field(foreign_key="users.id")
```

So với hai file phải viết ở chương 2 + 5:

```python
# models.py — SQLAlchemy
class Asset(Base):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120), index=True)

# schemas.py — Pydantic
class AssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
```

Gọn hơn thật. Câu hỏi là **gọn có đáng không** — mục 18.6.

### `table=True` là công tắc

```python
class AssetBase(SQLModel):              # không có table=True → chỉ là Pydantic model
    title: str
    price: Decimal


class Asset(AssetBase, table=True):     # có table=True → tạo bảng thật
    id: int | None = Field(default=None, primary_key=True)


class AssetCreate(AssetBase):           # schema input, không phải bảng
    pass


class AssetRead(AssetBase):             # schema output
    id: int
```

Đây là **cách dùng SQLModel đúng đắn**: vẫn tách schema input/output/table, chỉ chia sẻ phần
trường chung qua kế thừa. Nó giữ được lợi ích DRY mà không mắc bẫy ở mục 18.5.

### Bẫy 18.1 — Quên `table=True`

Không có nó, class chỉ là Pydantic model. Không có bảng, không có lỗi, và mọi truy vấn trả về
rỗng hoặc lỗi khó hiểu ở tận đâu. Kiểm tra:

```python
print(Asset.__table__)      # AttributeError nếu quên table=True
```

### Bẫy 18.2 — `Field` của SQLModel ≠ `Field` của Pydantic

```python
from sqlmodel import Field        # ✅ hiểu cả primary_key, foreign_key, index, sa_column
from pydantic import Field        # ❌ dùng nhầm → tham số DB bị bỏ qua IM LẶNG
```

Import nhầm thì `primary_key=True` bị nuốt như một tham số lạ, và bảng sinh ra không có khoá
chính. Đây là lỗi tốn thời gian nhất khi mới dùng SQLModel.

---

## 18.4 CRUD

```python
from sqlmodel import Session, create_engine, select

engine = create_engine(settings.postgres_url)


def create_asset(payload: AssetCreate, owner_id: int) -> Asset:
    with Session(engine) as session:
        asset = Asset.model_validate(payload, update={"owner_id": owner_id})
        session.add(asset)
        session.commit()
        session.refresh(asset)
        return asset


def list_assets(limit: int = 20) -> list[Asset]:
    with Session(engine) as session:
        return session.exec(select(Asset).limit(limit)).all()
```

Khác biệt cú pháp so với SQLAlchemy thuần:

| SQLAlchemy 2.0 | SQLModel |
|---|---|
| `db.scalars(stmt).all()` | `session.exec(stmt).all()` |
| `db.execute(stmt).scalar_one()` | `session.exec(stmt).one()` |
| `select(Asset).where(...)` | y hệt |

`session.exec()` là bản bọc trả thẳng object (đỡ phải `.scalars()`), và có kiểu tốt hơn cho type
checker. Phần còn lại **chính là SQLAlchemy** — `Session` của SQLModel kế thừa `Session` của
SQLAlchemy, nên mọi thứ ở chương 5–6 vẫn dùng được.

### Quan hệ

```python
from sqlmodel import Relationship


class User(SQLModel, table=True):
    __tablename__ = "users"
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True)

    assets: list["Asset"] = Relationship(back_populates="owner")


class Asset(SQLModel, table=True):
    __tablename__ = "assets"
    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="users.id")

    owner: User | None = Relationship(back_populates="assets")
```

`Relationship` là bản bọc mỏng của `relationship()`. Mọi thứ ở chương 6 — N+1, `selectinload`,
cascade — **giữ nguyên**, kể cả các bẫy:

```python
from sqlalchemy.orm import selectinload

stmt = select(Asset).options(selectinload(Asset.owner))     # import từ sqlalchemy, không phải sqlmodel
```

Chi tiết đó nói lên nhiều điều: khi cần làm gì nghiêm túc, bạn quay về API của SQLAlchemy.

### Alembic với SQLModel

Migration sinh ra sẽ dùng kiểu `sqlmodel.sql.sqltypes.AutoString`, và file migration **không tự
import `sqlmodel`** → `NameError` lúc chạy. Sửa template một lần:

```python
# alembic/script.py.mako — thêm vào phần import
import sqlmodel
```

Đây là bước mà mọi người dùng SQLModel + Alembic đều vấp phải đúng một lần.

---

## 18.5 Cái bẫy lớn: một class cho mọi việc

Cám dỗ khi mới dùng SQLModel:

```python
class Asset(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    title: str
    cost_price: Decimal          # giá vốn — BÍ MẬT KINH DOANH
    owner_id: int


@app.post("/assets")
def create(asset: Asset) -> Asset:      # dùng thẳng model bảng làm input và output
    ...
```

Ba lỗ hổng trong bốn dòng:

1. **Input:** client gửi được `id` và `owner_id` → chiếm quyền sở hữu asset của người khác.
2. **Output:** `cost_price` lộ ra ngoài cho mọi khách vãng lai.
3. **Kết dính:** thêm cột nội bộ vào DB là **tự động** lộ ra API công khai.

Đây chính xác là những gì chương 2 đã tách ba schema để tránh. SQLModel không ép bạn mắc lỗi
này, nhưng nó làm cho việc mắc lỗi trở nên **dễ và trông có vẻ gọn gàng** — đó là điều khiến nó
nguy hiểm hơn.

**Quy tắc:** dùng SQLModel thì vẫn tách `Base` / `Create` / `Read` / `Update` như mục 18.3. Lợi
ích còn lại là bớt lặp phần khai báo trường, không phải bỏ luôn tầng schema.

---

## 18.6 Voxel có nên đổi sang SQLModel không

**Không.** Lý do, xếp theo mức quan trọng:

**1. Vẫn là `0.0.x` sau 5 năm.** Phiên bản 0.0.42 (28/08/2026). Theo semver, `0.0.x` nghĩa là
tác giả chưa cam kết ổn định API. Với dự án học kéo dài nhiều tháng, một thay đổi phá vỡ tương
thích giữa chừng là chi phí không đáng.

**2. Học hai lớp thay vì một.** Gặp vấn đề thật (N+1, transaction lồng, truy vấn phức tạp), bạn
phải hiểu SQLAlchemy bên dưới — nhưng thông báo lỗi và ví dụ trên mạng lại nói về SQLAlchemy
thuần. Bạn phải dịch qua lại. Mục tiêu của Voxel là **học cách tổ chức backend Python**, nên
học thẳng lớp nền là đúng hơn.

**3. Ít tài liệu cho ca khó.** SQLAlchemy có 20 năm câu hỏi StackOverflow. SQLModel thì mọi câu
hỏi khó đều dẫn về SQLAlchemy.

**4. Lợi ích chính đã có sẵn.** `ConfigDict(from_attributes=True)` cho phép Pydantic đọc thẳng
object ORM — phần lặp còn lại chỉ là khai lại tên trường, và đó là lặp **có ích** (nó là ranh
giới giữa DB và API).

### Khi nào SQLModel là lựa chọn đúng

- Prototype, hackathon, dịch vụ nội bộ nhỏ — tốc độ quan trọng hơn tách lớp.
- API CRUD thuần, schema gần như trùng khít bảng.
- Đội nhỏ, quen FastAPI, chưa quen SQLAlchemy.

Đó là những tình huống thật và hợp lệ. Chỉ là không phải tình huống của Voxel.

---

## 18.7 Kiểm chứng

Nếu muốn tự thử SQLModel trong một thư mục riêng (đừng đưa vào Voxel):

```bash
mkdir /tmp/sqlmodel-thu && cd /tmp/sqlmodel-thu
uv init && uv add sqlmodel "psycopg[binary]"
```

```python
# thu.py
from sqlmodel import Field, Session, SQLModel, create_engine, select


class Asset(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    title: str = Field(index=True)


engine = create_engine("postgresql+psycopg://voxel:pass@localhost:5433/voxel_thu", echo=True)
SQLModel.metadata.create_all(engine)

with Session(engine) as s:
    s.add(Asset(title="Thử"))
    s.commit()
    print(s.exec(select(Asset)).all())
```

```bash
uv run python thu.py
```

Quan sát log SQL: **giống hệt** SQLAlchemy. Đó là bằng chứng trực tiếp cho luận điểm ở mục 18.6
— SQLModel là một lớp bọc, không phải một ORM khác.

---

## 18.8 Tự kiểm

1. Vì sao `prisma-client-py` không tiếp tục được, về mặt kỹ thuật?
2. `table=True` khác gì không có? Quên nó thì triệu chứng ra sao?
3. `Field` của `sqlmodel` và của `pydantic` khác nhau chỗ nào? Nhầm thì hỏng gì?
4. Nêu ba lỗ hổng khi dùng một class SQLModel làm cả bảng, input và output.
5. Ba lý do Voxel không đổi sang SQLModel?

---

## Hết phần chính

Còn hai phụ lục:

- [Phụ lục A — NestJS → FastAPI: bảng đối chiếu](A-nestjs-sang-fastapi.md)
- [Phụ lục B — Upload file & MinIO](B-upload-file-minio.md)
