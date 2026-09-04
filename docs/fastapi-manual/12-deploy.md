# Chương 12 — Deploy

> **Mục tiêu:** đóng gói Voxel thành image Docker nhỏ, chạy được nhiều tiến trình, và không mắc
> những lỗi cấu hình chỉ lộ ra khi có người dùng thật.

---

## 12.1 Bốn thứ thay đổi khi rời máy dev

| | Dev | Production |
|---|---|---|
| Chạy bằng | `fastapi dev` (`--reload`) | `fastapi run` (không reload) |
| Số tiến trình | 1 | nhiều worker |
| Cấu hình | file `.env` | biến môi trường / secret manager |
| `/docs` | mở | ẩn |
| Lỗi | in traceback | ghi log có cấu trúc, trả về mã lỗi chung |

Quên `--reload` là lỗi nghiêm trọng nhất: nó tốn gấp nhiều lần tài nguyên, không ổn định, và
theo dõi thay đổi file suốt vòng đời process.

---

## 12.2 Dockerfile

```dockerfile
# ---------- Tầng 1: dựng môi trường ----------
FROM python:3.14-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Cài phụ thuộc TRƯỚC, không kèm mã nguồn — để Docker cache lại tầng này
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-dev

# Giờ mới copy mã nguồn
COPY . /app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---------- Tầng 2: image chạy thật ----------
FROM python:3.14-slim-bookworm

RUN groupadd --system --gid 1001 voxel \
 && useradd --system --uid 1001 --gid voxel voxel

WORKDIR /app
COPY --from=builder --chown=voxel:voxel /app /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER voxel
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; \
sys.exit(0 if urllib.request.urlopen('http://localhost:8000/api/v1/health', timeout=2).status == 200 else 1)"

CMD ["fastapi", "run", "src/main.py", "--host", "0.0.0.0", "--port", "8000"]
```

### Vì sao tách hai tầng

Tầng `builder` chứa `uv`, cache tải gói, file tạm. Image cuối chỉ lấy thư mục `/app` đã dựng
xong → nhỏ hơn đáng kể và **ít bề mặt tấn công hơn** (không có trình biên dịch, không có công
cụ quản lý gói).

### Vì sao cài phụ thuộc trước khi copy mã nguồn

Docker cache theo tầng: một tầng đổi thì mọi tầng sau phải dựng lại. Mã nguồn đổi mỗi commit,
`uv.lock` đổi vài tuần một lần. Cài phụ thuộc trước nghĩa là **sửa một dòng code chỉ dựng lại
tầng cuối** — build từ 90 giây xuống 5 giây.

`--mount=type=bind` đưa `uv.lock` vào chỉ trong lúc chạy lệnh đó, không tạo tầng chứa file.

### Ba biến môi trường của `uv`

| Biến | Tác dụng |
|---|---|
| `UV_COMPILE_BYTECODE=1` | Biên dịch sẵn `.pyc` lúc build → khởi động nhanh hơn |
| `UV_LINK_MODE=copy` | Copy thay vì hardlink — tránh cảnh báo khi cache khác filesystem |
| `UV_PYTHON_DOWNLOADS=never` | Dùng Python của image, không tải thêm bản khác |

### `.dockerignore` — bắt buộc

```
.venv/
.git/
__pycache__/
*.pyc
.pytest_cache/
.ruff_cache/
.env
.env.*
!.env.example
docs/
tests/
*.md
```

Không có file này, `COPY . /app` nuốt cả `.venv` (hàng trăm MB, và là venv của **Windows** —
hoàn toàn vô dụng trong Linux container) lẫn `.env` chứa mật khẩu thật.

### Bẫy 12.1 — Chạy bằng root

Không có `USER voxel`, container chạy root. Kẻ khai thác được lỗ hổng RCE sẽ có root trong
container, và từ đó tấn công tiếp ra host dễ hơn nhiều. Một dòng `USER` là biện pháp rẻ nhất
trong toàn bộ chương này.

---

## 12.3 Số worker

```bash
fastapi run src/main.py --workers 4
# tương đương:
uvicorn src.main:app --host 0.0.0.0 --port 8000 --workers 4
```

**Công thức khởi điểm:** `workers = (2 × số core) + 1`.

Nhưng đó chỉ là điểm bắt đầu. Ràng buộc thật thường là **RAM** và **số kết nối DB**:

```
Mỗi worker là một process Python riêng, RAM riêng (~80–150MB cho app cỡ Voxel).
Mỗi worker có pool SQLAlchemy riêng: pool_size + max_overflow kết nối.
```

### Bẫy 12.2 — Cạn kết nối Postgres

```
4 worker × (pool_size=5 + max_overflow=10) = 60 kết nối
Postgres mặc định: max_connections = 100
```

Thêm một dịch vụ nữa, hoặc scale lên 8 worker → `FATAL: sorry, too many clients already`, và
**toàn bộ app chết** chứ không chỉ chậm.

