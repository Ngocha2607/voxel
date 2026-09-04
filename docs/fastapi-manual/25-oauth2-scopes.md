# Chương 25 — OAuth2 scopes

> **Mục tiêu:** cấp quyền **hẹp hơn role**. Key của pipeline CI chỉ được đăng model, không được
> đọc đơn hàng — thứ mà `role` ở chương 7 không diễn đạt nổi.

---

## 25.1 Vì sao role không đủ

Chương 7 phân quyền theo `role`: `buyer` / `seller` / `admin`. Nó trả lời được câu *"bạn là
ai"*, nhưng không trả lời được *"lần này bạn được làm gì"*.

Ba tình huống thật của Voxel mà role bó tay:

| Tình huống | Vấn đề với role |
|---|---|
| Người bán tạo API key cho pipeline CI | Key mang trọn quyền `seller` — lộ key là mất cả tài khoản, gồm cả đọc doanh thu |
| Ứng dụng bên thứ ba xin quyền đọc bộ sưu tập của user | Không có cách nào cấp "chỉ đọc `collections`" |
| Token trên web app so với token trên mobile | Cùng role, nhưng mobile không cần quyền rút tiền |

**Scope** là câu trả lời: một token mang danh sách quyền cụ thể, và **luôn là tập con** của
những gì role cho phép.

| | Role | Scope |
|---|---|---|
| Trả lời câu | Bạn *là* ai | Token *này* được làm gì |
| Số lượng | Ít (3) | Nhiều (10–20) |
| Gán cho | Người dùng | **Token** |
| Đổi khi | Nâng cấp tài khoản | Mỗi lần phát token |

Hai thứ **không thay thế nhau** — Voxel dùng cả hai: role quyết định *scope nào được phép xin*,
scope quyết định *lần này thực sự dùng được gì*.

**So với NestJS:** Nest thường làm bằng `CASL` hoặc guard tuỳ biến. FastAPI có sẵn cơ chế này
trong `fastapi.security` vì nó là một phần của chuẩn OAuth2.

---

## 25.2 Thiết kế bộ scope

Đặt tên theo `tài_nguyên:hành_động` — đọc là hiểu, và grep được:

```python
# src/auth/scopes.py
SCOPES: dict[str, str] = {
    "assets:read":       "Xem model 3D, gồm cả model chưa xuất bản của bạn",
    "assets:write":      "Đăng, sửa, xoá model 3D",
    "assets:download":   "Tải file model đã mua",
    "collections:read":  "Xem bộ sưu tập",
    "collections:write": "Tạo và sửa bộ sưu tập",
    "orders:read":       "Xem đơn hàng và doanh thu",
    "orders:write":      "Tạo đơn, thanh toán",
    "profile:read":      "Xem hồ sơ",
    "profile:write":     "Sửa hồ sơ",
    "admin":             "Toàn quyền quản trị",
}

# Role nào được xin scope nào — hàng rào quan trọng nhất của chương này
SCOPES_THEO_ROLE: dict[str, frozenset[str]] = {
    "buyer": frozenset({
        "assets:read", "assets:download", "collections:read", "collections:write",
        "orders:read", "orders:write", "profile:read", "profile:write",
    }),
    "seller": frozenset({
        "assets:read", "assets:write", "assets:download",
        "collections:read", "collections:write",
        "orders:read", "profile:read", "profile:write",
    }),
    "admin": frozenset(SCOPES),
}
```

Chú ý `seller` **không** có `orders:write`: người bán không tự tạo đơn cho chính mình. Bảng này
là nơi luật nghiệp vụ nằm — đọc nó là hiểu ai làm được gì, không phải đi tìm khắp router.

### Bao nhiêu scope là vừa

Quá thô (`read` / `write`) thì không giải quyết được gì. Quá mịn
(`assets:write:title`, `assets:write:price`) thì không ai quản nổi và giao diện xin quyền dài
tới mức người dùng bấm "đồng ý" mà không đọc.

Ngưỡng thực dụng: **một scope cho mỗi cặp (tài nguyên, mức độ nguy hiểm)**. Hành động chỉ đọc
tách khỏi hành động ghi; hành động liên quan tiền tách riêng.

