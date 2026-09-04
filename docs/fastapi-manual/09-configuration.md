# Chương 9 — Configuration

> **Mục tiêu:** một nguồn cấu hình duy nhất, có kiểu, được validate lúc khởi động — để app
> **không chạy được** nếu cấu hình sai, thay vì nổ giữa chừng lúc 3 giờ sáng.

---

## 9.1 Vấn đề với `os.environ`

```python
DEBUG = os.environ.get("DEBUG", "false") == "true"       # so chuỗi bằng tay
PORT = int(os.environ.get("PORT", 8000))                  # ném ValueError ở chỗ nào đó
SECRET = os.environ["SECRET_KEY"]                         # KeyError lúc request đầu tiên
```

Bốn khuyết điểm: không có kiểu, không validate, lỗi xuất hiện **muộn**, và không ai biết app
cần những biến nào nếu không đọc hết code.

`pydantic-settings` giải quyết cả bốn bằng cách coi cấu hình như **một schema Pydantic**.

**So với NestJS:** `@nestjs/config` + `Joi` schema validation, gộp làm một và có kiểu sẵn.

---

## 9.2 `Settings`

```python
# src/config.py
from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",           # bỏ qua biến lạ trong .env
        case_sensitive=False,     # POSTGRES_USER ↔ postgres_user
    )

    # --- Ứng dụng ---
    app_name: str = "Voxel"
    version: str = "1.0.0"
    api_prefix: str = "/api/v1"
    environment: Literal["local", "test", "staging", "production"] = "local"
    debug: bool = False

    # --- Bảo mật: KHÔNG có giá trị mặc định ---
    secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=14, ge=1, le=90)

    # --- Cơ sở dữ liệu ---
    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_host: str = "localhost"
    postgres_port: int = 5433

    # --- MinIO ---
    minio_endpoint: str = "localhost:9000"
    minio_root_user: str
    minio_root_password: str
    minio_bucket: str = "voxel-assets"

    # --- CORS ---
    cors_origins: list[str] = ["http://localhost:3000"]

    @computed_field
    @property
    def postgres_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @computed_field
    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

### Cơ chế: `pydantic-settings` tìm giá trị ở đâu

Theo thứ tự ưu tiên, **cao nhất thắng**:

```
1. Tham số truyền thẳng:  Settings(debug=True)
2. Biến môi trường:       export DEBUG=true
3. File .env
4. Secrets directory (Docker secrets)
5. Giá trị mặc định trong class
```

Ưu tiên 2 > 3 là chi tiết quan trọng: trên production không có file `.env`, biến môi trường thật
sẽ được dùng. Cùng một class, không phải rẽ nhánh code.

### Vì sao `@lru_cache`

Không có nó, mỗi lần gọi `get_settings()` sẽ **đọc lại file `.env` từ đĩa** và validate lại toàn
bộ. Một request chạm 5 chỗ dùng settings = 5 lần đọc file.

`@lru_cache` biến nó thành singleton — đọc một lần, dùng suốt đời process. Đây chính là scope
`DEFAULT` của NestJS, làm bằng một decorator có sẵn trong thư viện chuẩn.

Hệ quả cần nhớ: **đổi `.env` phải khởi động lại app.** Điều đó là đúng — cấu hình đổi giữa
chừng là nguồn của lỗi không tái hiện được.

---

## 9.3 Validate lúc khởi động

Sức mạnh thật của cách này: app **từ chối khởi động** khi cấu hình sai.

```
pydantic_core._pydantic_core.ValidationError: 2 validation errors for Settings
secret_key
  Field required [type=missing, input_value={...}, input_type=dict]
postgres_port
  Input should be a valid integer, unable to parse string as an integer
  [type=int_parsing, input_value='cong5433', input_type=str]
```

Thông báo chỉ đúng biến nào, sai kiểu gì. So với `KeyError: 'SECRET_KEY'` xuất hiện lúc user đầu
tiên đăng nhập — khác biệt giữa "phát hiện lúc deploy" và "phát hiện qua ticket khách hàng".

### Ràng buộc chéo giữa các biến

```python
from pydantic import model_validator


