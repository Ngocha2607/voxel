# Chương 20 — Email & khôi phục tài khoản

> **Mục tiêu:** bịt lỗ hổng thật của chương 7 — Voxel có đăng ký, đăng nhập, 2FA, API key nhưng
> **không có cách nào lấy lại tài khoản khi quên mật khẩu**, và không xác minh email có thật.

---

## 20.1 Token dùng một lần — thiết kế trước, code sau

Xác minh email và đặt lại mật khẩu là **cùng một cỗ máy**, khác mỗi mục đích. Cỗ máy đó là
token dùng một lần. Có ba cách làm, và cách phổ biến nhất là cách sai:

| Cách | Thu hồi được? | Dùng một lần? | Nhận xét |
|---|---|---|---|
| **JWT ký sẵn** (như chương 7) | ❌ | ❌ | Ai chặn được email thì dùng lại **nhiều lần** cho tới khi hết hạn |
| `itsdangerous` chuỗi ký | ❌ | ❌ | Cùng vấn đề |
| **Bản ghi trong DB** | ✅ | ✅ | Voxel chọn cách này |

Vì sao JWT sai ở đây: token đặt lại mật khẩu **phải chết ngay sau lần dùng đầu tiên**. JWT
không có trạng thái nên không chết được — bạn buộc phải lưu danh sách đã-dùng trong DB, tức là
đã quay về cách thứ ba nhưng phức tạp hơn.

```python
# src/auth/models.py
from datetime import UTC, datetime
from enum import StrEnum


class TokenPurpose(StrEnum):
    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"


class OneTimeToken(Base):
    __tablename__ = "one_time_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(30))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # SHA-256 hex
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    user: Mapped["User"] = relationship()

    @property
    def is_usable(self) -> bool:
        return self.used_at is None and self.expires_at > datetime.now(UTC)
```

### Vì sao băm token, và vì sao **không** dùng Argon2 ở đây

Lưu token thô nghĩa là ai đọc được DB sẽ đặt lại mật khẩu của bất kỳ ai. Băm rồi thì bản ghi vô
dụng với kẻ đọc trộm — giống hệt lý lẽ với mật khẩu ở chương 7.

Nhưng ở đây dùng **SHA-256**, không phải Argon2. Khác biệt:

| | Mật khẩu người dùng | Token ngẫu nhiên 32 byte |
|---|---|---|
| Entropy | Thấp (`matkhau123`) | 256 bit, không đoán được |
| Nguy cơ | Dò từ điển | Không có gì để dò |
| Cần băm chậm? | **Có** — làm dò tốn kém | **Không** — dò là bất khả thi sẵn |
| Tra cứu | Theo email rồi verify | Cần `WHERE token_hash = ?` |

Argon2 sinh salt ngẫu nhiên mỗi lần nên **không tra ngược được** — đó chính là lý do API key ở
chương 7 phải thêm cột `prefix`. Token ở đây có entropy cao sẵn, nên SHA-256 (xác định, tra
được bằng index) vừa đúng vừa đơn giản.

```python
# src/auth/tokens.py
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

TTL = {
    TokenPurpose.VERIFY_EMAIL: timedelta(hours=24),
    TokenPurpose.RESET_PASSWORD: timedelta(minutes=30),
}


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_token(db: Session, user: User, purpose: TokenPurpose) -> str:
    # Huỷ mọi token cùng mục đích còn sống — xin cái mới thì cái cũ phải chết
    db.execute(
        update(OneTimeToken)
        .where(
            OneTimeToken.user_id == user.id,
            OneTimeToken.purpose == purpose,
            OneTimeToken.used_at.is_(None),
        )
        .values(used_at=datetime.now(UTC))
    )

    raw = secrets.token_urlsafe(32)
    db.add(OneTimeToken(
        user_id=user.id,
        purpose=purpose,
        token_hash=_hash(raw),
        expires_at=datetime.now(UTC) + TTL[purpose],
    ))
    db.commit()
    return raw          # chuỗi thô CHỈ tồn tại ở đây và trong email


def consume_token(db: Session, raw: str, purpose: TokenPurpose) -> User:
    token = db.scalar(
        select(OneTimeToken).where(
            OneTimeToken.token_hash == _hash(raw),
            OneTimeToken.purpose == purpose,
        )
    )
    if token is None or not token.is_usable:
        raise InvalidToken("Liên kết không hợp lệ hoặc đã hết hạn")

    token.used_at = datetime.now(UTC)       # đánh dấu đã dùng TRONG CÙNG giao dịch
    db.commit()
    return token.user
```

