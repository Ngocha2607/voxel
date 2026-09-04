# Chương 26 — Nhận webhook thanh toán

> **Mục tiêu:** nhận thông báo "đơn này đã trả tiền" từ cổng thanh toán mà không bị giả mạo,
> không xử lý hai lần, và không mất sự kiện. Đây là endpoint mà **làm sai thì mất tiền thật**.

Tài liệu FastAPI có mục *OpenAPI Webhooks*, nhưng nó nói về việc **mô tả** webhook mà bạn *gửi
đi*. Việc **nhận** webhook — phần khó và nguy hiểm — không nằm ở đó, cũng không nằm ở chỗ nào
khác trong tài liệu chính thức.

---

## 26.1 Vì sao webhook khó hơn một endpoint POST bình thường

| Đặc điểm | Endpoint thường | Webhook |
|---|---|---|
| Ai gọi | Frontend của bạn | **Máy chủ của người khác** |
| Xác thực | JWT của user | Chữ ký HMAC — không có phiên đăng nhập |
| Số lần gọi | Một lần | **Nhiều lần** cho cùng một sự kiện |
| Thứ tự | Theo thao tác người dùng | **Không đảm bảo** — `refunded` có thể tới trước `paid` |
| Khi bạn lỗi | Người dùng thấy và thử lại | Cổng **tự thử lại**, có thể hàng chục lần |
| Thời hạn | Người dùng chờ được vài giây | Thường **5–10 giây** rồi coi là thất bại |

Sáu dòng đó dẫn tới năm nguyên tắc, và cả chương này chỉ là hiện thực chúng:

1. **Xác minh chữ ký trên đúng byte thô** đã nhận.
2. **Chống phát lại** bằng dấu thời gian.
3. **Bất biến** theo id sự kiện — nhận mười lần, xử lý một lần.
4. **Trả 2xx thật nhanh**, việc nặng đẩy sang hàng đợi.
5. **Không tin dữ liệu trong payload** hơn mức cần thiết.

---

## 26.2 Byte thô — cái bẫy trung tâm

Chữ ký được tính trên **chuỗi byte y hệt** cổng đã gửi. Nếu bạn để FastAPI parse JSON rồi
`json.dumps` lại để kiểm tra, chữ ký **luôn sai** — thứ tự khoá, khoảng trắng, cách escape
Unicode đều có thể khác:

```python
# ❌ SAI — không bao giờ verify được
@router.post("/webhooks/payment")
def nhan(payload: PaymentEvent, x_signature: Annotated[str, Header()]):
    raw = json.dumps(payload.model_dump())      # KHÔNG phải byte gốc
    ...
```

```python
# ✅ ĐÚNG — lấy byte thô, tự validate sau
@router.post("/webhooks/payment", status_code=200)
async def nhan(request: Request, background: BackgroundTasks):
    raw: bytes = await request.body()
    ...
```

Hệ quả: endpoint **phải** là `async def` (vì `await request.body()`), và vì Voxel dùng
SQLAlchemy đồng bộ, mọi thao tác DB trong đây phải đi qua threadpool — đúng quy tắc ở mục 11.8.

Đổi lại, OpenAPI không còn biết hình dạng body. Chỗ này `openapi_extra` (mục [D.7](D-tinh-nang-fastapi-con-lai.md)) giải quyết được: khai schema bằng tay để `/docs` vẫn đúng.

```python
@router.post(
    "/webhooks/payment",
    status_code=200,
    summary="Nhận webhook từ cổng thanh toán",
    openapi_extra={
        "requestBody": {
            "content": {"application/json": {"schema": PaymentEvent.model_json_schema()}},
            "required": True,
        }
    },
)
async def nhan_webhook(request: Request): ...
```

---

## 26.3 Xác minh chữ ký

Mỗi cổng có định dạng header riêng — **đọc tài liệu của họ**, đừng đoán. Dạng phổ biến (kiểu
Stripe) là timestamp và chữ ký trong cùng một header:

```
X-Payment-Signature: t=1757000000,v1=5257a869e7ecebeda32affa62cdca3fa51cad7e77a0e56ff536d0ce8e108d8bd
```

