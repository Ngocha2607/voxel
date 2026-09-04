# Chương 8 — Migrations & Seeding

> **Mục tiêu:** hiểu vì sao `Base.metadata.create_all()` là cái bẫy, dùng Alembic đúng cách, và
> nhận ra migration rỗng trước khi nó lên production.

🔒 *Trùng bước 5 và 14 trong lộ trình.*

---

## 8.1 Vì sao cần migration

Cách "nhanh" mà mọi hướng dẫn nhập môn đều dạy:

```python
Base.metadata.create_all(bind=engine)      # ❌ chỉ dùng được lúc học một mình
```

Nó **chỉ tạo bảng chưa tồn tại**. Nó không:

- thêm cột vào bảng đã có,
- đổi kiểu cột,
- đổi tên bảng,
- biết gì về dữ liệu đang có.

Thêm cột `is_published` vào `Asset` rồi chạy lại: không lỗi, không cảnh báo, và **không có cột
nào được thêm**. App nổ ở runtime với `UndefinedColumn: column assets.is_published does not
exist`, còn bạn thì đang tin là đã tạo xong.

Migration giải quyết bằng cách biến schema thành **một chuỗi bước có thứ tự**, mỗi bước có mã
định danh, ghi lại trong chính DB (bảng `alembic_version`). DB nào cũng biết mình đang ở bước
nào, và đi tiếp được đúng những bước còn thiếu.

**So với NestJS:** giống hệt `typeorm migration:generate` / `migration:run`. Khác biệt duy nhất
đáng kể: Alembic sinh ra **file Python chạy được**, nên bạn viết được logic tuỳ ý trong đó (di
chuyển dữ liệu, gọi hàm, điều kiện) — TypeORM sinh SQL thô.

---

## 8.2 Cài đặt và nối dây

```bash
uv add alembic
uv run alembic init alembic
```

Sinh ra:

```
alembic.ini              ← cấu hình, có sqlalchemy.url (sẽ ghi đè trong env.py)
alembic/
├── env.py               ← file duy nhất cần sửa
├── script.py.mako       ← template sinh migration
└── versions/            ← nơi chứa các bước
```

### Sửa `env.py`

```python
# alembic/env.py
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context
from src.config import get_settings
from src.database import Base

# Import MỌI model để chúng đăng ký vào Base.metadata
from src.assets.models import Asset, Category, Review      # noqa: F401
from src.auth.models import ApiKey, Profile, User          # noqa: F401
from src.orders.models import Order, OrderItem             # noqa: F401

config = context.config

settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.postgres_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
```

Ba chi tiết, cả ba đều từng gây mất thời gian:

**`.replace("%", "%%")`** — `alembic.ini` được đọc bằng `configparser`, và `%` là ký tự nội suy
của nó. Mật khẩu chứa `%` sẽ gây:

```
InterpolationSyntaxError: '%' must be followed by '%' or '(', found: '%s3cret'
```

Nhân đôi `%` là cách thoát.

**`config.set_main_option(...)`** đặt URL từ `Settings` thay vì hard-code trong `alembic.ini` —
để không commit mật khẩu vào git, và để dev/CI/prod cùng dùng một file.

**Khối import model có `# noqa: F401`** — đã nói ở chương 5, nhắc lại vì đây là lỗi tái phát
nhiều nhất:

> Không có `# noqa`, `ruff check --fix` **xoá** dòng import → `Base.metadata` rỗng → Alembic
> sinh migration **rỗng** → `alembic upgrade head` chạy thành công, không tạo bảng nào, và
> không báo lỗi gì.

---

## 8.3 Đặt tên ràng buộc — làm ngay từ migration đầu tiên

Postgres tự đặt tên cho constraint không được đặt tên (`assets_owner_id_fkey`, `ck_a1b2c3`).
Tên tự sinh khác nhau giữa các DB và **không đoán trước được**, nên migration muốn `DROP
CONSTRAINT` sẽ không biết gọi tên gì. Autogenerate cũng bỏ sót thay đổi ràng buộc.