**TTL 30 phút cho đặt lại mật khẩu, 24 giờ cho xác minh email** — không phải con số tuỳ tiện.
Đặt lại mật khẩu là thao tác chiếm quyền, cửa sổ càng hẹp càng tốt. Xác minh email thì người
dùng có thể mở hộp thư vào hôm sau.

---

## 20.2 Gửi email: một giao diện, ba cách hiện thực

Đừng gọi thẳng SMTP trong service. Khai một **giao diện** rồi cắm cái phù hợp theo môi trường —
đây là chỗ `Protocol` của Python đắt giá nhất:

```python
# src/notifications/sender.py
from typing import Protocol


class EmailSender(Protocol):
    def send(self, *, to: str, subject: str, html: str, text: str) -> None: ...


class ConsoleSender:
    """Môi trường dev: in ra terminal. Không cần tài khoản SMTP nào."""

    def send(self, *, to: str, subject: str, html: str, text: str) -> None:
        print(f"\n{'=' * 60}\nTO: {to}\nSUBJECT: {subject}\n{'-' * 60}\n{text}\n{'=' * 60}\n")


class SmtpSender:
    def __init__(self, host: str, port: int, user: str, password: str, sender: str) -> None:
        self._cfg = (host, port, user, password)
        self._sender = sender

    def send(self, *, to: str, subject: str, html: str, text: str) -> None:
        import smtplib
        from email.message import EmailMessage

        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self._sender, to, subject
        msg.set_content(text)
        msg.add_alternative(html, subtype="html")

        host, port, user, password = self._cfg
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            smtp.starttls()
            smtp.login(user, password)
            smtp.send_message(msg)


class ResendSender:
    """Dịch vụ HTTP — dễ theo dõi tỉ lệ vào hộp thư hơn SMTP tự dựng."""

    def __init__(self, api_key: str, sender: str) -> None:
        self._key, self._sender = api_key, sender

    def send(self, *, to: str, subject: str, html: str, text: str) -> None:
        import httpx

        r = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {self._key}"},
            json={"from": self._sender, "to": [to], "subject": subject, "html": html, "text": text},
            timeout=10,
        )
        r.raise_for_status()


@lru_cache
def get_email_sender() -> EmailSender:
    s = get_settings()
    if s.environment == "local":
        return ConsoleSender()
    if s.resend_api_key:
        return ResendSender(s.resend_api_key, s.email_from)
    return SmtpSender(s.smtp_host, s.smtp_port, s.smtp_user, s.smtp_password, s.email_from)
```

`Protocol` là **structural typing**: `ConsoleSender` không kế thừa gì cả, nó chỉ cần *có* method
`send` đúng chữ ký. Type checker (chương 21) vẫn kiểm tra được. Đây là tương đương Python của
interface trong TypeScript — và khác hẳn `abstract class` vốn đòi kế thừa tường minh.

### Luôn gửi qua Celery

```python
# src/notifications/tasks.py
@celery_app.task(
    name="notifications.send_email",
    max_retries=5,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
)
def send_email_task(to: str, subject: str, html: str, text: str) -> None:
    get_email_sender().send(to=to, subject=subject, html=html, text=text)
```

Gọi SMTP thẳng trong request là sai vì hai lý do: nhà cung cấp email chậm 2–5 giây (người dùng
ngồi chờ), và khi họ sập thì **endpoint đăng ký của bạn sập theo**. Qua hàng đợi thì đăng ký
vẫn 201, email tới muộn vài giây, và tự thử lại nếu lỗi.

### Nội dung email bằng Jinja2

```python
# src/notifications/service.py
from jinja2 import Environment, PackageLoader, select_autoescape

_env = Environment(
    loader=PackageLoader("src.notifications", "templates"),
    autoescape=select_autoescape(["html"]),      # BẮT BUỘC — xem Bẫy 20.3
)


def send_reset_password(user: User, raw_token: str) -> None:
    s = get_settings()
    link = f"{s.frontend_url}/dat-lai-mat-khau?token={raw_token}"
    ctx = {"display_name": user.profile.display_name, "link": link, "phut": 30}

    send_email_task.delay(
        to=user.email,
        subject="Đặt lại mật khẩu Voxel",
        html=_env.get_template("reset_password.html").render(**ctx),
        text=_env.get_template("reset_password.txt").render(**ctx),
    )
```