```python
# src/payments/webhook.py
import hashlib
import hmac
import time

TOLERANCE = 300      # 5 phút


class WebhookInvalid(VoxelError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "webhook_invalid_signature"


class WebhookStale(VoxelError):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "webhook_stale"


def _tach_header(header: str) -> tuple[int, str]:
    phan = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    try:
        return int(phan["t"]), phan["v1"]
    except (KeyError, ValueError) as exc:
        raise WebhookInvalid("Header chữ ký sai định dạng") from exc


def xac_minh(raw: bytes, header: str, secret: str) -> None:
    ts, ky = _tach_header(header)

    if abs(time.time() - ts) > TOLERANCE:
        raise WebhookStale("Dấu thời gian quá cũ hoặc ở tương lai")

    mong_doi = hmac.new(
        secret.encode(),
        f"{ts}.".encode() + raw,          # timestamp NẰM TRONG phần được ký
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(mong_doi, ky):
        raise WebhookInvalid("Chữ ký không khớp")
```

Ba chi tiết, mỗi cái bỏ đi là một lỗ hổng:

**`hmac.compare_digest` chứ không phải `==`.** So sánh chuỗi thông thường **dừng ở byte đầu
tiên khác nhau**, nên thời gian phản hồi tiết lộ bạn đã đoán đúng bao nhiêu byte. Kẻ tấn công dò
được cả chữ ký, từng byte một. `compare_digest` chạy hằng thời gian. Cùng họ lý lẽ với việc băm
mật khẩu cả khi user không tồn tại (mục 7.3).

**Timestamp nằm trong phần được ký.** Nếu chỉ ký body, kẻ tấn công chặn được một webhook hợp lệ
có thể **phát lại nguyên văn** mãi mãi — chữ ký vẫn đúng. Ký cả timestamp thì họ không đổi được
nó mà không làm chữ ký sai.

**Cửa sổ hai chiều (`abs`).** Chỉ kiểm tra "quá cũ" thì webhook mang timestamp tương lai xa vẫn
qua, và nó không bao giờ hết hạn.

---

## 26.4 Bất biến theo id sự kiện

Cổng thanh toán đảm bảo **at-least-once**, y như Celery ở chương 19: khi bạn trả 500, timeout,
hay deploy giữa chừng, họ gửi lại. Trừ tiền hai lần là chuyện có thật.

```python
# src/payments/models.py
class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_webhook_provider_event"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))
    event_id: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(default=None)
    error: Mapped[str | None] = mapped_column(String(500), default=None)
```

Chốt bất biến ở **tầng cơ sở dữ liệu**, không phải trong Python:

```python
from sqlalchemy.dialects.postgresql import insert as pg_insert


def ghi_neu_moi(db: Session, *, provider: str, event: PaymentEvent) -> int | None:
    """Trả về id nếu là sự kiện mới; None nếu đã nhận trước đó."""
    stmt = (
        pg_insert(WebhookEvent)
        .values(
            provider=provider,
            event_id=event.id,
            event_type=event.type,
            payload=event.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(index_elements=["provider", "event_id"])
        .returning(WebhookEvent.id)
    )
    row_id = db.scalar(stmt)
    db.commit()
    return row_id
```

`ON CONFLICT DO NOTHING` + `RETURNING` làm cả hai việc trong **một câu lệnh nguyên tử**:
`None` nghĩa là đã có rồi. Cách "SELECT xem có chưa, rồi INSERT" có khe hở — hai webhook cùng
lúc sẽ cùng thấy "chưa có" và cùng xử lý (đúng loại lỗi ở mục 7.2, nhưng ở đây hậu quả là tiền).

---

## 26.5 Endpoint hoàn chỉnh

```python
# src/payments/router.py
router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/payment", status_code=200, openapi_extra={...})
async def nhan_webhook(
    request: Request,
    x_payment_signature: Annotated[str, Header()],
    db: DbSession,
    settings: AppSettings,
):
    raw = await request.body()

    # 1. Chữ ký + dấu thời gian — trước mọi thứ khác
    xac_minh(raw, x_payment_signature, settings.payment_webhook_secret.get_secret_value())

    # 2. Giờ mới parse, và vẫn validate bằng Pydantic
    try:
        event = PaymentEvent.model_validate_json(raw)
    except ValidationError as exc:
        logger.warning("Webhook sai định dạng: %s", exc.errors(include_url=False))
        raise ValidationError_("Payload không hợp lệ") from exc

    # 3. Bất biến
    row_id = await run_in_threadpool(ghi_neu_moi, db, provider="acme_pay", event=event)
    if row_id is None:
        logger.info("Webhook %s đã nhận trước đó, bỏ qua", event.id)
        return {"status": "duplicate"}          # vẫn 200 — đừng để cổng thử lại

    # 4. Xử lý ở hàng đợi, trả về ngay
    xu_ly_webhook_task.delay(row_id)
    return {"status": "accepted"}
```

Bốn bước, đúng thứ tự đó. Đảo bước 1 xuống sau bước 2 là để kẻ tấn công đẩy dữ liệu chưa xác
minh vào bộ parse của bạn.