Sửa một lần, trước khi có migration nào:

```python
# src/database.py
from sqlalchemy import MetaData

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
```

Từ giờ mọi ràng buộc có tên xác định, sinh ra từ quy tắc — hai máy khác nhau cho cùng một tên.

> Làm việc này **sau** khi đã có dữ liệu và migration thì phải viết một migration đổi tên hàng
> loạt. Rẻ hơn nhiều nếu làm ngay từ đầu.

---

## 8.4 Vòng đời một migration

### Sinh

```bash
uv run alembic revision --autogenerate -m "them bang assets va users"
```

Alembic so sánh **hai thứ**:

```
Base.metadata (model trong code)  ⟷  schema thật trong DB
```

và sinh ra file `alembic/versions/<hash>_them_bang_assets_va_users.py`:

```python
revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "9f8e7d6c5b4a"      # ← xâu chuỗi thành danh sách liên kết


def upgrade() -> None:
    op.create_table(
        "assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assets_title", "assets", ["title"])


def downgrade() -> None:
    op.drop_index("ix_assets_title", table_name="assets")
    op.drop_table("assets")
```

### Đọc lại — bước không được bỏ

**Autogenerate là bản nháp, không phải kết quả.** Luôn mở file ra đọc trước khi chạy.

| Alembic **phát hiện** | Alembic **KHÔNG phát hiện** |
|---|---|
| Thêm/xoá bảng | Đổi **tên** bảng (thấy thành xoá + tạo → **mất dữ liệu**) |
| Thêm/xoá cột | Đổi **tên** cột (tương tự) |
| Đổi `nullable` | Thay đổi trong `CHECK` constraint (mặc định) |
| Đổi kiểu cột (nếu bật `compare_type`) | Thay đổi ở `server_default` (mặc định) |
| Index, unique | Bảng/view do người khác tạo ngoài metadata |

Đổi tên cột phải **sửa tay**:

```python
def upgrade() -> None:
    op.alter_column("assets", "name", new_column_name="title")   # giữ nguyên dữ liệu
```

Nếu để nguyên bản autogenerate (`drop_column("name")` + `add_column("title")`), toàn bộ tiêu đề
của mọi asset biến mất — và migration vẫn chạy "thành công".

### Áp dụng

```bash
uv run alembic upgrade head        # chạy hết các bước còn thiếu
uv run alembic current             # đang ở bước nào
uv run alembic history --verbose   # danh sách bước
uv run alembic downgrade -1        # lùi một bước
```

---

## 8.5 Migration có xử lý dữ liệu

Đây là chỗ Alembic mạnh hơn TypeORM. Tình huống: tách `Profile.display_name` ra khỏi
`User.full_name` đã có sẵn dữ liệu.

```python
def upgrade() -> None:
    # 1. Thêm cột, tạm cho phép NULL
    op.add_column("profiles", sa.Column("display_name", sa.String(80), nullable=True))

    # 2. Chuyển dữ liệu
    op.execute("""
        UPDATE profiles p
        SET display_name = COALESCE(u.full_name, split_part(u.email, '@', 1))
        FROM users u
        WHERE p.user_id = u.id
    """)

    # 3. Giờ mới siết NOT NULL
    op.alter_column("profiles", "display_name", nullable=False)


def downgrade() -> None:
    op.drop_column("profiles", "display_name")
```

**Ba bước, không phải một.** Thêm thẳng cột `NOT NULL` vào bảng có dữ liệu:

```
NotNullViolation: column "display_name" of relation "profiles" contains null values
```

Quy trình chuẩn cho mọi cột bắt buộc thêm vào bảng đã chạy: **nullable → điền dữ liệu → siết**.

### Bẫy 8.1 — Import model vào file migration

```python
from src.assets.models import Asset          # ❌ trong file migration
```

Migration mô tả schema **tại thời điểm đó**. Model trong code thì tiếp tục đổi. Sáu tháng sau,
model có thêm cột mà migration cũ không biết, và chạy lại migration cũ sẽ nổ.