Luôn gửi **cả hai bản** HTML và text: bộ lọc rác chấm điểm thấp email chỉ có HTML, và một số
client hiển thị bản text.

---

## 20.3 Luồng xác minh email

```python
@router.post("/register", response_model=UserRead, status_code=201)
def register(payload: UserCreate, db: DbSession):
    user = service.register_user(db, payload)        # is_email_verified = False
    raw = issue_token(db, user, TokenPurpose.VERIFY_EMAIL)
    send_verify_email(user, raw)
    return user


@router.post("/verify-email", response_model=UserRead)
def verify_email(payload: TokenRequest, db: DbSession):
    user = consume_token(db, payload.token, TokenPurpose.VERIFY_EMAIL)
    user.is_email_verified = True
    db.commit()
    return user
```

**Chưa xác minh thì cấm làm gì?** Quyết định sản phẩm, nhưng phải rõ ràng. Voxel chọn: đăng
nhập và duyệt được, **không đăng bán và không mua được** — hai việc có hệ quả tiền bạc:

```python
def require_verified_email(user: CurrentUser) -> User:
    if not user.is_email_verified:
        raise PermissionDeniedError("Cần xác minh email trước", code="email_not_verified")
    return user


VerifiedUser = Annotated[User, Depends(require_verified_email)]
```

Cấm luôn đăng nhập là lựa chọn tệ: người dùng gõ đúng mật khẩu mà bị chặn, không hiểu vì sao,
và email xác minh thì nằm trong thư mục spam.

---

## 20.4 Luồng quên mật khẩu

```python
@router.post("/forgot-password", status_code=202)
def forgot_password(payload: ForgotPasswordRequest, db: DbSession):
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is not None and user.is_active:
        raw = issue_token(db, user, TokenPurpose.RESET_PASSWORD)
        send_reset_password(user, raw)

    # LUÔN trả về như nhau, dù email có tồn tại hay không
    return {"message": "Nếu email tồn tại, chúng tôi đã gửi hướng dẫn đặt lại mật khẩu."}


@router.post("/reset-password", status_code=204)
def reset_password(payload: ResetPasswordRequest, db: DbSession):
    user = consume_token(db, payload.token, TokenPurpose.RESET_PASSWORD)

    user.hashed_password = hash_password(payload.new_password)
    user.token_version += 1          # ← vô hiệu hoá MỌI phiên đăng nhập cũ
    db.commit()

    send_password_changed_notice(user)
```

### Ba chi tiết quyết định luồng này an toàn hay không

**1. Trả lời giống hệt nhau.** Chương 7 chấp nhận tiết lộ email tồn tại ở endpoint đăng ký (đổi
lấy UX). Ở đây thì **không**: `/forgot-password` là endpoint không cần đăng nhập, gọi bao nhiêu
lần cũng được — nó thành công cụ liệt kê tài khoản hàng loạt. Luôn 202 với cùng một câu.

**2. `token_version` — thứ chương 7 còn thiếu.** Đổi mật khẩu mà không vô hiệu hoá phiên cũ thì
kẻ đã chiếm được tài khoản **vẫn còn access token** và tiếp tục dùng bình thường. Nạn nhân đổi
mật khẩu xong yên tâm, còn kẻ tấn công thì không hề bị đá ra.

```python
# src/auth/models.py
class User(Base):
    token_version: Mapped[int] = mapped_column(default=0)

# src/auth/security.py — thêm vào payload
payload = {"sub": str(user_id), "role": role, "ver": token_version, ...}

# src/auth/dependencies.py — kiểm tra khi giải mã
def get_current_user(db: DbSession, token: Annotated[str, Depends(oauth2_scheme)]) -> User:
    claims = decode_token(token)
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise InvalidCredentials("Token không hợp lệ")
    if claims.get("ver") != user.token_version:
        raise InvalidCredentials("Phiên đã hết hiệu lực, đăng nhập lại")
    return user
```

Đây là cách "đăng xuất mọi thiết bị" mà JWT vốn không làm được — trả giá bằng một truy vấn user
mỗi request, mà chương 7 đã làm sẵn rồi.

