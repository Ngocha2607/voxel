# Chương 7 — Authentication

> **Mục tiêu:** đăng ký, đăng nhập bằng JWT, phân quyền theo role, bật 2FA, và cấp API key —
> tất cả bằng cơ chế `Depends` đã học ở chương 4, không thêm framework nào.

🔒 *Trùng bước 12–13 trong lộ trình. Chương dài nhất của sách.*

FastAPI **không có** `@nestjs/passport`, không có `AuthGuard('jwt')`, không có strategy pattern.
Nó có `Depends` — và hoá ra thế là đủ. Bảng ánh xạ:

| NestJS | FastAPI |
|---|---|
| `PassportStrategy` + `validate()` | một hàm dependency |
| `@UseGuards(JwtAuthGuard)` | `user: CurrentUser` trong tham số |
| `@UseGuards(RolesGuard)` + `@Roles('admin')` | `Depends(RequireRole("admin"))` |
| `JwtModule.register({secret})` | đọc secret từ `Settings` |
| `@nestjs/passport` API key strategy | `APIKeyHeader` của `fastapi.security` |

---

## 7.1 Băm mật khẩu

```bash
uv add "pwdlib[argon2]" pyjwt python-multipart
```

### Vì sao không dùng `passlib`

`passlib` xuất hiện trong **mọi** hướng dẫn FastAPI viết trước 2024, gồm cả tài liệu chính
thức thời đó. Đừng dùng:

- Bản cuối phát hành **tháng 10/2020**, không còn bảo trì.
- Vỡ với `bcrypt >= 4.1`: `AttributeError: module 'bcrypt' has no attribute '__about__'`.
- Tài liệu FastAPI **đã đổi sang `pwdlib`**.

```python
# src/auth/security.py
from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()      # hiện tại: Argon2id


def hash_password(plain: str) -> str:
    return password_hash.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return password_hash.verify(plain, hashed)
```

`PasswordHash.recommended()` chọn thuật toán tốt nhất tại thời điểm phát hành thư viện. Nâng
cấp pwdlib là nâng cấp luôn thuật toán, không phải sửa code.

### Vì sao Argon2 chứ không SHA-256

SHA-256 được thiết kế để **nhanh** — GPU băm hàng tỷ chuỗi mỗi giây, nên dò mật khẩu rất rẻ.
Argon2 được thiết kế để **chậm và tốn RAM** một cách có kiểm soát: mỗi lần băm mất ~50–100ms và
vài chục MB. Người dùng không cảm thấy, kẻ tấn công thì chậm đi hàng triệu lần.

Argon2 tự sinh salt và nhúng luôn vào chuỗi kết quả:

```
$argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$RdescudvJCsgt3ub+b+dWRWJTmaaJObG
 ↑thuật toán ↑tham số                    ↑salt      ↑hash
```

Không cần cột `salt` riêng.

---

## 7.2 Đăng ký

```python
# src/auth/schemas.py
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=2, max_length=80)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    role: str
    is_active: bool
    # KHÔNG có hashed_password — response_model là hàng rào cuối cùng
```

```python
# src/auth/service.py
def register_user(db: Session, payload: UserCreate) -> User:
    exists = db.scalar(select(User.id).where(User.email == payload.email))
    if exists:
        raise EmailAlreadyRegistered(payload.email)

    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        profile=Profile(display_name=payload.display_name),   # cascade tự lưu profile
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:            # chặn race condition giữa SELECT và INSERT
        db.rollback()
        raise EmailAlreadyRegistered(payload.email) from exc
    db.refresh(user)
    return user
```

Kiểm tra hai lần (SELECT rồi bắt `IntegrityError`) không thừa: giữa hai thao tác có thể có
request khác chèn vào. `UNIQUE` ở DB là thứ duy nhất thật sự đảm bảo.

### Bẫy 7.1 — Báo lỗi tiết lộ email nào đã tồn tại

`"Email a@b.com đã được đăng ký"` cho phép kẻ tấn công **liệt kê tài khoản** (user enumeration):
thử 10.000 email, biết được cái nào có thật.