Tính ngược lại từ giới hạn của DB:

```python
pool_size = max(2, (max_connections * 0.8 // workers) - max_overflow)
```

Hoặc dùng **PgBouncer** đứng giữa. Với deploy nhỏ, nhớ con số này là đủ.

### Container thì mấy worker?

Khuyến nghị hiện tại: **một worker mỗi container**, rồi scale số container bằng Kubernetes /
ECS / `docker compose --scale`. Lý do: orchestrator đã biết cách khởi động lại, cân bằng tải và
giới hạn tài nguyên — worker lồng trong container làm hai lớp quản lý chồng nhau.

Deploy trên một VPS đơn thì `--workers` là cách đơn giản và đúng.

> **Gunicorn còn cần không?** Không. Trước đây phải dùng
> `gunicorn -k uvicorn.workers.UvicornWorker` để có process manager. Uvicorn hiện tự quản lý
> worker, và `fastapi run` gọi thẳng uvicorn. Bỏ được một lớp phụ thuộc.

---

## 12.4 Compose cho production

```yaml
# docker-compose.prod.yml
services:
  migrate:
    image: voxel-api:${TAG:-latest}
    command: alembic upgrade head
    env_file: [.env.production]
    depends_on:
      pg_db: {condition: service_healthy}
    restart: "no"

  api:
    image: voxel-api:${TAG:-latest}
    env_file: [.env.production]
    depends_on:
      migrate: {condition: service_completed_successfully}
    restart: unless-stopped
    deploy:
      resources:
        limits: {cpus: "1.0", memory: 512M}
    ports: ["8000:8000"]

  pg_db:
    image: postgres:17-alpine
    environment:
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      POSTGRES_DB: ${POSTGRES_DB}
    volumes: [pg_data:/var/lib/postgresql/data]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER}"]
      interval: 10s
      retries: 5
    restart: unless-stopped

volumes:
  pg_data:
```

Ba điều kiện `depends_on` xâu chuỗi đúng thứ tự: DB khoẻ → migrate xong → API chạy. Không có
chúng, API khởi động trước khi bảng tồn tại và chết trong vòng lặp restart.

---

## 12.5 Đứng sau reverse proxy

```nginx
location / {
    proxy_pass http://api:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

```bash
fastapi run src/main.py --proxy-headers --forwarded-allow-ips="*"
```

Không có `--proxy-headers`, FastAPI tưởng mọi request đến từ IP của nginx và dùng `http` thay vì
`https` khi sinh URL — khiến redirect đưa người dùng từ HTTPS về HTTP.

`--forwarded-allow-ips="*"` chỉ an toàn khi app **chỉ** nhận được kết nối từ proxy (mạng nội bộ
Docker). Nếu port 8000 mở ra Internet, ai cũng giả mạo được `X-Forwarded-For`.

### App đặt dưới đường dẫn con

```python
app = FastAPI(root_path="/api")      # nginx: location /api/ { proxy_pass ...; }
```

Không khai `root_path`, `/docs` sẽ trỏ tới `/openapi.json` thay vì `/api/openapi.json` và trang
docs trắng trơn.

---

## 12.6 Log

`print()` không đủ trên production: không có mức độ, không có thời gian, không lọc được.

```python
# src/logging_config.py
import json
import logging
import sys
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        for key in ("request_id", "user_id", "path", "duration_ms"):
            if (value := getattr(record, key, None)) is not None:
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(debug: bool) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(levelname)s %(name)s: %(message)s") if debug else JsonFormatter()
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.DEBUG if debug else logging.INFO)
```

Log JSON để hệ thống thu thập (Loki, CloudWatch, Datadog) lọc được theo trường. Lúc dev thì
format người đọc dễ hơn — cùng một hàm, rẽ theo `debug`.

**Ghi ra stdout, không ghi ra file.** Container không có nơi lưu file bền, và mọi nền tảng đều
thu log từ stdout.

### Bẫy 12.3 — Log lọt dữ liệu cá nhân

Email, token, số điện thoại, nội dung request lọt vào log là vi phạm quyền riêng tư và có thể vi
phạm quy định. Đặc biệt chú ý `echo=True` của SQLAlchemy — nó in **mọi tham số truy vấn**.

---

## 12.7 Health check

```python
@router.get("/health", tags=["health"])
def health(settings: AppSettings):
    """Liveness: tiến trình còn sống. KHÔNG kiểm tra DB."""
    return {"status": "ok", "version": settings.version}


