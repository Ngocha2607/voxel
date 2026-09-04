# Chương 19 — Chạy nền với Celery

> **Mục tiêu:** đưa việc xử lý model 3D ra khỏi vòng đời request, và hiểu vì sao "chạy nền"
> kéo theo một loạt vấn đề mới mà `BackgroundTasks` giấu đi.

---

## 19.1 Vì sao `BackgroundTasks` không đủ

Phụ lục B kết thúc bằng `background.add_task(process_asset_file, asset.id)`. Nó chạy **trong
cùng tiến trình uvicorn**, sau khi response đã gửi. Với việc mất 2 giây thì ổn. Với việc convert
`.blend` 500MB mất 90 giây thì không:

| Vấn đề | `BackgroundTasks` | Hàng đợi thật |
|---|---|---|
| Deploy giữa chừng | Tác vụ **mất sạch**, không dấu vết | Còn trong hàng đợi, worker mới nhặt tiếp |
| Tác vụ lỗi | Không ai biết, không thử lại | Retry có backoff, hết lượt thì vào hàng chờ xử lý tay |
| Tác vụ tốn CPU | Chiếm CPU của chính API | Chạy ở tiến trình/máy khác |
| Xem trạng thái | Không có | Có `task_id`, tra được |
| Chạy theo lịch | Không có | Celery Beat |

Ranh giới rút gọn: **dưới 5 giây và mất cũng không sao** → `BackgroundTasks`. Ngược lại → hàng
đợi.

### Chọn công cụ nào

| | Celery | ARQ | Dramatiq |
|---|---|---|---|
| Kiểu | Đồng bộ, prefork | Bất đồng bộ (asyncio) | Đồng bộ |
| Broker | Redis / RabbitMQ | Redis | Redis / RabbitMQ |
| Lịch định kỳ | Beat (có sẵn) | có | cần plugin |
| Giao diện theo dõi | Flower | không | không |
| Tài liệu / StackOverflow | Rất nhiều | Ít | Vừa |

**Voxel chọn Celery.** Lý do khớp với lựa chọn đã chốt từ chương 5: toàn bộ code là **đồng bộ**
(SQLAlchemy sync), và việc xử lý model 3D là **tốn CPU**, không phải tốn I/O. ARQ là async-first
— dùng nó nghĩa là lại rơi vào đúng cái bẫy "gọi code đồng bộ trong hàm async" ở chương 11, chỉ
là ở tiến trình khác.

Nếu sau này Voxel chuyển sang SQLAlchemy async thì ARQ mới là lựa chọn đúng.

```bash
uv add "celery[redis]" redis
uv add --dev flower
```

---

## 19.2 Redis làm broker

```yaml
# docker-compose.yml
  redis:
    image: redis:8-alpine
    container_name: voxel_redis
    restart: unless-stopped
    command: redis-server --appendonly yes --maxmemory 512mb --maxmemory-policy noeviction
    ports:
      - "6380:6379"          # 6380 để tránh đụng Redis cài sẵn
    volumes:
      - redis_data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 3s
      retries: 5

volumes:
  redis_data:
```

**`--maxmemory-policy noeviction`** là chi tiết bắt buộc, không phải tuỳ chọn. Chính sách mặc
định của Redis khi đầy bộ nhớ là **xoá bớt key cũ** — với cache thì đúng, với hàng đợi việc thì
đó là **âm thầm vứt mất tác vụ của người dùng**. `noeviction` khiến Redis báo lỗi thay vì xoá.

**`--appendonly yes`** để hàng đợi sống sót qua lần restart Redis.

---

## 19.3 Ứng dụng Celery

```python
# src/worker.py
from celery import Celery

from .config import get_settings

settings = get_settings()

celery_app = Celery(
    "voxel",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["src.assets.tasks", "src.notifications.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],          # KHÔNG dùng pickle — xem Bẫy 19.1
    timezone="Asia/Ho_Chi_Minh",
    enable_utc=True,

    task_acks_late=True,              # chỉ báo xong SAU KHI chạy xong
    task_reject_on_worker_lost=True,  # worker chết giữa chừng → trả việc lại hàng đợi
    worker_prefetch_multiplier=1,     # mỗi worker nhận 1 việc — hợp với việc dài

    task_soft_time_limit=300,         # 5 phút: ném SoftTimeLimitExceeded, dọn dẹp được
    task_time_limit=360,              # 6 phút: giết thẳng tay
    result_expires=86400,             # kết quả tự hết hạn sau 1 ngày
)
```

### Bốn tham số đáng giá nhất

**`task_acks_late=True`** — mặc định Celery báo "đã nhận" *trước khi* chạy. Worker chết giữa
chừng thì việc **biến mất**. Bật lên thì báo *sau khi* chạy xong, worker chết thì việc quay lại
hàng đợi. Đánh đổi: việc có thể chạy **hai lần** — nên xem mục 19.5 về tính bất biến.