Với sàn thương mại, đây là rủi ro chấp nhận được và đổi lại UX tốt (Voxel chọn thế). Nhưng phải
là **quyết định có ý thức**. Nếu cần kín: trả 202 cho mọi trường hợp và gửi email khác nhau tuỳ
tình huống.

```python
# src/auth/router.py
@router.post("/register", response_model=UserRead, status_code=201)
def register(payload: UserCreate, db: DbSession):
    return service.register_user(db, payload)
```

---

## 7.3 Đăng nhập và JWT

### JWT là gì

Một chuỗi ba phần ngăn bằng dấu chấm:

```
eyJhbGciOiJIUzI1NiJ9 . eyJzdWIiOiI0MiIsImV4cCI6MTc2NX0 . dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1
└── header (base64) ──┘ └────── payload (base64) ──────┘ └────────── chữ ký ──────────────┘
```

> **Hai phần đầu chỉ là base64, KHÔNG mã hoá.** Ai cầm token cũng đọc được payload —
> dán vào jwt.io là thấy. **Không bao giờ để dữ liệu nhạy cảm trong JWT.**

Chữ ký mới là thứ có giá trị: nó chứng minh payload không bị sửa, vì chỉ ai có `SECRET_KEY` mới
tạo được chữ ký khớp.

Đánh đổi cốt lõi: **JWT không thu hồi được**. Server không lưu gì, nên không "xoá" được token
đã phát. Token sống tới lúc hết hạn. Vì vậy access token phải **ngắn hạn** (15–30 phút) và đi
kèm refresh token.

### Sinh và giải mã token

```python
# src/auth/security.py
from datetime import UTC, datetime, timedelta

import jwt
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError


def create_access_token(user_id: int, role: str, expires_minutes: int | None = None) -> str:
    settings = get_settings()
    expire = datetime.now(UTC) + timedelta(
        minutes=expires_minutes or settings.access_token_expire_minutes
    )
    payload = {
        "sub": str(user_id),        # BẮT BUỘC là chuỗi — xem Bẫy 7.2
        "role": role,
        "exp": expire,
        "iat": datetime.now(UTC),
        "type": "access",
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str, expected_type: str = "access") -> dict:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except ExpiredSignatureError as exc:
        raise TokenExpired() from exc
    except InvalidTokenError as exc:
        raise InvalidCredentials("Token không hợp lệ") from exc

    if payload.get("type") != expected_type:
        raise InvalidCredentials(f"Cần token loại {expected_type}")
    return payload
```

### Bẫy 7.2 — `sub` phải là chuỗi

```python
payload = {"sub": user.id}          # ❌ int
payload = {"sub": str(user.id)}     # ✅
```

RFC 7519 quy định `sub` là `StringOrURI`. PyJWT từ 2.10 **thẳng tay từ chối** token có `sub`
kiểu số:

```
InvalidSubjectError: Subject must be a string
```

Lỗi này xuất hiện đúng lúc nâng cấp thư viện, và mọi token cũ đột nhiên hỏng. Nhớ `int()` lại
khi đọc ra.

### Endpoint login

```python
# src/auth/router.py
from fastapi.security import OAuth2PasswordRequestForm


@router.post("/login", response_model=TokenPair)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession):
    user = service.authenticate(db, email=form.username, password=form.password)

    if user.totp_enabled:
        return TokenPair(
            access_token=create_2fa_challenge_token(user.id),
            token_type="bearer",
            requires_2fa=True,
        )

    return TokenPair(
        access_token=create_access_token(user.id, user.role),
        refresh_token=create_refresh_token(user.id),
        token_type="bearer",
    )
```

`OAuth2PasswordRequestForm` đọc **form-data** (không phải JSON) với hai trường `username` và
`password` — chuẩn OAuth2 quy định vậy. Voxel dùng email làm `username`, nên `form.username`
chứa email. Cần `python-multipart` để đọc form; thiếu nó FastAPI báo lỗi ngay lúc khởi động.

Đổi lại sự khó chịu này, nút **Authorize** trong `/docs` hoạt động (mục 10.4).

```python
def authenticate(db: Session, *, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email))

    # So sánh mật khẩu KỂ CẢ khi không tìm thấy user — xem giải thích bên dưới
    if user is None:
        verify_password(password, _DUMMY_HASH)
        raise InvalidCredentials("Email hoặc mật khẩu không đúng")

    if not verify_password(password, user.hashed_password):
        raise InvalidCredentials("Email hoặc mật khẩu không đúng")

    if not user.is_active:
        raise InactiveAccount()

    return user
```

