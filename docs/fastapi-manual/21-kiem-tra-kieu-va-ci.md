# Chương 21 — Kiểm tra kiểu tĩnh & CI

> **Mục tiêu:** biến bốn lệnh "nhớ chạy trước khi commit" thành thứ máy tự chạy, và bắt đầu
> kiểm tra xem những type hint mà cả cuốn sách này dựa vào có **đúng** hay không.

---

## 21.1 Nghịch lý của cuốn sách này

Toàn bộ FastAPI dựa trên type hint: `asset_id: int` sinh ra validate, `-> AssetRead` sinh ra
response model, `Annotated[Session, Depends(get_db)]` sinh ra dependency. Hai mươi chương đầu
dạy bạn viết chúng.

Nhưng **chưa chương nào kiểm tra chúng đúng**. Python không thực thi annotation lúc chạy — chỗ
nào FastAPI không đọc tới thì viết sai cũng không sao:

```python
def tinh_tong(items: list[OrderItem]) -> Decimal:
    return sum(i.price_at_purchase for i in items)      # thật ra trả về int khi list rỗng


def get_asset(db: Session, asset_id: int) -> Asset:
    return db.get(Asset, asset_id)      # thật ra là Asset | None — nói dối trong chữ ký
```

Cả hai chạy bình thường cho tới ngày dữ liệu rơi vào đúng nhánh đó. Hàm thứ hai đặc biệt tệ:
nó **nói dối** với mọi hàm gọi nó, và lỗi `AttributeError: 'NoneType' object has no attribute
'title'` nổ ở chỗ khác hẳn.

Đây là loại lỗi mà test khó bắt (phải nghĩ ra đúng ca biên) còn type checker bắt trong 3 giây.

---

## 21.2 mypy hay pyright

| | mypy | pyright |
|---|---|---|
| Nhà phát triển | Python core team | Microsoft |
| Viết bằng | Python | TypeScript (chạy trên Node) |
| Tốc độ | Chậm hơn, có cache | Nhanh hơn rõ rệt |
| Trong VSCode | qua extension | **là chính Pylance** — bạn đã dùng nó rồi |
| Plugin | Có (Pydantic có plugin riêng) | Không hỗ trợ plugin |
| Suy luận kiểu | Bảo thủ hơn | Mạnh hơn, đôi khi quá nghiêm |

**Voxel chọn mypy** cho CI, và **để nguyên pyright trong VSCode**. Không mâu thuẫn: pyright cho
phản hồi tức thì lúc gõ, mypy làm trọng tài lúc merge. Nếu chỉ chọn một và bạn đã quen Pylance
thì pyright cũng là lựa chọn hợp lý — quan trọng là **có một cái chạy trong CI**.

```bash
uv add --dev mypy
```

```toml
# pyproject.toml — nhớ quy tắc: mọi [tool.*] nằm CUỐI file (Bẫy 1.2)
[tool.mypy]
python_version = "3.14"
files = ["src", "tests"]
plugins = ["pydantic.mypy"]

# Bật dần, không bật hết một lúc
warn_unused_configs = true
warn_redundant_casts = true
warn_unused_ignores = true
warn_return_any = true
no_implicit_optional = true
check_untyped_defs = true
disallow_untyped_defs = true
disallow_incomplete_defs = true

# Thư viện chưa có type stub — bỏ qua, đừng để nó chặn cả build
[[tool.mypy.overrides]]
module = ["celery.*", "flower.*", "minio.*", "pyotp.*", "qrcode.*", "slowapi.*"]
ignore_missing_imports = true

# Test được thoải mái hơn: fixture của pytest vốn khó khai kiểu
[[tool.mypy.overrides]]
module = "tests.*"
disallow_untyped_defs = false
```

### `plugins = ["pydantic.mypy"]` — vì sao cần

Pydantic sinh `__init__` **lúc chạy** từ các field. mypy không thấy điều đó, nên mặc định nó
không kiểm tra được lời gọi `AssetCreate(title=..., price=...)`. Plugin dạy mypy hiểu chữ ký
thật:

```python
AssetCreate(title="X", price="12.50", format="glb")   # thiếu polygon_count → plugin bắt được
```

**SQLAlchemy 2.0 thì không cần plugin.** Bản 1.x cần `sqlalchemy2-stubs` + plugin; 2.0 khai kiểu
natively qua `Mapped[...]`. Đây là một lý do nữa để dùng cú pháp 2.0 ở chương 5 thay vì
`Column()`.

### Bật dần trên codebase đã có

Bật `strict = true` ngay sẽ cho ra 400 lỗi và bạn tắt nó đi trong 10 phút. Cách chạy được:

```toml
# Bước 1: chạy được đã, chưa ép gì
[tool.mypy]
files = ["src"]
ignore_missing_imports = true

# Bước 2: siết từng domain một khi đã dọn xong
[[tool.mypy.overrides]]
module = "src.assets.*"
disallow_untyped_defs = true
```