@model_validator(mode="after")
def kiem_tra_production(self):
    if self.environment == "production":
        if self.debug:
            raise ValueError("Không được bật debug trên production")
        if len(self.secret_key) < 32:
            raise ValueError("secret_key phải dài ít nhất 32 ký tự trên production")
        if "localhost" in " ".join(self.cors_origins):
            raise ValueError("cors_origins còn chứa localhost trên production")
    return self
```

Ba dòng này chặn ba sự cố production kinh điển. Chúng chỉ chạy khi `ENVIRONMENT=production`, nên
không cản trở lúc dev.

### Bẫy 9.1 — `list[str]` trong `.env` phải là JSON

```bash
CORS_ORIGINS=http://a.com,http://b.com          # ❌
```

```
SettingsError: error parsing value for field "cors_origins" from source "DotEnvSettingsSource"
```

`pydantic-settings` parse kiểu phức tạp (`list`, `dict`, model lồng nhau) bằng **JSON**:

```bash
CORS_ORIGINS=["http://a.com","http://b.com"]     # ✅
```

Muốn dùng dấu phẩy cho dễ đọc thì tự parse:

```python
@field_validator("cors_origins", mode="before")
@classmethod
def tach_dau_phay(cls, v):
    if isinstance(v, str) and not v.startswith("["):
        return [item.strip() for item in v.split(",") if item.strip()]
    return v
```

`mode="before"` chạy **trước** khi Pydantic thử ép kiểu, nên nó nhận được chuỗi thô.

---

## 9.4 Nhiều môi trường

### Cách 1 — chọn file theo biến `ENV`

```python
import os

env = os.getenv("ENV", "local")

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", f".env.{env}"),      # file sau ghi đè file trước
        extra="ignore",
    )
```

```
.env              ← giá trị chung, commit được (không chứa bí mật)
.env.local        ← máy dev, .gitignore
.env.test         ← chạy test, commit được (toàn giá trị giả)
.env.production   ← KHÔNG tồn tại; production dùng biến môi trường thật
```

### Cách 2 — class con cho từng môi trường

```python
class TestSettings(Settings):
    environment: Literal["test"] = "test"
    postgres_db: str = "voxel_test"
    access_token_expire_minutes: int = 5
```

Dùng trong `conftest.py`:

```python
@pytest.fixture(scope="session", autouse=True)
def _override_settings():
    app.dependency_overrides[get_settings] = lambda: TestSettings()
    yield
    app.dependency_overrides.clear()
```

Cách 2 rõ ràng hơn cho test vì cấu hình test **nằm trong code**, không phụ thuộc file có tồn tại
hay không trên máy người chạy.

### `.env.example` — hợp đồng của dự án

```bash
# .env.example — commit file này, KHÔNG commit .env
ENV=local
DEBUG=true
API_PREFIX=/api/v1

SECRET_KEY=            # sinh bằng: python -c "import secrets;print(secrets.token_urlsafe(32))"

POSTGRES_USER=voxel
POSTGRES_PASSWORD=
POSTGRES_DB=voxel
POSTGRES_HOST=localhost
POSTGRES_PORT=5433

MINIO_ROOT_USER=
MINIO_ROOT_PASSWORD=
MINIO_BUCKET=voxel-assets

CORS_ORIGINS=["http://localhost:3000"]
```

Đây là **tài liệu duy nhất** trả lời "cần biến gì để chạy dự án". Thêm biến bắt buộc mà quên cập
nhật file này thì đồng nghiệp mới clone về sẽ không chạy được và không hiểu vì sao.

Ép bằng test:

```python
def test_env_example_day_du():
    """Mọi field bắt buộc của Settings phải có mặt trong .env.example."""
    example_keys = {
        line.split("=")[0].strip().lower()
        for line in Path(".env.example").read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.strip().startswith("#")
    }
    required = {
        name for name, f in Settings.model_fields.items() if f.is_required()
    }
    assert required <= example_keys, f"Thiếu trong .env.example: {required - example_keys}"
```

Test này bắt lỗi mà không con người nào nhớ kiểm tra.

---

## 9.5 Dùng settings ở đâu

```python
# Trong route/dependency — cách chuẩn, override được khi test
from src.dependencies import AppSettings

@router.get("/info")
def info(settings: AppSettings):
    return {"app": settings.app_name, "env": settings.environment}