**Trả `200` cho trùng lặp** là điểm dễ sai: trả 4xx sẽ khiến cổng coi là thất bại và **thử lại
mãi**. "Tôi đã nhận rồi" là thành công.

### Xử lý ở worker

```python
# src/payments/tasks.py
@celery_app.task(name="payments.process_webhook", max_retries=5, retry_backoff=True)
def xu_ly_webhook_task(row_id: int) -> dict:
    with SessionLocal() as db:
        row = db.get(WebhookEvent, row_id)
        if row is None or row.processed_at is not None:
            return {"status": "skipped"}        # bất biến tầng hai (chương 19)

        try:
            match row.event_type:
                case "payment.succeeded":
                    _danh_dau_da_tra(db, row.payload)
                case "payment.failed":
                    _danh_dau_that_bai(db, row.payload)
                case "payment.refunded":
                    _hoan_tien(db, row.payload)
                case _:
                    logger.info("Bỏ qua loại sự kiện chưa xử lý: %s", row.event_type)

            row.processed_at = datetime.now(UTC)
            db.commit()

        except Exception as exc:
            db.rollback()
            row.error = str(exc)[:500]
            db.commit()
            raise

        return {"status": "processed", "type": row.event_type}
```

Lưu nguyên `payload` vào DB trước khi xử lý là quyết định đáng giá: khi logic sai, bạn **chạy
lại được** từ dữ liệu gốc thay vì xin cổng gửi lại.

---

## 26.6 Thứ tự không đảm bảo → dùng máy trạng thái

Webhook `payment.refunded` có thể tới **trước** `payment.succeeded`. Xử lý tuần tự theo giả
định thứ tự là sai từ gốc; thay vào đó khai rõ những chuyển trạng thái hợp lệ:

```python
CHUYEN_HOP_LE: dict[str, set[str]] = {
    "pending":  {"paid", "failed", "cancelled"},
    "paid":     {"refunded"},
    "failed":   {"pending"},          # thử lại
    "refunded": set(),                # trạng thái cuối
    "cancelled": set(),
}


def doi_trang_thai(db: Session, order: Order, moi: str) -> bool:
    if moi == order.status:
        return False                                   # đã ở đó rồi
    if moi not in CHUYEN_HOP_LE[order.status]:
        logger.warning("Bỏ qua chuyển trạng thái không hợp lệ %s → %s (đơn %s)",
                       order.status, moi, order.id)
        return False
    order.status = moi
    return True
```

Bảng này biến "sự kiện đến sai thứ tự" từ lỗi dữ liệu thành một dòng log — và cùng lúc chặn cả
webhook giả mạo cố đưa đơn `refunded` về `paid`.

---

## 26.7 Không tin payload quá mức

Payload nói `amount: 25.00`. Chữ ký chứng minh **cổng đã gửi** con số đó, không chứng minh nó
**khớp đơn hàng của bạn**:

```python
def _danh_dau_da_tra(db: Session, payload: dict) -> None:
    order = db.get(Order, int(payload["metadata"]["order_id"]))
    if order is None:
        raise NotFoundError(f"Đơn {payload['metadata']['order_id']} không tồn tại")

    tra = Decimal(str(payload["amount"]))
    if tra != order.total:                        # ← kiểm tra bắt buộc
        raise ConflictError(
            f"Số tiền lệch: webhook {tra}, đơn {order.total}", order_id=order.id
        )

    if doi_trang_thai(db, order, "paid"):
        order.paid_at = datetime.now(UTC)
        cap_quyen_tai_file(db, order)             # người mua giờ tải được (phụ lục B)
        gui_email_xac_nhan_task.delay(order.id)
```

Với giao dịch lớn, chặt hơn nữa: **gọi API của cổng** để đọc lại trạng thái thay vì tin payload
(`GET /payments/{id}`). Chữ ký bảo vệ khỏi giả mạo, không bảo vệ khỏi lỗi phía họ hay `metadata`
bị sửa từ phía client lúc tạo phiên thanh toán.

---

## 26.8 Test

Bí quyết: **một hàm phụ tự ký** trong test, dùng đúng secret của test.

```python
# tests/conftest.py
def ky_webhook(body: bytes, secret: str = TEST_SECRET, ts: int | None = None) -> str:
    ts = ts or int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"
```