Siết từ **domain mới nhất** trở đi, không sửa ngược. Mỗi lần đụng file cũ thì dọn luôn file đó.

```bash
uv run mypy src
```

### Bẫy 21.1 — `# type: ignore` trống

```python
result = ham_la()  # type: ignore              # ❌ tắt MỌI lỗi ở dòng này, mãi mãi
result = ham_la()  # type: ignore[no-any-return]   # ✅ chỉ tắt đúng một loại
```

`warn_unused_ignores = true` trong cấu hình ở trên sẽ báo khi một `ignore` không còn cần thiết
nữa — nếu không, chúng tích tụ và che lỗi thật.

---

## 21.3 CI với GitHub Actions

Bốn lệnh trong `CLAUDE.md` (`pytest`, `ruff check`, `uv sync --dry-run`, `docker compose ps`)
đang phụ thuộc vào trí nhớ con người. Đưa vào máy:

```yaml
# .github/workflows/ci.yml
name: CI

on:
  push:
    branches: [main]
  pull_request:

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true          # push mới huỷ lần chạy cũ, đỡ tốn phút

jobs:
  kiem-tra:
    runs-on: ubuntu-latest
    timeout-minutes: 15

    services:
      postgres:
        image: postgres:17-alpine
        env:
          POSTGRES_USER: voxel
          POSTGRES_PASSWORD: voxel
          POSTGRES_DB: voxel_test
        ports: ["5433:5432"]
        options: >-
          --health-cmd "pg_isready -U voxel"
          --health-interval 10s --health-timeout 5s --health-retries 5

      redis:
        image: redis:8-alpine
        ports: ["6380:6379"]
        options: >-
          --health-cmd "redis-cli ping"
          --health-interval 10s --health-timeout 3s --health-retries 5

    env:
      SECRET_KEY: khoa-gia-chi-dung-trong-ci-khong-phai-bi-mat
      POSTGRES_USER: voxel
      POSTGRES_PASSWORD: voxel
      POSTGRES_DB: voxel_test
      POSTGRES_HOST: localhost
      POSTGRES_PORT: 5433
      REDIS_URL: redis://localhost:6380/0
      MINIO_ROOT_USER: ci
      MINIO_ROOT_PASSWORD: ci-password
      ENVIRONMENT: test

    steps:
      - uses: actions/checkout@v7

      - name: Cài uv
        uses: astral-sh/setup-uv@v10
        with:
          enable-cache: true
          cache-dependency-glob: uv.lock

      - name: Dựng môi trường đúng lockfile
        run: uv sync --frozen --all-extras --dev

      - name: Lint
        run: uv run ruff check --output-format=github

      - name: Định dạng
        run: uv run ruff format --check

      - name: Kiểm tra kiểu
        run: uv run mypy src

      - name: Migration khớp model
        run: |
          uv run alembic upgrade head
          uv run alembic check

      - name: Test
        run: uv run pytest -q --cov=src --cov-report=term-missing --cov-fail-under=70

      - name: Đặc tả OpenAPI không đổi ngoài ý muốn
        run: |
          uv run python -c "
          import json
          from src.main import app
          print(json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True))
          " > /tmp/openapi.json
          diff <(python -m json.tool --sort-keys openapi.json) /tmp/openapi.json \
            || { echo '::error::Đặc tả API đã đổi — commit lại openapi.json nếu là chủ ý'; exit 1; }
```

### Bảy bước đó bắt được gì

| Bước | Bắt lỗi loại nào |
|---|---|
| `uv sync --frozen` | `pyproject.toml` sửa mà quên `uv lock` — **thất bại thay vì âm thầm cài bản khác** |
| `ruff check` | Lint, import thừa, import chưa dùng |
| `ruff format --check` | Định dạng lệch — hết tranh cãi dấu cách trong review |
| `mypy src` | Chữ ký nói dối, `None` không xử lý |
| `alembic check` | **Sửa model mà quên sinh migration** |
| `pytest --cov-fail-under` | Test đỏ, hoặc coverage tụt dưới ngưỡng |
| `diff openapi.json` | Thay đổi phá vỡ tương thích với frontend |

Bước `alembic check` là bước dễ bị bỏ qua nhất và cứu nhiều nhất — nó là lỗi âm thầm kinh điển
của repo này.

### `--frozen` chứ không phải `--locked`

```bash
uv sync                # có thể tự cập nhật uv.lock
uv sync --frozen       # dùng đúng lockfile, lệch thì BÁO LỖI  ← dùng trong CI
```

Không có `--frozen`, CI có thể chạy với bộ thư viện khác máy dev, và "xanh trên CI, đỏ trên máy
tôi" bắt đầu.

### Bẫy 21.2 — `services:` không nói chuyện được với `container:`