---

## 25.3 Khai báo scheme và đưa scope vào token

```python
# src/auth/dependencies.py
from fastapi.security import OAuth2PasswordBearer, SecurityScopes

from .scopes import SCOPES

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="api/v1/auth/login",
    scopes=SCOPES,          # ← hiện thành danh sách checkbox trong /docs
)
```

Chỉ thêm tham số `scopes=` là nút **Authorize** trong `/docs` mọc ra ô tích cho từng quyền —
công cụ thử API tốt nhất bạn có được mà không viết dòng giao diện nào.

```python
# src/auth/security.py
def create_access_token(user_id: int, role: str, token_version: int, scopes: list[str]) -> str:
    settings = get_settings()
    payload = {
        "sub": str(user_id),                 # chuỗi, không phải int (Bẫy 7.2)
        "role": role,
        "ver": token_version,                # chương 20
        "scope": " ".join(sorted(scopes)),   # cách nhau bằng KHOẢNG TRẮNG — chuẩn OAuth2
        "exp": datetime.now(UTC) + timedelta(minutes=settings.access_token_expire_minutes),
        "type": "access",
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
```

`scope` là **một chuỗi ngăn bằng khoảng trắng**, không phải mảng JSON — RFC 6749 quy định vậy,
và mọi thư viện OAuth2 khác đều mong đợi đúng dạng đó. Ghi thành list thì token của bạn không
tương thích với client chuẩn.

### Cắt scope theo role — chỗ dễ sai nhất

`form_data.scopes` là **do client tự khai**. Cấp thẳng những gì client xin là tự mở cửa:

```python
# src/auth/router.py
@router.post("/login", response_model=TokenPair)
@limiter.limit("5/minute")
def login(
    request: Request,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DbSession,
):
    user = service.authenticate(db, email=form.username, password=form.password)

    duoc_phep = SCOPES_THEO_ROLE[user.role]
    xin = set(form.scopes) or set(duoc_phep)      # không xin gì → cấp trọn quyền của role
    cap = sorted(xin & duoc_phep)                 # ← GIAO, không phải hợp

    if not cap:
        raise PermissionDeniedError("Không scope nào hợp lệ với quyền của bạn")

    return TokenPair(
        access_token=create_access_token(user.id, user.role, user.token_version, cap),
        refresh_token=create_refresh_token(user.id),
        granted_scopes=cap,          # nói rõ đã cấp gì — client cần biết
    )
```

Phép **giao** là toàn bộ điểm cốt tử. Một `buyer` xin `admin` sẽ nhận token không có `admin`,
im lặng và đúng đắn. Trường `granted_scopes` trong response cho client biết nó **không** được
tất cả những gì đã xin — chuẩn OAuth2 yêu cầu điều này.

Khi refresh token, scope mới cũng phải giao lại với role **hiện tại**: user bị hạ từ `seller`
xuống `buyer` thì token mới không được mang theo `assets:write` cũ.

---

## 25.4 `SecurityScopes` — kiểm tra scope trong dependency

```python
# src/auth/dependencies.py
def get_current_user(
    security_scopes: SecurityScopes,
    db: DbSession,
    token: Annotated[str, Depends(oauth2_scheme)],
) -> User:
    # Header WWW-Authenticate phải nói rõ CẦN scope nào
    if security_scopes.scopes:
        authenticate_value = f'Bearer scope="{security_scopes.scope_str}"'
    else:
        authenticate_value = "Bearer"

    khong_hop_le = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token không hợp lệ",
        headers={"WWW-Authenticate": authenticate_value},
    )

    try:
        claims = decode_token(token)
    except VoxelError as exc:
        raise khong_hop_le from exc

    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise khong_hop_le
    if claims.get("ver") != user.token_version:       # chương 20
        raise khong_hop_le

    co = set(claims.get("scope", "").split())
    thieu = [s for s in security_scopes.scopes if s not in co]
    if thieu:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Token thiếu quyền: {' '.join(thieu)}",
            headers={"WWW-Authenticate": authenticate_value},
        )

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
```