```python
def test_chu_ky_hop_le_thi_nhan(client, db, order_pending):
    body = json.dumps(payload_succeeded(order_pending)).encode()
    r = client.post("/api/v1/webhooks/payment", content=body,
                    headers={"X-Payment-Signature": ky_webhook(body),
                             "Content-Type": "application/json"})
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"


def test_chu_ky_sai_bi_tu_choi(client, order_pending):
    body = json.dumps(payload_succeeded(order_pending)).encode()
    r = client.post("/api/v1/webhooks/payment", content=body,
                    headers={"X-Payment-Signature": ky_webhook(body, secret="secret-khac"),
                             "Content-Type": "application/json"})
    assert r.status_code == 401


def test_body_bi_sua_sau_khi_ky(client, order_pending):
    body = json.dumps(payload_succeeded(order_pending)).encode()
    sig = ky_webhook(body)
    body_sua = body.replace(b'"amount": "25.00"', b'"amount": "0.01"')

    r = client.post("/api/v1/webhooks/payment", content=body_sua,
                    headers={"X-Payment-Signature": sig, "Content-Type": "application/json"})
    assert r.status_code == 401


def test_phat_lai_cu_bi_tu_choi(client, order_pending):
    body = json.dumps(payload_succeeded(order_pending)).encode()
    cu = int(time.time()) - 600           # 10 phút trước
    r = client.post("/api/v1/webhooks/payment", content=body,
                    headers={"X-Payment-Signature": ky_webhook(body, ts=cu),
                             "Content-Type": "application/json"})
    assert r.status_code == 400


def test_gui_hai_lan_chi_xu_ly_mot_lan(client, db, order_pending, celery_eager):
    body = json.dumps(payload_succeeded(order_pending)).encode()
    headers = {"X-Payment-Signature": ky_webhook(body), "Content-Type": "application/json"}

    r1 = client.post("/api/v1/webhooks/payment", content=body, headers=headers)
    r2 = client.post("/api/v1/webhooks/payment", content=body, headers=headers)

    assert r1.json()["status"] == "accepted"
    assert r2.json()["status"] == "duplicate"
    assert r2.status_code == 200                       # KHÔNG phải 4xx
    assert db.scalars(select(WebhookEvent)).all().__len__() == 1


def test_so_tien_lech_khong_danh_dau_da_tra(db, order_pending):
    payload = payload_succeeded(order_pending) | {"amount": "1.00"}
    with pytest.raises(ConflictError):
        _danh_dau_da_tra(db, payload)

    db.refresh(order_pending)
    assert order_pending.status == "pending"


def test_refunded_den_truoc_paid_khong_lam_hong(db, order_pending):
    assert doi_trang_thai(db, order_pending, "refunded") is False
    assert order_pending.status == "pending"
```

Bảy test này là **đặc tả bảo mật** của endpoint. `test_body_bi_sua_sau_khi_ky` đặc biệt đáng
giá: nó chứng minh chữ ký đang được tính trên byte thô, chứ không trên dữ liệu đã parse.

**Mutation test:** đổi `hmac.compare_digest(mong_doi, ky)` thành `mong_doi == ky` — mọi test
vẫn **xanh**. Đó là bài học: lỗ hổng timing attack **không thể** bắt bằng test hàm. Nó chỉ bắt
được bằng code review, và đó là lý do phải biết nguyên tắc thay vì dò bằng test.

---

## 26.9 Kiểm chứng

```bash
BASE=http://127.0.0.1:8000/api/v1
SECRET="whsec_test"

# 1. Tự ký rồi gửi
python - <<'PY' > /tmp/wh.sh
import hashlib, hmac, json, time
body = json.dumps({"id":"evt_001","type":"payment.succeeded","amount":"25.00",
                   "metadata":{"order_id":"1"}}, separators=(",",":"))
ts = int(time.time())
sig = hmac.new(b"whsec_test", f"{ts}.".encode()+body.encode(), hashlib.sha256).hexdigest()
print(f"""curl -i -X POST {'$BASE'}/webhooks/payment \\
  -H 'Content-Type: application/json' \\
  -H 'X-Payment-Signature: t={ts},v1={sig}' \\
  -d '{body}'""")
PY
bash /tmp/wh.sh

# 2. Gửi lại y hệt → 200 kèm "duplicate", KHÔNG tạo thêm bản ghi
# 3. Đổi một ký tự trong body, giữ nguyên chữ ký → 401
# 4. Không có header chữ ký → 422 (thiếu header bắt buộc)

# 5. Bảng sự kiện
docker compose exec pg_db psql -U voxel -d voxel -c "
select event_id, event_type, received_at, processed_at, error from webhook_events order by id desc limit 5;"

# 6. Đơn đã đổi trạng thái
docker compose exec pg_db psql -U voxel -d voxel -c "
select id, status, total, paid_at from orders order by id desc limit 5;"
```