**3. Báo cho người dùng biết mật khẩu vừa đổi.** Email "mật khẩu của bạn vừa được đổi lúc
14:32" là tuyến phòng thủ cuối: nếu không phải họ làm, họ biết ngay.

### Rate limit là bắt buộc ở đây

```python
@router.post("/forgot-password", status_code=202)
@limiter.limit("3/hour")
def forgot_password(request: Request, payload: ForgotPasswordRequest, db: DbSession):
    ...
```

Không giới hạn thì hai chuyện xảy ra: kẻ xấu spam hộp thư nạn nhân, và hoá đơn dịch vụ email
của bạn nổ. Xem [mục 3.5](03-middleware-exception-validation.md) cho cấu hình `slowapi`.

---

## 20.5 Test

Điểm mấu chốt: **thay `EmailSender` bằng bản ghi lại**, rồi kiểm tra token trong email đó.

```python
# tests/conftest.py
class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, *, to, subject, html, text) -> None:
        self.sent.append({"to": to, "subject": subject, "html": html, "text": text})


@pytest.fixture
def mailbox():
    box = RecordingSender()
    app.dependency_overrides[get_email_sender] = lambda: box
    yield box
    app.dependency_overrides.clear()
```

```python
def test_token_dat_lai_chi_dung_duoc_MOT_lan(client, db, buyer, mailbox):
    client.post("/api/v1/auth/forgot-password", json={"email": buyer.email})
    token = _lay_token(mailbox.sent[-1]["text"])

    r1 = client.post("/api/v1/auth/reset-password",
                     json={"token": token, "new_password": "MatKhauMoi@123"})
    assert r1.status_code == 204

    r2 = client.post("/api/v1/auth/reset-password",
                     json={"token": token, "new_password": "KeXauDoi@456"})
    assert r2.status_code == 400          # lần hai PHẢI hỏng


def test_doi_mat_khau_da_token_cu_ra_ngoai(client, db, buyer, auth_headers, mailbox):
    headers = auth_headers(buyer)
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    client.post("/api/v1/auth/forgot-password", json={"email": buyer.email})
    token = _lay_token(mailbox.sent[-1]["text"])
    client.post("/api/v1/auth/reset-password",
                json={"token": token, "new_password": "MatKhauMoi@123"})

    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_email_khong_ton_tai_tra_loi_y_het(client, mailbox):
    r1 = client.post("/api/v1/auth/forgot-password", json={"email": "co-that@test.local"})
    r2 = client.post("/api/v1/auth/forgot-password", json={"email": "khong-co@test.local"})

    assert r1.status_code == r2.status_code == 202
    assert r1.json() == r2.json()          # không lộ email nào tồn tại


def test_token_het_han_bi_tu_choi(client, db, buyer, mailbox):
    with time_machine.travel("2026-09-04 10:00:00", tick=False):
        client.post("/api/v1/auth/forgot-password", json={"email": buyer.email})
        token = _lay_token(mailbox.sent[-1]["text"])

    with time_machine.travel("2026-09-04 10:31:00", tick=False):
        r = client.post("/api/v1/auth/reset-password",
                        json={"token": token, "new_password": "X@123456789"})
        assert r.status_code == 400


def test_xin_token_moi_giet_token_cu(client, db, buyer, mailbox):
    client.post("/api/v1/auth/forgot-password", json={"email": buyer.email})
    token_cu = _lay_token(mailbox.sent[-1]["text"])

    client.post("/api/v1/auth/forgot-password", json={"email": buyer.email})

    r = client.post("/api/v1/auth/reset-password",
                    json={"token": token_cu, "new_password": "X@123456789"})
    assert r.status_code == 400
```

Năm test này bảo vệ năm quyết định thiết kế ở mục 20.1 và 20.4. **Mutation test:** xoá dòng
`user.token_version += 1` — test thứ hai phải đỏ.

---

## 20.6 Kiểm chứng