Dùng SQL thô (`op.execute`) hoặc dựng bảng tạm:

```python
assets = sa.table("assets", sa.column("id", sa.Integer), sa.column("slug", sa.String))
op.execute(assets.update().where(assets.c.slug.is_(None)).values(slug="chua-dat-ten"))
```

---

## 8.6 Nhiều nhánh (multiple heads)

Hai người cùng tạo migration từ cùng một `down_revision`:

```
        ┌── a1b2c3 (nhánh của Hà)
9f8e7d ─┤
        └── d4e5f6 (nhánh của đồng nghiệp)
```

```
FAILED: Multiple head revisions are present for given argument 'head'
```

Merge lại:

```bash
uv run alembic heads              # xem các đầu nhánh
uv run alembic merge -m "gop nhanh" a1b2c3 d4e5f6
uv run alembic upgrade head
```

Merge chỉ tạo một node nối hai nhánh, **không** giải quyết xung đột logic (hai người cùng thêm
cột trùng tên). Đọc cả hai file trước khi merge.

Phòng tránh: `git pull` rồi `alembic upgrade head` **trước khi** tạo migration mới.

---

## 8.7 Seeding

Alembic dùng cho **schema**. Dữ liệu mẫu nên là script riêng — trừ dữ liệu tham chiếu bắt buộc
(danh mục cố định, role) thì đặt trong migration là hợp lý.

```python
# src/seeds/__main__.py
"""Chạy: uv run python -m src.seeds"""

from decimal import Decimal

from src.assets.models import Asset, Category
from src.auth.models import Profile, User
from src.auth.security import hash_password
from src.database import SessionLocal

CATEGORIES = [
    ("Kiến trúc", "kien-truc"),
    ("Nhân vật", "nhan-vat"),
    ("Xe cộ", "xe-co"),
    ("Nội thất", "noi-that"),
]


def seed_categories(db) -> dict[str, Category]:
    result = {}
    for name, slug in CATEGORIES:
        cat = db.scalar(select(Category).where(Category.slug == slug))
        if cat is None:                       # idempotent: chạy lại không tạo trùng
            cat = Category(name=name, slug=slug)
            db.add(cat)
        result[slug] = cat
    db.flush()
    return result


def seed_users(db) -> dict[str, User]:
    users = {}
    for email, role, display in [
        ("admin@voxel.dev", "admin", "Quản trị"),
        ("seller@voxel.dev", "seller", "Người bán demo"),
        ("buyer@voxel.dev", "buyer", "Người mua demo"),
    ]:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                role=role,
                hashed_password=hash_password("Voxel@12345"),
                profile=Profile(display_name=display),
            )
            db.add(user)
        users[role] = user
    db.flush()
    return users


def main() -> None:
    with SessionLocal() as db:
        cats = seed_categories(db)
        users = seed_users(db)

        if db.scalar(select(func.count()).select_from(Asset)) == 0:
            db.add_all([
                Asset(
                    title=f"Model demo {i}",
                    slug=f"model-demo-{i}",
                    price=Decimal("9.99") * i,
                    format="glb",
                    polygon_count=1000 * i,
                    is_published=True,
                    owner=users["seller"],
                    categories=[cats["kien-truc"]] if i % 2 else [cats["xe-co"]],
                )
                for i in range(1, 11)
            ])

        db.commit()
        print("Seed xong.")


if __name__ == "__main__":
    main()
```

**Idempotent là yêu cầu bắt buộc**, không phải tuỳ chọn. Script seed sẽ bị chạy lại — bởi bạn,
bởi CI, bởi đồng nghiệp. Kiểm tra tồn tại trước khi tạo.

```bash
uv run alembic upgrade head
uv run python -m src.seeds
```

---

## 8.8 Migration lúc deploy

**Không** gọi `alembic upgrade head` trong `lifespan` của app:

```python
@asynccontextmanager
async def lifespan(app):
    alembic_upgrade()      # ❌ 4 replica cùng chạy migration một lúc
    yield
```