**`worker_prefetch_multiplier=1`** — mặc định mỗi worker giành sẵn 4 việc vào bộ nhớ riêng. Với
việc ngắn thì tốt (đỡ round-trip); với việc dài 90 giây thì thành ra: một worker ôm 4 việc, ba
worker khác ngồi chơi. Đặt về 1.

**`task_soft_time_limit` < `task_time_limit`** — soft ném exception bắt được (kịp cập nhật DB,
kịp báo lỗi cho user); hard `SIGKILL`. Chênh nhau ~60 giây để có chỗ dọn dẹp.

**`result_expires`** — không có nó, mỗi kết quả nằm lại trong Redis **vĩnh viễn**. Sau vài tháng
Redis đầy vì toàn kết quả không ai đọc.

---

## 19.4 Viết task

```python
# src/assets/tasks.py
import logging

from celery.exceptions import SoftTimeLimitExceeded

from src.database import SessionLocal
from src.storage.service import get_storage
from src.worker import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="assets.process_file",
    max_retries=3,
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,        # 1s, 2s, 4s...
    retry_backoff_max=120,
    retry_jitter=True,         # thêm ngẫu nhiên — tránh cả đàn retry cùng lúc
)
def process_asset_file(self, asset_id: int) -> dict:
    """Kiểm tra file, đếm polygon, dựng thumbnail. Chạy được nhiều lần mà không hỏng."""
    with SessionLocal() as db:                    # session RIÊNG, không dùng get_db
        asset = db.get(Asset, asset_id)
        if asset is None:
            logger.warning("Asset %s không còn tồn tại, bỏ qua", asset_id)
            return {"status": "skipped"}

        if asset.processing_status == "done":     # đã xử lý rồi → thoát
            return {"status": "already_done"}

        storage = get_storage()
        try:
            asset.processing_status = "processing"
            db.commit()

            data = storage.get_bytes(asset.file_key)
            asset.polygon_count = dem_polygon(data, asset.format)

            thumb_key = f"thumbnails/{asset.id}/{uuid.uuid4().hex}.webp"
            storage.put_bytes(thumb_key, dung_thumbnail(data, asset.format), "image/webp")

            asset.thumbnail_key = thumb_key
            asset.processing_status = "done"
            db.commit()

        except SoftTimeLimitExceeded:
            asset.processing_status = "timeout"
            db.commit()
            raise
        except Exception as exc:
            db.rollback()
            asset.processing_status = "failed"
            asset.processing_error = str(exc)[:500]
            db.commit()
            raise self.retry(exc=exc)

        return {"status": "done", "polygon_count": asset.polygon_count}
```

### Gọi từ endpoint

```python
@router.post("/{asset_id}/confirm-upload", response_model=UploadAccepted, status_code=202)
def confirm_upload(asset: OwnedAsset, db: DbSession, storage: Storage):
    # ... xác minh file như phụ lục B ...
    asset.processing_status = "queued"
    db.commit()

    result = process_asset_file.delay(asset.id)     # ← trả về NGAY, không chờ
    return UploadAccepted(asset_id=asset.id, task_id=result.id)
```

**Trả `202 Accepted`, không phải `200 OK`.** 202 nghĩa là "đã nhận, đang xử lý, chưa xong" —
đúng cái đang xảy ra. Client biết phải hỏi lại hoặc mở WebSocket (chương 14).

```python
@router.get("/tasks/{task_id}", response_model=TaskStatus)
def task_status(task_id: str, user: CurrentUser):
    result = celery_app.AsyncResult(task_id)
    return TaskStatus(
        task_id=task_id,
        state=result.state,          # PENDING | STARTED | RETRY | SUCCESS | FAILURE
        result=result.result if result.successful() else None,
        error=str(result.info) if result.failed() else None,
    )
```

> **Bẫy 19.4 — `PENDING` không có nghĩa là "đang chờ".** Celery không lưu trạng thái của task
> chưa từng tồn tại: hỏi một `task_id` **bịa ra** cũng trả về `PENDING`. Muốn phân biệt "đang
> chờ thật" với "không có task này", phải tự lưu `task_id` vào bảng `assets` và đối chiếu.

---

## 19.5 Task phải chạy được nhiều lần

Đây là phần quan trọng nhất chương, và là thứ `BackgroundTasks` giấu đi.

Với `task_acks_late=True`, Celery đảm bảo **at-least-once** — ít nhất một lần, có thể nhiều
hơn. Worker bị `SIGKILL` sau khi làm xong 90% việc thì task quay lại hàng đợi và **chạy lại từ
đầu**.