Trong GitHub Actions, `services` bind cổng ra **máy chủ runner**, nên job chạy trực tiếp trên
runner truy cập bằng `localhost:5433`. Nhưng nếu job chạy **bên trong container** (`container:`
ở cấp job) thì phải gọi bằng **tên service** (`postgres:5432`), không phải `localhost`. Đây là
nguồn của lỗi `connection refused` trong CI mà chạy local thì tốt.

---

## 21.4 Hook trước khi commit

CI bắt lỗi lúc push. Bắt sớm hơn nữa thì đỡ một vòng chờ:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.16.6
    hooks:
      - id: ruff
        args: [--fix]
      - id: ruff-format

  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v6.0.0
    hooks:
      - id: trailing-whitespace
      - id: end-of-file-fixer
      - id: check-yaml
      - id: check-toml
      - id: check-added-large-files
        args: [--maxkb=2000]        # chặn lỡ tay commit file model 3D
      - id: detect-private-key
```

```bash
uv add --dev pre-commit
uv run pre-commit install
```

**Cố ý không đặt `pytest` và `mypy` vào hook.** Hook phải chạy dưới 2 giây; hook chậm thì người
ta gõ `--no-verify` và toàn bộ cơ chế thành vô dụng. Việc chậm để CI lo.

---

## 21.5 Kiểm chứng

```bash
# 1. mypy chạy sạch
uv run mypy src

# 2. Thử làm hỏng có chủ ý — mypy PHẢI bắt được
cat >> src/assets/service.py <<'EOF'
def ham_sai_kieu(db: Session, asset_id: int) -> Asset:
    return db.get(Asset, asset_id)      # Asset | None, không phải Asset
EOF
uv run mypy src        # mong đợi: error: Incompatible return value type
git checkout -- src/assets/service.py

# 3. Chạy toàn bộ chuỗi CI ngay tại máy trước khi push
uv sync --frozen && uv run ruff check && uv run ruff format --check \
  && uv run mypy src && uv run alembic check && uv run pytest -q

# 4. Thử workflow tại chỗ (cần Docker)
#    https://github.com/nektos/act
act pull_request
```

Bước 2 là mutation test cho chính cấu hình mypy: nếu nó **không** báo lỗi, nghĩa là `files` hoặc
`disallow_untyped_defs` chưa có tác dụng lên module đó.

---

## 21.6 Bẫy

### Bẫy 21.3 — CI xanh nhưng production vỡ

CI chạy Postgres 17 sạch bong, biến môi trường giả, không có dữ liệu thật. Nó **không** kiểm
chứng: migration chạy trên dữ liệu có sẵn, cấu hình production, hiệu năng ở quy mô thật.

CI trả lời "code này có tự mâu thuẫn không", không trả lời "code này có chạy được ngoài đời
không". Đừng nhầm hai câu đó.

### Bẫy 21.4 — Bí mật thật trong CI

Biến `SECRET_KEY` trong workflow ở trên là **giá trị giả cố ý**, và nó nằm ngay trong file để
ai đọc cũng thấy đó là đồ giả. Bí mật thật đi qua `secrets.*` của GitHub và **không bao giờ**
in ra log:

```yaml
env:
  RESEND_API_KEY: ${{ secrets.RESEND_API_KEY }}
```

Chú ý: pull request từ fork **không** nhận được secrets — đó là tính năng bảo mật, và là lý do
job nào cần secrets phải tách riêng.

### Bẫy 21.5 — Coverage đặt 100%

Ngưỡng 100% khiến người ta viết test rác cho `__repr__` để lấp chỉ số. Chương 13 đã nói: dùng
coverage để tìm **vùng chưa hề chạm tới**, dùng mutation testing để biết vùng đã chạm có được
bảo vệ không. 70% là ngưỡng lành mạnh.

### Bẫy 21.6 — mypy trên thư mục `tests`

Fixture của pytest nhận tham số không khai kiểu, `monkeypatch` trả `Any`, factory nhận
`**kwargs`. Bật `disallow_untyped_defs` cho `tests` sẽ tạo ra hàng trăm lỗi vô nghĩa. Cấu hình ở
mục 21.2 đã nới riêng cho `tests.*` — vẫn kiểm tra, nhưng không ép khai kiểu.

---

## 21.7 Tự kiểm

1. Vì sao type hint đúng cú pháp vẫn có thể **nói dối**? Cho ví dụ trong Voxel.
2. Vì sao Pydantic cần plugin mypy mà SQLAlchemy 2.0 thì không?
3. `uv sync` và `uv sync --frozen` khác nhau ra sao trong CI?
4. Bước CI nào bắt được lỗi "sửa model mà quên sinh migration"?
5. Vì sao **không** nên đặt `pytest` vào pre-commit hook?

→ [Chương 22: Tích hợp Claude vào FastAPI](22-tich-hop-llm.md)