```bash
BASE=http://127.0.0.1:8000/api/v1

# 1. Quên mật khẩu — email in ra terminal (ConsoleSender lúc dev)
curl -X POST $BASE/auth/forgot-password -H "Content-Type: application/json" \
  -d '{"email":"ha@example.com"}'
#    Nhìn terminal chạy uvicorn/worker để lấy link

# 2. Email không tồn tại — phải TRẢ LỜI Y HỆT
curl -X POST $BASE/auth/forgot-password -H "Content-Type: application/json" \
  -d '{"email":"khong-ton-tai@example.com"}'

# 3. Đặt lại mật khẩu
curl -i -X POST $BASE/auth/reset-password -H "Content-Type: application/json" \
  -d '{"token":"<dan-token-vao-day>","new_password":"MatKhauMoi@123"}'

# 4. Dùng lại token đó → 400
# 5. Token cũ trước khi đổi mật khẩu → 401
curl -i -H "Authorization: Bearer $TOKEN_CU" $BASE/auth/me

# 6. Rate limit
for i in $(seq 1 5); do
  curl -s -o /dev/null -w "%{http_code} " -X POST $BASE/auth/forgot-password \
    -H "Content-Type: application/json" -d '{"email":"ha@example.com"}'
done; echo
#    Mong đợi: 202 202 202 429 429

# 7. Bảng token có đúng dữ liệu — và KHÔNG có token thô
docker compose exec pg_db psql -U voxel -d voxel -c \
  "select purpose, left(token_hash,12) as hash, expires_at, used_at from one_time_tokens order by id desc limit 5;"
```

Lệnh 7 xác nhận điều quan trọng nhất: cột `token_hash` chứa băm, không chứa chuỗi gửi trong
email.

---

## 20.7 Bẫy

### Bẫy 20.1 — Link trong email trỏ vào backend

```python
link = f"{settings.api_url}/auth/reset-password?token={raw}"      # ❌
link = f"{settings.frontend_url}/dat-lai-mat-khau?token={raw}"    # ✅
```

Link trong email phải mở **giao diện người dùng**, nơi có ô nhập mật khẩu mới. Trỏ thẳng vào API
thì người dùng bấm vào và thấy JSON. Cần thêm biến `frontend_url` trong `Settings` (chương 9) —
và nó khác nhau giữa local/staging/production.

### Bẫy 20.2 — Token trong URL bị rò

Token nằm trên query string sẽ lọt vào: log của nginx, header `Referer` khi trang gọi tài
nguyên bên thứ ba, và lịch sử trình duyệt. Giảm thiểu: TTL ngắn (30 phút), dùng một lần, và
frontend nên **xoá token khỏi URL** ngay sau khi đọc (`history.replaceState`).

### Bẫy 20.3 — Quên `autoescape` trong Jinja2

`Environment()` mặc định **không** escape. Chèn `display_name` do người dùng tự đặt vào template
HTML là mở cửa cho HTML injection trong email. Luôn khai `autoescape=select_autoescape(["html"])`.

Lưu ý ngược lại: bản `.txt` **không** escape — và không cần, vì không có ngữ cảnh HTML.

### Bẫy 20.4 — Email vào thư mục spam

Code đúng không đảm bảo email tới nơi. Cần cấu hình DNS: **SPF** (máy chủ nào được gửi thay
tên miền), **DKIM** (chữ ký), **DMARC** (chính sách khi hai cái trên hỏng). Gửi từ tên miền của
bạn (`no-reply@voxel.dev`) chứ không phải Gmail. Dịch vụ như Resend/SES hướng dẫn sẵn phần này —
đây là lý do chính nên dùng họ thay vì tự dựng SMTP.

### Bẫy 20.5 — Không dọn token cũ

Bảng `one_time_tokens` chỉ có thêm, không bao giờ bớt. Thêm một task Beat (chương 19):

```python
@celery_app.task(name="auth.cleanup_tokens")
def cleanup_expired_tokens() -> int:
    with SessionLocal() as db:
        result = db.execute(
            delete(OneTimeToken).where(OneTimeToken.expires_at < datetime.now(UTC) - timedelta(days=7))
        )
        db.commit()
        return result.rowcount
```

---

## 20.8 Tự kiểm

1. Vì sao token đặt lại mật khẩu **không** nên là JWT?
2. Vì sao băm token bằng SHA-256 mà mật khẩu thì Argon2?
3. `token_version` giải quyết vấn đề gì? Nêu kịch bản tấn công cụ thể nếu thiếu nó.
4. Vì sao `/forgot-password` phải trả lời giống hệt nhau cho email tồn tại và không tồn tại, trong khi `/register` thì chương 7 chấp nhận tiết lộ?
5. Vì sao gửi email phải qua hàng đợi chứ không gọi thẳng trong request?

→ [Chương 21: Kiểm tra kiểu tĩnh & CI](21-kiem-tra-kieu-va-ci.md)