`SecurityScopes` là tham số **đặc biệt**: FastAPI tự điền vào đó danh sách scope mà *endpoint
đang gọi* yêu cầu, gom từ toàn bộ chuỗi dependency. Hai thuộc tính:

| | Giá trị |
|---|---|
| `security_scopes.scopes` | `["assets:write", "assets:read"]` |
| `security_scopes.scope_str` | `"assets:write assets:read"` |

### 401 hay 403 cho thiếu scope

Tài liệu FastAPI dùng **401** cho "Not enough permissions". Đoạn code trên dùng **403**, có lý
do:

- **401** = *chưa biết bạn là ai* → client nên **refresh token hoặc đăng nhập lại**.
- **403** = *biết rồi, nhưng token này không đủ quyền* → đăng nhập lại **không giúp gì**; phải
  xin token với scope khác.

RFC 6750 gọi trường hợp này là `insufficient_scope` và quy định **403**. Trả 401 khiến client
rơi vào vòng refresh vô nghĩa — đúng cái bẫy đã bàn ở mục 7.5. Đây là chỗ mình cố ý lệch khỏi
ví dụ trong tài liệu chính thức.

Cả hai trường hợp đều giữ header `WWW-Authenticate` kèm scope cần thiết, để client biết phải
xin gì.

---

## 25.5 `Security()` thay cho `Depends()`

```python
from fastapi import Security

# src/auth/dependencies.py
def require_scopes(*scopes: str):
    """Tạo alias gọn cho từng bộ scope."""
    return Annotated[User, Security(get_current_user, scopes=list(scopes))]


AssetWriter = require_scopes("assets:write")
OrderReader = require_scopes("orders:read")
AdminUser = require_scopes("admin")
```

```python
# src/assets/router.py
@router.post("", response_model=AssetRead, status_code=201)
def create_asset(payload: AssetCreate, db: DbSession, user: AssetWriter):
    return service.create_asset(db, payload, owner_id=user.id)


@router.get("/{asset_id}/download")
def download(asset_id: int, db: DbSession, storage: Storage,
             user: Annotated[User, Security(get_current_user, scopes=["assets:download"])]):
    ...
```

> **Bẫy 25.1 — `Depends` không truyền scope.** Viết `Depends(get_current_user)` thì
> `security_scopes.scopes` **rỗng** và mọi kiểm tra scope bị bỏ qua **im lặng**. Endpoint trông
> như đã được bảo vệ mà thực ra không. Có scope thì bắt buộc `Security(...)`.
>
> Đây là loại lỗi tệ nhất: nó không báo gì, và test kiểu "gọi được không" vẫn xanh.

Scope cộng dồn qua cả chuỗi dependency — nên một dependency trung gian cũng khai được yêu cầu
riêng của nó:

```python
def get_owned_asset(
    asset_id: int,
    db: DbSession,
    user: Annotated[User, Security(get_current_user, scopes=["assets:write"])],
) -> Asset:
    asset = asset_service.get_asset(db, asset_id)
    if asset.owner_id != user.id and user.role != "admin":
        raise NotFoundError("Không tìm thấy asset")     # không tiết lộ tồn tại (mục 16.4)
    return asset
```

### Scope **không** thay thế kiểm tra chủ sở hữu

`assets:write` nói "token này được sửa model", **không** nói "được sửa model nào". Kiểm tra
`asset.owner_id != user.id` ở chương 7 vẫn phải còn nguyên. Hai tầng khác nhau:

| Tầng | Câu hỏi | Cơ chế |
|---|---|---|
| Scope | Token này được phép làm loại việc này? | `Security(..., scopes=[...])` |
| Chủ sở hữu | Trên đúng bản ghi này? | Truy vấn trong dependency |

Nhầm hai tầng là nguồn của lỗ hổng IDOR — sửa được dữ liệu người khác dù đúng scope.

---

## 25.6 Scope cho API key

Nối vào chương 7: mỗi API key mang bộ scope riêng, hẹp hơn nữa.