**Vì sao băm cả khi user không tồn tại:** nếu không, request với email không tồn tại trả lời
sau 2ms, còn email có thật mất 80ms (thời gian Argon2 chạy). Chênh lệch đó **đo được từ xa** và
để lộ email nào tồn tại — *timing attack*. Băm một hash giả cào bằng thời gian phản hồi.

```python
_DUMMY_HASH = hash_password("dummy-password-for-timing-attack-mitigation")
```

### Refresh token

```python
def create_refresh_token(user_id: int) -> str:
    settings = get_settings()
    payload = {
        "sub": str(user_id),
        "exp": datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        "type": "refresh",
        "jti": str(uuid.uuid4()),        # id token, để thu hồi được
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


@router.post("/refresh", response_model=TokenPair)
def refresh(payload: RefreshRequest, db: DbSession):
    claims = decode_token(payload.refresh_token, expected_type="refresh")
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise InvalidCredentials("Token không hợp lệ")
    return TokenPair(
        access_token=create_access_token(user.id, user.role),
        refresh_token=create_refresh_token(user.id),
    )
```

`jti` cho phép làm blocklist thật sự: lưu `jti` của token đã thu hồi vào Redis với TTL bằng thời
gian còn lại. Đây là cách duy nhất "đăng xuất" một JWT.

---

## 7.4 `get_current_user`

```python
# src/auth/dependencies.py
from fastapi.security import OAuth2PasswordBearer

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login")


def get_current_user(
    db: DbSession,
    token: Annotated[str, Depends(oauth2_scheme)],
) -> User:
    claims = decode_token(token)
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise InvalidCredentials("Token không hợp lệ")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
```

Dùng:

```python
@router.get("/me", response_model=UserRead)
def me(user: CurrentUser):
    return user
```

Một tham số `user: CurrentUser` làm cả bốn việc: yêu cầu đăng nhập, giải mã token, nạp user, và
thêm ổ khoá 🔒 vào `/docs`. Đây là toàn bộ `AuthGuard` của Nest, gói trong một type alias.

`tokenUrl` **không** khiến FastAPI làm gì cả — nó chỉ nói cho Swagger UI biết gửi form đăng
nhập tới đâu. Ghi sai thì nút Authorize hỏng, còn API vẫn chạy.

---

## 7.5 Phân quyền theo role

```python
# src/auth/dependencies.py
class RequireRole:
    def __init__(self, *roles: str) -> None:
        self.roles = frozenset(roles)

    def __call__(self, user: CurrentUser) -> User:
        if user.role not in self.roles:
            raise PermissionDeniedError(
                f"Cần quyền: {', '.join(sorted(self.roles))}",
                current_role=user.role,
            )
        return user


require_seller = RequireRole("seller", "admin")
require_admin = RequireRole("admin")

SellerUser = Annotated[User, Depends(require_seller)]
```

```python
@router.post("", response_model=AssetRead, status_code=201)
def create_asset(payload: AssetCreate, db: DbSession, user: SellerUser):
    return service.create_asset(db, payload, owner_id=user.id)
```

### Role không đủ: quyền trên từng tài nguyên

Seller được sửa asset — nhưng chỉ **asset của chính mình**. Role không diễn đạt được điều đó:

```python
def get_owned_asset(asset_id: int, db: DbSession, user: CurrentUser) -> Asset:
    asset = asset_service.get_asset(db, asset_id)
    if asset.owner_id != user.id and user.role != "admin":
        raise PermissionDeniedError("Không phải asset của bạn")
    return asset


OwnedAsset = Annotated[Asset, Depends(get_owned_asset)]


@router.patch("/{asset_id}", response_model=AssetRead)
def update_asset(payload: AssetUpdate, asset: OwnedAsset, db: DbSession):
    return service.update_asset(db, asset, payload)
```

Dependency vừa **kiểm tra quyền** vừa **trả về object** — endpoint không phải nạp lại. Nest cần
Guard (kiểm tra) và Interceptor/param decorator (lấy dữ liệu) riêng.