```

```python
# Ở cấp module — chấp nhận được với thứ chỉ đọc một lần lúc khởi động
settings = get_settings()
engine = create_engine(settings.postgres_url)
```

Khác biệt: cách 1 **override được** bằng `dependency_overrides` trong test; cách 2 thì không, vì
giá trị đã bị "đóng băng" lúc import. Dùng cách 2 chỉ cho engine, app title — những thứ vốn dĩ
gắn với vòng đời process.

### Bẫy 9.2 — Gọi `get_settings()` ở cấp module trong file bị import sớm

Đây chính là bẫy `src/__init__.py` ở chương 1, nhìn từ góc khác. `src/database.py` gọi
`get_settings()` ngay lúc import; nếu `src/__init__.py` import `database`, thì **mọi** thao tác
với `src` — kể cả `import src.config` trong một test không đụng DB — đều yêu cầu đủ biến môi
trường.

Quy tắc: file càng bị import sớm, càng ít được làm việc lúc import.

---

## 9.6 Kiểm chứng

```bash
# 1. In cấu hình đang có hiệu lực (che bí mật)
uv run python -c "
from src.config import get_settings
s = get_settings()
print(s.model_dump_json(indent=2, exclude={'secret_key','postgres_password','minio_root_password'}))
"

# 2. Thiếu biến bắt buộc → phải NỔ NGAY, không phải chạy rồi lỗi sau
SECRET_KEY= uv run python -c "from src.config import Settings; Settings()"

# 3. Sai kiểu → nổ với thông báo chỉ đúng biến
POSTGRES_PORT=abc uv run python -c "from src.config import Settings; Settings()"

# 4. Biến môi trường thắng .env
APP_NAME=TuBienMoiTruong uv run python -c "
from src.config import Settings; print(Settings().app_name)"     # → TuBienMoiTruong
```

Lệnh 2 và 3 là **mutation test cho cấu hình**: nếu chúng *không* nổ, nghĩa là bạn đã lỡ đặt giá
trị mặc định cho thứ không được có mặc định.

---

## 9.7 Bẫy còn lại

### Bẫy 9.3 — `extra="ignore"` che lỗi gõ nhầm

```bash
SECRET_KEY_=abc          # thừa dấu gạch dưới
```

Với `extra="ignore"`, biến này bị bỏ qua **im lặng**, và `secret_key` báo thiếu — nhưng bạn nhìn
file `.env` thấy "rõ ràng có mà". Đổi sang `extra="forbid"` khi debug để nó chỉ thẳng biến lạ.

Voxel giữ `"ignore"` vì `.env` dùng chung với `docker-compose.yml` (chứa `POSTGRES_PORT` cho
Docker mà `Settings` cũng đọc). Đây là đánh đổi có chủ ý.

### Bẫy 9.4 — Bí mật lọt vào log

```python
logger.info("Settings: %s", settings)              # ❌ in cả mật khẩu
logger.info("Settings: %s", settings.model_dump(exclude={"secret_key", "postgres_password"}))
```

Chặt hơn: dùng `SecretStr`.

```python
from pydantic import SecretStr

secret_key: SecretStr
postgres_password: SecretStr
```

`print(settings.secret_key)` in ra `**********`; lấy giá trị thật phải gọi rõ ràng
`.get_secret_value()`. Việc "lộ bí mật" trở thành một hành động **cố ý, grep được**.

### Bẫy 9.5 — `.env` bị commit

Kiểm tra ngay:

```bash
git ls-files --error-unmatch .env 2>/dev/null && echo "NGUY HIỂM: .env đang được git theo dõi"
```

Nếu đã lỡ commit: `git rm --cached .env`, thêm vào `.gitignore`, và **đổi mọi bí mật** — lịch sử
git vẫn còn giá trị cũ.

---

## 9.8 Tự kiểm

1. Thứ tự ưu tiên giữa biến môi trường và file `.env`? Vì sao thứ tự đó hợp lý cho production?
2. Vì sao `get_settings` cần `@lru_cache`? Hệ quả khi đổi `.env` lúc app đang chạy?
3. Viết `CORS_ORIGINS=a.com,b.com` trong `.env` thì lỗi gì? Vì sao?
4. `SecretStr` bảo vệ khỏi điều gì?
5. Khi nào nên dùng `settings = get_settings()` ở cấp module, khi nào phải qua `Depends`?

→ [Chương 10: Tài liệu API với OpenAPI](10-openapi-swagger.md)