Bước 2 và 3 là hai bước quan trọng nhất — chúng kiểm chứng hai nguyên tắc khó nhất của chương.

---

## 26.10 Bẫy

### Bẫy 26.1 — Đọc body trong middleware làm endpoint không đọc được nữa

`BaseHTTPMiddleware` dựng lại `Request` từ cùng một kênh nhận. Nếu middleware (ví dụ middleware
log) gọi `await request.body()`, luồng có thể đã bị tiêu thụ khi tới endpoint, và
`await request.body()` ở đó trả về **rỗng** — chữ ký sai với thông báo vô nghĩa.

Nếu buộc phải đọc body trong middleware thì đừng áp nó lên đường dẫn webhook, hoặc dùng
middleware ASGI thuần và phát lại `receive` (mục 3.1, cách 3).

### Bẫy 26.2 — Trả 500 khi payload lạ

```python
raise Exception("loại sự kiện không biết")      # ❌ cổng sẽ thử lại hàng chục lần
```

Sự kiện bạn chưa hỗ trợ **không phải lỗi của cổng**. Ghi log, trả 200. Chỉ để lỗi thoát ra khi
đó thật sự là sự cố phía bạn và bạn *muốn* được gửi lại.

### Bẫy 26.3 — Xử lý đồng bộ quá lâu

Cổng thường chờ 5–10 giây. Gửi email + cấp quyền file + cập nhật thống kê ngay trong request có
thể vượt ngưỡng → cổng coi là thất bại → **gửi lại** → nếu bất biến chưa đúng thì nhân đôi hậu
quả. Đó là lý do bước 4 chỉ `delay()` rồi trả về.

### Bẫy 26.4 — Log nguyên payload

Payload thanh toán chứa email, địa chỉ, bốn số cuối thẻ, đôi khi cả tên chủ thẻ. Log `event.id`
và `event.type`; dữ liệu đầy đủ đã nằm trong `webhook_events` với quyền truy cập DB kiểm soát
được.

### Bẫy 26.5 — Secret webhook dùng chung với `SECRET_KEY`

Hai bí mật khác nhau, khác vòng đời, khác phạm vi rò rỉ. Khai riêng, và không có giá trị mặc
định (mục 9.3):

```python
payment_webhook_secret: SecretStr
```

### Bẫy 26.6 — Chỉ có một secret khi cần luân chuyển

Đổi secret nghĩa là có một khoảng thời gian cổng còn dùng secret cũ. Nhận **danh sách** secret
và chấp nhận nếu khớp bất kỳ cái nào:

```python
payment_webhook_secrets: list[SecretStr]      # [mới, cũ] trong lúc chuyển
```

---

## 26.11 Mô tả webhook mình **gửi đi**

Voxel cũng gửi webhook cho người bán ("model của bạn vừa bán được"). Tài liệu hoá bằng
`app.webhooks`:

```python
class AssetSoldEvent(BaseModel):
    event_id: str
    asset_id: int
    buyer_country: str
    amount: Decimal
    sold_at: datetime


@app.webhooks.post("asset-sold")
def asset_sold(body: AssetSoldEvent):
    """
    Khi một model của bạn được bán, Voxel gửi POST tới URL bạn đã đăng ký
    trong phần Cài đặt → Webhook, kèm header `X-Voxel-Signature`.
    """
```

> **`app.webhooks` KHÔNG tạo route nào.** Nó chỉ đưa mô tả vào OpenAPI và `/docs`. Toàn bộ việc
> lưu URL người bán đăng ký, ký, gửi, và thử lại là code bạn tự viết — nên viết nó thành một
> Celery task với `retry_backoff` (chương 19), và **ký y hệt cách bạn muốn được ký** ở mục 26.3.

---

## 26.12 Tự kiểm

1. Vì sao không được parse body bằng Pydantic trước khi verify chữ ký?
2. Vì sao timestamp phải nằm **trong** phần được ký, không chỉ được kiểm tra riêng?
3. `hmac.compare_digest` khác `==` ở đâu, và vì sao test hàm không bắt được lỗi này?
4. Webhook trùng lặp nên trả mã gì? Hậu quả nếu trả 4xx?
5. `ON CONFLICT DO NOTHING ... RETURNING` hơn gì "SELECT rồi INSERT"?
6. Chữ ký hợp lệ chứng minh điều gì, và **không** chứng minh điều gì?

→ [Phụ lục D: Các tính năng FastAPI còn lại](D-tinh-nang-fastapi-con-lai.md)