```python
# src/auth/models.py
class ApiKey(Base):
    # ... các cột chương 7 ...
    scopes: Mapped[str] = mapped_column(String(400), default="")   # ngăn bằng khoảng trắng
```

```python
@router.post("/api-keys", response_model=ApiKeyCreated, status_code=201)
def create_api_key(payload: ApiKeyCreate, db: DbSession, user: CurrentUser):
    duoc_phep = SCOPES_THEO_ROLE[user.role]
    cap = sorted(set(payload.scopes) & duoc_phep)      # giao, y như lúc login
    if not cap:
        raise ValidationError("Phải chọn ít nhất một scope hợp lệ")

    raw, record = service.create_api_key(db, user, name=payload.name, scopes=cap)
    return ApiKeyCreated(key=raw, prefix=record.prefix, scopes=cap)
```

Giờ key cho pipeline CI chỉ cần `assets:write` — lộ ra thì kẻ lấy được **không đọc được doanh
thu, không tải được file đã mua, không sửa được hồ sơ**. Đó chính là điều role không làm nổi.

Ghép hai đường xác thực (Bearer và API key) vào cùng một chỗ kiểm tra scope:

```python
def get_principal(
    security_scopes: SecurityScopes,
    db: DbSession,
    bearer: Annotated[str | None, Depends(optional_oauth2_scheme)] = None,
    api_key: Annotated[str | None, Depends(api_key_header)] = None,
) -> User:
    if bearer:
        user, co = _tu_token(db, bearer)
    elif api_key:
        user, co = _tu_api_key(db, api_key)
    else:
        raise InvalidCredentials("Cần Bearer token hoặc X-API-Key")

    thieu = [s for s in security_scopes.scopes if s not in co]
    if thieu:
        raise PermissionDeniedError(f"Thiếu quyền: {' '.join(thieu)}")
    return user
```

Hai nguồn danh tính, **một** chỗ kiểm tra scope. Thêm cách xác thực thứ ba sau này cũng không
phải sửa router nào.

---

## 25.7 Test

```python
def test_token_scope_hep_khong_dang_ban_duoc(client, db):
    seller = make_user(db, role="seller")
    token = create_access_token(seller.id, "seller", seller.token_version, ["assets:read"])

    r = client.post("/api/v1/assets", json=VALID_ASSET,
                    headers={"Authorization": f"Bearer {token}"})

    assert r.status_code == 403
    assert "assets:write" in r.headers["WWW-Authenticate"]


def test_buyer_xin_admin_khong_duoc_cap(client, db):
    buyer = make_user(db, role="buyer", password="Matkhau@123")

    r = client.post("/api/v1/auth/login",
                    data={"username": buyer.email, "password": "Matkhau@123",
                          "scope": "admin orders:read"})

    assert r.status_code == 200
    assert r.json()["granted_scopes"] == ["orders:read"]        # admin bị cắt


def test_scope_dung_nhung_khong_phai_chu_so_huu(client, db):
    a, b = make_user(db, role="seller"), make_user(db, role="seller")
    asset = make_asset(db, owner=a)
    token = create_access_token(b.id, "seller", b.token_version, ["assets:write"])

    r = client.patch(f"/api/v1/assets/{asset.id}", json={"title": "Bị chiếm"},
                     headers={"Authorization": f"Bearer {token}"})

    assert r.status_code == 404      # đúng scope, sai chủ → vẫn chặn


def test_api_key_chi_co_scope_da_cap(client, db):
    seller = make_user(db, role="seller")
    raw, _ = create_api_key_service(db, seller, name="ci", scopes=["assets:write"])

    assert client.post("/api/v1/assets", json=VALID_ASSET,
                       headers={"X-API-Key": raw}).status_code == 201
    assert client.get("/api/v1/orders",
                      headers={"X-API-Key": raw}).status_code == 403
```

Test thứ hai và thứ tư là hai test đáng giá nhất chương. **Mutation test:** đổi `xin & duoc_phep`
thành `xin` trong `login` — test thứ hai phải đỏ. Đổi `Security(...)` thành `Depends(...)` ở
`create_asset` — test thứ nhất phải đỏ.

---