Hệ quả cụ thể cho Voxel:

```python
# ❌ Chạy hai lần = trừ tiền hai lần
def refund_order(order_id: int):
    order = db.get(Order, order_id)
    payment_gateway.refund(order.total)
    order.status = "refunded"

# ✅ Kiểm tra trạng thái trước, và dùng khoá bất biến của bên thứ ba
def refund_order(order_id: int):
    order = db.get(Order, order_id)
    if order.status == "refunded":
        return {"status": "already_refunded"}
    payment_gateway.refund(order.total, idempotency_key=f"refund-{order_id}")
    order.status = "refunded"
    db.commit()
```

Ba cách làm task bất biến, theo thứ tự ưu tiên:

1. **Kiểm tra trạng thái đích trước khi làm** (`if asset.processing_status == "done": return`).
2. **Khoá bất biến (idempotency key)** khi gọi dịch vụ ngoài — thanh toán, gửi email.
3. **Khoá phân tán** trong Redis khi hai cách trên không áp dụng được:

```python
def process_asset_file(self, asset_id: int):
    lock = redis_client.lock(f"lock:asset:{asset_id}", timeout=600, blocking_timeout=0)
    if not lock.acquire():
        return {"status": "đang chạy ở worker khác"}
    try:
        ...
    finally:
        lock.release()
```

---

## 19.6 Chạy theo lịch (Beat)

```python
# src/worker.py
from celery.schedules import crontab

celery_app.conf.beat_schedule = {
    "don-file-rac-moi-dem": {
        "task": "storage.cleanup_orphans",
        "schedule": crontab(hour=3, minute=0),
    },
    "bao-cao-doanh-thu-thu-hai": {
        "task": "orders.weekly_revenue_report",
        "schedule": crontab(day_of_week=1, hour=8, minute=0),
    },
    "nhac-gio-hang-bo-quen": {
        "task": "orders.remind_abandoned_carts",
        "schedule": 3600.0,                 # mỗi giờ
    },
}
```

`cleanup_orphans` là task thật sự cần: mỗi lần user xin presigned URL rồi bỏ ngang, MinIO còn
lại một file không ai tham chiếu. Không dọn thì hoá đơn lưu trữ tăng mãi.

> **Bẫy 19.5 — Chạy hai tiến trình Beat = mọi lịch chạy hai lần.** Beat là **tiến trình riêng**
> và **chỉ được có một**. Scale worker lên 5 container thì vẫn chỉ một Beat. Với Kubernetes,
> đó là `replicas: 1`.

---

## 19.7 Chạy worker

```bash
# Linux / macOS / trong Docker
uv run celery -A src.worker.celery_app worker --loglevel=info --concurrency=4

# Beat (tiến trình RIÊNG)
uv run celery -A src.worker.celery_app beat --loglevel=info

# Theo dõi bằng giao diện web
uv run celery -A src.worker.celery_app flower --port=5555
```

### Bẫy 19.2 — Trên Windows phải đổi pool

Celery mặc định dùng pool `prefork`, dựa trên `fork()` của Unix — **Windows không có**. Chạy
thẳng sẽ lỗi hoặc treo im lặng:

```bash
# Windows, chạy tạm lúc dev
uv run celery -A src.worker.celery_app worker --loglevel=info --pool=solo
```

`--pool=solo` chạy một việc một lúc, không song song — đủ để thử, không dùng cho production.
Cách đúng: **chạy worker trong Docker** như đoạn compose dưới đây, ngay cả khi máy dev là
Windows.

```yaml
  worker:
    build: .
    command: celery -A src.worker.celery_app worker --loglevel=info --concurrency=4
    env_file: [.env]
    depends_on:
      redis: {condition: service_healthy}
      pg_db: {condition: service_healthy}
    restart: unless-stopped

  beat:
    build: .
    command: celery -A src.worker.celery_app beat --loglevel=info
    env_file: [.env]
    depends_on:
      redis: {condition: service_healthy}
    restart: unless-stopped
```

---

## 19.8 Test task

Task chỉ là **hàm Python** — test phần lõi như test service bình thường:

```python
def test_process_asset_file(db, seller, fake_storage):
    """Gọi thẳng hàm, không qua Celery."""
    asset = make_asset(db, owner=seller, processing_status="queued")
    db.commit()

    result = process_asset_file(asset_id=asset.id)      # gọi trực tiếp

    db.refresh(asset)
    assert result["status"] == "done"
    assert asset.processing_status == "done"
    assert asset.thumbnail_key is not None


def test_chay_hai_lan_khong_hong(db, seller, fake_storage):
    """Bất biến: lần hai không được làm lại và không được đổi dữ liệu."""
    asset = make_asset(db, owner=seller, processing_status="queued")
    db.commit()

    process_asset_file(asset_id=asset.id)
    db.refresh(asset)
    thumb_lan_1 = asset.thumbnail_key

    result = process_asset_file(asset_id=asset.id)      # chạy lại

    db.refresh(asset)
    assert result["status"] == "already_done"
    assert asset.thumbnail_key == thumb_lan_1           # không dựng thumbnail mới
```