> **Role vẫn chưa đủ cho mọi trường hợp.** Nó không diễn đạt được "key này chỉ
> được đăng model, không được đọc doanh thu". Đó là việc của **OAuth2 scopes** —
> [chương 25](25-oauth2-scopes.md).

### Bẫy 7.3 — 401 và 403 không thay thế nhau

| Mã | Nghĩa | Khi nào |
|---|---|---|
| **401** Unauthorized | *Chưa biết bạn là ai* | Thiếu token, token sai/hết hạn |
| **403** Forbidden | *Biết bạn là ai, nhưng không đủ quyền* | Buyer gọi endpoint của seller |

Trả 403 cho token hết hạn khiến client **không biết là phải refresh** — nó tưởng bị cấm và
không thử lại. 401 phải kèm header `WWW-Authenticate: Bearer`.

---

## 7.6 Xác thực hai lớp (2FA/TOTP)

```bash
uv add pyotp "qrcode[pil]"
```

TOTP (RFC 6238) sinh mã 6 số từ **secret dùng chung** + **thời gian hiện tại** chia theo bước
30 giây. Không cần mạng: điện thoại và server tính ra cùng con số vì cùng biết secret và cùng
xem đồng hồ.

### Bước 1 — Cột mới

```python
class User(Base):
    totp_secret: Mapped[str | None] = mapped_column(String(64), default=None)
    totp_enabled: Mapped[bool] = mapped_column(default=False)
```

Hai cột chứ không một: secret được tạo ở bước "bật", nhưng chỉ có hiệu lực sau khi user **chứng
minh đã quét mã** bằng một OTP đúng. Thiếu bước xác nhận đó, user quét hỏng sẽ tự khoá mình
khỏi tài khoản.

### Bước 2 — Bật 2FA

```python
# src/auth/service.py
import pyotp


def enable_2fa(db: Session, user: User) -> str:
    if user.totp_enabled:
        raise ConflictError("2FA đã bật")

    user.totp_secret = pyotp.random_base32()
    db.commit()

    return pyotp.TOTP(user.totp_secret).provisioning_uri(
        name=user.email,
        issuer_name="Voxel",
    )
    # otpauth://totp/Voxel:ha@example.com?secret=JBSWY3D...&issuer=Voxel
```

```python
@router.post("/2fa/enable")
def enable_2fa(user: CurrentUser, db: DbSession):
    uri = service.enable_2fa(db, user)
    return {"provisioning_uri": uri, "qr_code": _qr_data_url(uri)}


def _qr_data_url(uri: str) -> str:
    import base64, io
    import qrcode

    buf = io.BytesIO()
    qrcode.make(uri).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
```

Trả về data URL để frontend chỉ cần `<img src="...">`, không phải thêm endpoint phục vụ ảnh.

### Bước 3 — Xác nhận

```python
def confirm_2fa(db: Session, user: User, code: str) -> None:
    if user.totp_secret is None:
        raise ConflictError("Chưa khởi tạo 2FA")

    if not pyotp.TOTP(user.totp_secret).verify(code, valid_window=1):
        raise InvalidCredentials("Mã OTP không đúng")

    user.totp_enabled = True
    db.commit()
```

`valid_window=1` chấp nhận thêm một bước 30 giây trước và sau — bù cho lệch đồng hồ điện thoại
và thời gian người dùng gõ. Không có nó, tỉ lệ nhập trượt cao đến khó chịu.

### Bước 4 — Login hai chặng

```python
@router.post("/2fa/verify", response_model=TokenPair)
def verify_2fa(payload: Verify2FARequest, db: DbSession):
    claims = decode_token(payload.challenge_token, expected_type="2fa_challenge")
    user = db.get(User, int(claims["sub"]))

    if user is None or not pyotp.TOTP(user.totp_secret).verify(payload.code, valid_window=1):
        raise InvalidCredentials("Mã OTP không đúng")

    return TokenPair(
        access_token=create_access_token(user.id, user.role),
        refresh_token=create_refresh_token(user.id),
    )
```

Token trung gian (`type="2fa_challenge"`, hạn 5 phút) **không** dùng được cho endpoint thường
nhờ kiểm tra `expected_type` trong `decode_token`. Đây là lý do trường `type` tồn tại trong
payload ngay từ đầu.