@router.get("/health/ready", tags=["health"])
def readiness(db: DbSession):
    """Readiness: sẵn sàng nhận traffic — có kiểm tra phụ thuộc."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(503, "Không kết nối được cơ sở dữ liệu") from exc
    return {"status": "ready"}
```

**Vì sao tách hai:** liveness dùng để quyết định *có khởi động lại container không*. Nếu nó
kiểm tra DB, thì DB chập chờn 30 giây sẽ khiến orchestrator giết và khởi động lại **mọi**
container API — biến sự cố nhỏ thành sự cố toàn hệ thống.

Readiness thì đúng là phải kiểm tra phụ thuộc: nó chỉ quyết định *có gửi request tới container
này không*.

---

## 12.8 Chọn nơi deploy

| Nơi | Ưu | Nhược |
|---|---|---|
| **VPS + Docker Compose** (Hetzner, DigitalOcean) | Rẻ, kiểm soát hết, học được nhiều | Tự lo backup, TLS, giám sát |
| **Railway / Render / Fly.io** | Push git là chạy, có Postgres kèm | Đắt dần theo quy mô |
| **FastAPI Cloud** | `fastapi deploy`, cùng nhóm phát triển framework | Còn mới, ràng buộc nhà cung cấp |
| **AWS ECS / GCP Cloud Run** | Chuẩn công nghiệp, tự scale | Cấu hình phức tạp nhất |

Với Voxel (dự án học), **VPS + Compose** dạy nhiều nhất: bạn thấy tận mắt migration chạy lúc
nào, log đi đâu, container chết vì sao. Railway hợp khi muốn có URL demo trong 10 phút.

---

## 12.9 Kiểm chứng

```bash
# 1. Build và xem kích thước image
docker build -t voxel-api:test .
docker images voxel-api:test          # mong đợi ~200–300MB, không phải 1.5GB

# 2. Không chạy bằng root
docker run --rm voxel-api:test whoami          # → voxel

# 3. Không có bí mật trong image
docker run --rm voxel-api:test sh -c "ls -a /app | grep -c '^\.env$'"   # → 0

# 4. Khởi động với biến môi trường thật (không có file .env)
docker run --rm -p 8000:8000 \
  -e SECRET_KEY=xxx -e POSTGRES_USER=voxel -e POSTGRES_PASSWORD=xxx \
  -e POSTGRES_DB=voxel -e POSTGRES_HOST=host.docker.internal \
  voxel-api:test

# 5. Health check
curl -f http://localhost:8000/api/v1/health && echo " OK"

# 6. /docs PHẢI 404 khi DEBUG=false
curl -o /dev/null -w "%{http_code}\n" http://localhost:8000/docs      # → 404

# 7. Tắt êm: Ctrl-C phải kết thúc trong vài giây, không treo
```

Lệnh 6 là mutation test cho cấu hình production: nếu trả 200, biến `DEBUG` chưa được truyền
đúng vào container.

---

## 12.10 Bẫy còn lại

### Bẫy 12.4 — `--host 127.0.0.1` trong container

Container chỉ nghe trên loopback **của chính nó** → Docker không route được traffic vào. Triệu
chứng: container "chạy bình thường", log không có gì, mà `curl` từ ngoài luôn
`connection refused`. Trong container luôn dùng `--host 0.0.0.0`.

### Bẫy 12.5 — Không tắt êm

Uvicorn nhận `SIGTERM` và chờ request đang chạy xong. Nhưng nếu app khởi động bằng shell script
không forward tín hiệu, process con không bao giờ nhận được `SIGTERM` và bị `SIGKILL` sau 10
giây — cắt đứt request đang dở. Dùng `CMD ["fastapi", "run", ...]` dạng **exec form** (mảng
JSON) như trong Dockerfile ở trên, không dùng dạng chuỗi.

### Bẫy 12.6 — Múi giờ container là UTC

Đúng, và **nên** giữ nguyên. Mọi thời gian lưu ở UTC, chỉ đổi sang giờ địa phương ở tầng hiển
thị. Cài `TZ=Asia/Ho_Chi_Minh` cho container là bắt đầu một chuỗi lỗi khó lần khi có nhiều máy
chủ.

### Bẫy 12.7 — Cache Docker giữ lại `uv.lock` cũ

Nếu build dùng cache mà `uv.lock` không đổi, tầng cài phụ thuộc được tái dùng — đúng như thiết
kế. Nhưng sửa `pyproject.toml` mà **quên chạy `uv lock`** thì image dùng lock cũ, còn máy dev
dùng bản mới → "chạy trên máy tôi thì được". Thêm `uv sync --dry-run` vào CI để chặn.

---

## 12.11 Tự kiểm

1. Vì sao cài phụ thuộc trước khi `COPY` mã nguồn?
2. `4 worker × pool_size 5 × max_overflow 10` — vấn đề gì với Postgres mặc định?
3. Liveness và readiness khác nhau ra sao? Hậu quả nếu liveness kiểm tra DB?
4. Vì sao `--host 0.0.0.0` trong container, còn ngoài container thì không nên?
5. Thiếu `--proxy-headers` sau nginx thì hỏng cái gì?

→ [Chương 13: Testing](13-testing.md)