Nhiều instance khởi động song song sẽ chạy migration đồng thời → khoá lẫn nhau hoặc hỏng nửa
chừng. Migration là **bước riêng, chạy một lần, trước khi** khởi động app mới:

```yaml
# docker-compose.yml
services:
  migrate:
    build: .
    command: uv run alembic upgrade head
    depends_on:
      pg_db:
        condition: service_healthy

  api:
    build: .
    command: uv run fastapi run src/main.py --host 0.0.0.0 --port 8000
    depends_on:
      migrate:
        condition: service_completed_successfully
```

`service_completed_successfully` đảm bảo đúng thứ tự: DB khoẻ → migrate xong → mới chạy API.

---

## 8.9 Kiểm chứng

```bash
# 1. Bước hiện tại của DB
uv run alembic current

# 2. Còn thay đổi nào chưa đưa vào migration không?
uv run alembic check
#    "No new upgrade operations detected." → model và DB đã khớp

# 3. Migration KHÔNG rỗng — bẫy nguy hiểm nhất
grep -c "op\." alembic/versions/*.py        # mỗi file phải > 0

# 4. downgrade chạy được (nhiều người viết upgrade rồi bỏ mặc downgrade)
uv run alembic downgrade -1 && uv run alembic upgrade head

# 5. Bảng thật sự tồn tại trong DB
docker compose exec pg_db psql -U voxel -d voxel -c '\dt'
docker compose exec pg_db psql -U voxel -d voxel -c '\d assets'
```

Lệnh 2 (`alembic check`) nên đưa vào CI: nó bắt được trường hợp sửa model mà quên sinh
migration.

**Mutation test cho `env.py`:** tạm xoá một dòng import model trong `alembic/env.py`, chạy
`uv run alembic revision --autogenerate -m "thu"`. File sinh ra phải chứa `op.drop_table(...)`
cho model vừa bị bỏ import — chứng minh `Base.metadata` thật sự phụ thuộc vào các import đó.
Xoá file thử và hoàn nguyên.

---

## 8.10 Bẫy còn lại

### Bẫy 8.2 — Sửa migration đã chạy trên môi trường khác

DB nhớ **id** của bước đã chạy, không nhớ nội dung. Sửa file cũ thì máy bạn (đã chạy bản cũ) và
máy đồng nghiệp (chạy bản mới) có schema khác nhau trong khi `alembic_version` giống nhau. Không
ai phát hiện ra cho tới khi có lỗi lạ.

Quy tắc: **migration đã push lên nhánh chung là bất biến.** Sai thì viết migration mới để sửa.

### Bẫy 8.3 — `alembic upgrade head` không đọc `.env`

`env.py` gọi `get_settings()`, mà `pydantic-settings` đọc `.env` từ **thư mục hiện tại**. Chạy
`alembic` từ thư mục khác sẽ báo thiếu biến môi trường. Luôn chạy từ gốc dự án.

### Bẫy 8.4 — Đổi kiểu cột không được phát hiện

Mặc định Alembic **không** so sánh kiểu. Đổi `String(80)` thành `String(120)` sẽ bị bỏ qua. Bật
lên trong `env.py`:

```python
context.configure(
    connection=connection,
    target_metadata=target_metadata,
    compare_type=True,              # so sánh kiểu cột
    compare_server_default=True,    # so sánh giá trị mặc định phía DB
)
```

Bật rồi thì thỉnh thoảng có "thay đổi giả" (Postgres chuẩn hoá kiểu khác cách khai báo) — vẫn
tốt hơn là bỏ sót thật.

---

## 8.11 Tự kiểm

1. `Base.metadata.create_all()` làm được gì và **không** làm được gì?
2. Vì sao `settings.postgres_url.replace("%", "%%")`?
3. Autogenerate xử lý việc đổi tên cột ra sao? Hậu quả nếu không sửa tay?
4. Ba bước để thêm một cột `NOT NULL` vào bảng đã có dữ liệu?
5. Vì sao không nên chạy migration trong `lifespan`?

→ [Chương 9: Configuration](09-configuration.md)