### Bẫy 7.4 — Không giới hạn số lần thử OTP

Mã 6 số = 1.000.000 khả năng. Không giới hạn, script thử hết trong vài phút. Bắt buộc có rate
limit trên `/2fa/verify` (`slowapi`, hoặc đếm trong Redis) và khoá tài khoản sau ~5 lần sai.

`totp_secret` là dữ liệu **nhạy cảm ngang mật khẩu** — nên mã hoá trước khi lưu DB. Voxel chưa
làm; ghi vào `LEARNING.md` như một khoản nợ kỹ thuật đã biết.

---

## 7.7 API key

Dùng cho **máy gọi máy**: pipeline CI đẩy model 3D lên, script đồng bộ kho. Không có người ngồi
gõ mật khẩu, nên JWT ngắn hạn không hợp.

### Sinh và lưu

```python
import secrets

class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(12), index=True)   # 8 ký tự đầu, để tra nhanh
    hashed_key: Mapped[str] = mapped_column(String(255))          # BĂM, không lưu thô
    last_used_at: Mapped[datetime | None] = mapped_column(default=None)
    revoked_at: Mapped[datetime | None] = mapped_column(default=None)


def create_api_key(db: Session, user: User, name: str) -> str:
    raw = f"vox_{secrets.token_urlsafe(32)}"
    db.add(ApiKey(
        user_id=user.id,
        name=name,
        prefix=raw[:12],
        hashed_key=hash_password(raw),
    ))
    db.commit()
    return raw          # chuỗi thô CHỈ trả về đúng lần này, không lưu ở đâu
```

**Băm API key giống hệt mật khẩu.** Lưu thô nghĩa là ai đọc được DB (backup, log, dump) sẽ mạo
danh được mọi user. Vì thế mất key thì chỉ có cách cấp lại — đó là hành vi đúng.

`prefix` giải quyết vấn đề tra cứu: không thể `WHERE hashed_key = ?` vì mỗi lần băm ra chuỗi
khác (salt ngẫu nhiên). Lọc theo prefix trước, rồi verify từng ứng viên.

### Dependency

```python
from fastapi.security import APIKeyHeader

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_user_from_api_key(
    db: DbSession,
    raw_key: Annotated[str | None, Depends(api_key_header)],
) -> User:
    if not raw_key:
        raise InvalidCredentials("Thiếu X-API-Key")

    candidates = db.scalars(
        select(ApiKey).where(ApiKey.prefix == raw_key[:12], ApiKey.revoked_at.is_(None))
    ).all()

    for record in candidates:
        if verify_password(raw_key, record.hashed_key):
            record.last_used_at = datetime.now(UTC)
            db.commit()
            return record.user

    raise InvalidCredentials("API key không hợp lệ")
```

### Chấp nhận cả hai cách xác thực

```python
def get_user_any_auth(
    bearer: Annotated[str | None, Depends(OAuth2PasswordBearer(tokenUrl="...", auto_error=False))],
    api_key: Annotated[str | None, Depends(api_key_header)],
    db: DbSession,
) -> User:
    if bearer:
        return _user_from_token(db, bearer)
    if api_key:
        return _user_from_api_key(db, api_key)
    raise InvalidCredentials("Cần Bearer token hoặc X-API-Key")
```

`auto_error=False` là chìa khoá: mặc định các security scheme **tự ném 401** khi thiếu header,
khiến không bao giờ tới được nhánh thứ hai.

---

## 7.8 Kiểm chứng

```bash
BASE=http://127.0.0.1:8000/api/v1

# 1. Đăng ký
curl -X POST $BASE/auth/register -H "Content-Type: application/json" \
  -d '{"email":"ha@example.com","password":"matkhau-rat-dai","display_name":"Hà"}'

# 2. Đăng nhập — CHÚ Ý: form-data, không phải JSON
TOKEN=$(curl -s -X POST $BASE/auth/login \
  -d "username=ha@example.com&password=matkhau-rat-dai" | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 3. Endpoint cần đăng nhập
curl -H "Authorization: Bearer $TOKEN" $BASE/auth/me

# 4. Không token → 401 (KHÔNG phải 403)
curl -i $BASE/auth/me

# 5. Token rác → 401
curl -i -H "Authorization: Bearer rac" $BASE/auth/me

# 6. Buyer gọi endpoint seller → 403
curl -i -X POST $BASE/assets -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"title":"x","slug":"x","price":"1","format":"glb","polygon_count":1}'

# 7. Payload token đọc được — chứng minh JWT KHÔNG mã hoá
python -c "
import base64,json,sys
p='$TOKEN'.split('.')[1]
print(json.dumps(json.loads(base64.urlsafe_b64decode(p+'==')), indent=2))
"
```