## 25.8 Kiểm chứng

```bash
BASE=http://127.0.0.1:8000/api/v1

# 1. Đăng nhập xin scope hẹp — CHÚ Ý: form-data, trường "scope" ngăn bằng khoảng trắng
TOKEN=$(curl -s -X POST $BASE/auth/login \
  -d "username=seller@voxel.dev&password=Voxel@12345&scope=assets:read" \
  | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 2. Xem scope thật trong token (nhắc lại: JWT không mã hoá)
python -c "
import base64, json
p = '$TOKEN'.split('.')[1]
print(json.loads(base64.urlsafe_b64decode(p + '==')))"

# 3. Đọc được
curl -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer $TOKEN" $BASE/assets

# 4. Ghi thì KHÔNG — mong đợi 403, và header nói rõ cần scope nào
curl -i -X POST $BASE/assets -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"title":"x","slug":"x","price":"1","format":"glb","polygon_count":1}' \
  | grep -i "HTTP/\|www-authenticate"

# 5. Buyer xin admin — xem granted_scopes bị cắt
curl -s -X POST $BASE/auth/login \
  -d "username=buyer@voxel.dev&password=Voxel@12345&scope=admin+orders:read" \
  | python -m json.tool

# 6. /docs → Authorize: phải thấy danh sách checkbox scope
```

Bước 6 là kiểm chứng nhanh nhất rằng `scopes=SCOPES` đã vào đúng chỗ.

---

## 25.9 Bẫy còn lại

### Bẫy 25.2 — Scope trong token không thu hồi được

Cấp `assets:write` cho một token 30 phút rồi đổi ý thì **không rút lại được** — vẫn là JWT
không trạng thái (mục 7.3). Cơ chế duy nhất là `token_version` ở chương 20: tăng nó lên là mọi
token của user đó chết, kể cả token có scope hẹp.

Nghĩa là scope hẹp **không** thay thế thời hạn ngắn. Vẫn giữ access token 15–30 phút.

### Bẫy 25.3 — Scope phân cấp ngầm

Trực giác nói `assets:write` nên bao hàm `assets:read`. Nhưng nếu bạn để nó **ngầm định**, thì
đọc code không biết được, và một ngày ai đó cấp `assets:write` cho một tích hợp mà không định
cho nó đọc gì.

Nếu muốn phân cấp thì khai **tường minh**, một chỗ duy nhất:

```python
BAO_HAM = {"assets:write": {"assets:read"}, "collections:write": {"collections:read"}}


def mo_rong(scopes: set[str]) -> set[str]:
    return scopes | {con for s in scopes for con in BAO_HAM.get(s, ())}
```

Voxel chọn **không** phân cấp: client xin cả hai. Dài hơn một chút, đổi lại không có quyền nào
xuất hiện từ hư không.

### Bẫy 25.4 — Đổi tên scope là thay đổi phá vỡ tương thích

Token đã phát mang tên scope cũ; API key trong DB lưu tên scope cũ. Đổi `assets:write` thành
`asset:write` là làm chết mọi tích hợp đang chạy, âm thầm bằng lỗi 403. Coi tên scope như tên
cột trong bảng công khai: thêm mới thì được, đổi tên thì phải qua giai đoạn nhận cả hai.

---

## 25.10 Tự kiểm

1. Role và scope trả lời hai câu hỏi khác nhau — là hai câu nào?
2. Vì sao `set(form.scopes) & duoc_phep` là **giao** chứ không phải **hợp**? Nêu hậu quả nếu làm ngược.
3. `Depends(get_current_user)` thay vì `Security(...)` gây ra chuyện gì, và vì sao test thường không bắt được?
4. Thiếu scope nên trả 401 hay 403? Vì sao lệch với ví dụ trong tài liệu FastAPI?
5. Scope `assets:write` có đủ để cho sửa **mọi** asset không? Cần thêm gì?
6. `scope` trong JWT là chuỗi ngăn khoảng trắng hay mảng JSON? Vì sao chuyện đó quan trọng?

→ [Chương 26: Nhận webhook thanh toán](26-webhook-thanh-toan.md)