Test thứ hai là test quan trọng nhất chương. **Mutation test:** xoá dòng
`if asset.processing_status == "done": return` — nó phải đỏ.

Test endpoint có xếp hàng đúng không, dùng `task_always_eager`:

```python
@pytest.fixture
def celery_eager():
    celery_app.conf.task_always_eager = True        # chạy đồng bộ ngay tại chỗ
    celery_app.conf.task_eager_propagates = True    # lỗi trong task nổi lên thành lỗi test
    yield
    celery_app.conf.task_always_eager = False
```

> **Cảnh báo:** `task_always_eager` **không** kiểm chứng được việc serialize tham số, retry, hay
> time limit — nó bỏ qua toàn bộ đường đi qua broker. Nó trả lời "endpoint có gọi task không",
> không trả lời "task có chạy được thật không".

---

## 19.9 Kiểm chứng

```bash
# 1. Redis sống
docker compose exec redis redis-cli ping                 # PONG

# 2. Worker thấy đủ task đã đăng ký
uv run celery -A src.worker.celery_app inspect registered

# 3. Đẩy thử một việc
uv run python -c "
from src.assets.tasks import process_asset_file
r = process_asset_file.delay(1)
print('task_id =', r.id)
print('ket qua =', r.get(timeout=120))
"

# 4. Đếm việc đang chờ trong hàng đợi
docker compose exec redis redis-cli LLEN celery

# 5. Giết worker giữa chừng — việc PHẢI quay lại hàng đợi
#    Đẩy một việc dài, rồi: docker compose kill worker
#    Bật lại: docker compose up -d worker → việc chạy lại từ đầu
# 6. Flower: http://localhost:5555
```

Bước 5 là bước duy nhất chứng minh `task_acks_late` thật sự có tác dụng. Không làm bước này thì
bạn chỉ đang *tin* là mình cấu hình đúng.

---

## 19.10 Bẫy còn lại

### Bẫy 19.1 — Truyền object thay vì id

```python
process_asset_file.delay(asset)          # ❌ không serialize được sang JSON
process_asset_file.delay(asset.id)       # ✅
```

Tham số của task phải đi qua broker dưới dạng JSON. Object SQLAlchemy thì không, và kể cả dùng
`pickle` cho được thì vẫn sai: đến lúc worker chạy, dữ liệu trong DB **đã có thể khác**. Luôn
truyền id, worker tự nạp lại bản mới nhất.

Lý do khác để giữ `accept_content=["json"]`: broker nhận `pickle` là một lỗ hổng thực thi mã từ
xa nếu Redis bị truy cập trái phép.

### Bẫy 19.3 — Truyền session DB vào task

```python
process_asset_file.delay(db, asset.id)   # ❌ session không serialize được, và đã đóng
```

Cùng lý do với Bẫy B.6. Task tự mở `SessionLocal()`.

### Bẫy 19.6 — Task nuốt lỗi

```python
try:
    ...
except Exception:
    logger.error("hỏng")        # ❌ Celery thấy task THÀNH CÔNG
```

Nuốt exception thì `task_acks_late` vô nghĩa, retry không chạy, Flower báo xanh. Bắt lỗi thì
**phải `raise` lại** (hoặc `raise self.retry(exc=exc)`).

### Bẫy 19.7 — Không giới hạn `max_retries`

Task lỗi vì lý do vĩnh viễn (file hỏng, asset đã xoá) mà retry vô hạn sẽ quay vòng mãi, chiếm
worker. Đặt `max_retries` và tách hai loại lỗi: **tạm thời** (mạng, timeout → retry) và **vĩnh
viễn** (dữ liệu sai → ghi trạng thái `failed`, không retry).

---

## 19.11 Tự kiểm

1. Ranh giới nào quyết định dùng `BackgroundTasks` hay hàng đợi?
2. Vì sao Redis của hàng đợi phải đặt `maxmemory-policy noeviction`?
3. `task_acks_late=True` được gì và kéo theo nghĩa vụ gì?
4. Ba cách làm task bất biến, xếp theo thứ tự nên dùng?
5. Vì sao truyền `asset.id` chứ không truyền `asset`? Nêu **hai** lý do.
6. `task_always_eager` **không** kiểm chứng được những gì?

→ [Chương 20: Email & khôi phục tài khoản](20-email-khoi-phuc-tai-khoan.md)