Lệnh 7 là bài học quan trọng nhất chương: nó in ra payload **mà không cần secret**.

Test tự động cho các bất biến:

```python
def test_hashed_password_khong_bao_gio_ra_response(client, registered_user):
    body = client.get("/api/v1/auth/me", headers=auth_header(registered_user)).json()
    assert "hashed_password" not in body
    assert "password" not in body


def test_token_het_han_tra_401(client, user):
    expired = create_access_token(user.id, user.role, expires_minutes=-1)
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401


def test_khong_the_sua_asset_cua_nguoi_khac(client, seller_a, seller_b, asset_of_a):
    r = client.patch(f"/api/v1/assets/{asset_of_a.id}",
                     json={"title": "Bị chiếm"}, headers=auth_header(seller_b))
    assert r.status_code == 403
```

**Mutation test:** xoá dòng `if asset.owner_id != user.id` trong `get_owned_asset` rồi chạy
pytest. Test thứ ba **phải đỏ**. Nếu vẫn xanh, test đó vô dụng.

---

## 7.9 Bẫy còn lại

### Bẫy 7.5 — `SECRET_KEY` mặc định trong code

```python
secret_key: str = "supersecret"     # ❌ ai đọc được repo là giả mạo được token
secret_key: str                     # ✅ không có mặc định → app không khởi động nếu thiếu env
```

Bỏ giá trị mặc định khiến `pydantic-settings` ném lỗi ngay lúc khởi động thay vì chạy với secret
ai cũng biết. Sinh khoá: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

### Bẫy 7.6 — Đổi `SECRET_KEY` làm mọi token hết hiệu lực

Chữ ký cũ không verify được nữa → toàn bộ user bị đăng xuất. Đó là *tính năng* khi xử lý sự cố
rò rỉ, và là *sự cố* khi vô tình đổi lúc deploy. Secret phải cố định theo môi trường và nằm
trong secret manager, không trong `.env` commit lên git.

### Bẫy 7.7 — `algorithms=[...]` phải là danh sách cố định

```python
jwt.decode(token, key, algorithms=[payload_header["alg"]])    # ❌ THẢM HOẠ
jwt.decode(token, key, algorithms=["HS256"])                  # ✅
```

Tin vào trường `alg` trong header token cho phép kẻ tấn công đặt `alg: none` hoặc đổi sang thuật
toán yếu. PyJWT hiện đã chặn `none`, nhưng nguyên tắc vẫn đứng: **thuật toán do server quyết,
không do token khai báo**.

### Bẫy 7.8 — Lưu JWT ở `localStorage`

Bất kỳ script XSS nào cũng đọc được. An toàn hơn: cookie `HttpOnly` + `Secure` + `SameSite=Lax`,
kèm chống CSRF. FastAPI đọc cookie qua `Cookie()` hoặc `APIKeyCookie`. Đây là quyết định của
frontend, nhưng backend phải hỗ trợ đúng.

---

## 7.10 Tự kiểm

1. Vì sao phải băm mật khẩu **cả khi** email không tồn tại?
2. `sub` trong JWT phải là kiểu gì? Chuyện gì xảy ra nếu để `int`?
3. 401 và 403 khác nhau ra sao? Trả nhầm gây hậu quả gì cho client?
4. Vì sao `totp_secret` và `totp_enabled` phải là hai cột riêng?
5. Vì sao API key cần cột `prefix` mà mật khẩu thì không?
6. `auto_error=False` giải quyết vấn đề gì khi hỗ trợ hai cách xác thực?

→ [Chương 8: Migrations & Seeding](08-migrations-seeding.md)
