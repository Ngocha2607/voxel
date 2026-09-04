# Chương 13 — Testing

> **Mục tiêu:** bộ test **thật sự phát hiện được lỗi**. Một test không thể fail thì tệ hơn
> không có test — nó tạo cảm giác an toàn giả và làm chậm mọi refactor sau này.

🔒 *Trùng bước 4 và 15–16 trong lộ trình. Chương quan trọng nhất của sách.*

---

## 13.1 Câu hỏi phải trả lời trước khi viết test

Không phải "test cái gì" mà là: **test này có thể đỏ không?**

```python
def test_health(client):
    assert client.get("/api/v1/health").status_code == 200
```

Test này gần như **không bao giờ đỏ**. Nó chỉ chứng minh app khởi động được. Xoá toàn bộ logic
trong `health_check` và thay bằng `return {}` — nó vẫn xanh.

Cách kiểm chứng duy nhất là **mutation testing**: cố tình làm hỏng code, xem test có bắt được
không. Nếu code hỏng mà test vẫn xanh, test đó không bảo vệ gì cả.

Đây là nguyên tắc xuyên suốt chương này, và là lý do mỗi mục đều có phần "làm hỏng thử".

---

## 13.2 Vì sao `TestClient` đồng bộ

Đã cân nhắc `httpx.AsyncClient` + `ASGITransport` rồi bỏ:

| | `TestClient` | `AsyncClient` + `ASGITransport` |
|---|---|---|
| Cú pháp test | `def test_x()` | `async def test_x()` |
| Cần thêm gói | không | `pytest-asyncio` |
| Hợp với code | **đồng bộ** (SQLAlchemy sync) | bất đồng bộ |
| Kích hoạt `lifespan` | có, khi dùng `with` | cần `asgi-lifespan` hoặc tự gọi |

Toàn bộ Voxel là code đồng bộ (trừ chương 11). Viết `async def test_` không đổi lấy được gì
ngoài việc thêm một lớp phức tạp. `TestClient` bên trong vẫn chạy app ASGI thật — nó chỉ dựng
sẵn event loop hộ bạn.

Cảnh báo `httpx` từ starlette (nếu gặp) là **warning**, không phải lỗi.

---

## 13.3 Nền: `conftest.py`

```python
# tests/conftest.py
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.config import Settings, get_settings
from src.database import Base, get_db
from src.main import app


class TestSettings(Settings):
    environment: str = "test"
    postgres_db: str = "voxel_test"
    secret_key: str = "test-secret-key-khong-dung-ngoai-test"
    access_token_expire_minutes: int = 5


@pytest.fixture(scope="session")
def settings() -> Settings:
    return TestSettings()


@pytest.fixture(scope="session")
def engine(settings):
    """Một engine cho cả phiên test. Tạo schema một lần."""
    eng = create_engine(settings.postgres_url)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture
def db(engine):
    """
    Mỗi test chạy trong một transaction bị rollback ở cuối.
    Không test nào nhìn thấy dữ liệu của test khác.
    """
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")

    yield session

    session.close()
    transaction.rollback()      # xoá sạch mọi thứ test vừa ghi
    connection.close()


@pytest.fixture
def client(db):
    """TestClient dùng chung session với fixture db."""
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = TestSettings

    with TestClient(app) as c:      # 'with' kích hoạt lifespan
        yield c

    app.dependency_overrides.clear()
```

### Cơ chế của fixture `db`

Đây là kỹ thuật quan trọng nhất trong chương.

```
1. Mở connection, bắt đầu transaction ngoài
2. Session gắn vào connection đó, chế độ create_savepoint
3. Test chạy — service gọi db.commit() bình thường
   → commit chỉ nhả một SAVEPOINT, KHÔNG commit transaction ngoài
4. Cuối test: rollback transaction ngoài → mọi thứ biến mất
```

`join_transaction_mode="create_savepoint"` (SQLAlchemy 2.0) là mấu chốt: nó cho phép code
nghiệp vụ gọi `commit()` thật mà không thoát khỏi transaction bao ngoài. Trước 2.0, phải dùng
event listener `restart_savepoint` — nếu thấy đoạn đó trong blog cũ, đây là bản thay thế sạch
hơn.

**Vì sao rollback thay vì `DELETE` hay tạo lại DB:** nhanh hơn hàng chục lần và **không bao giờ
sót**. `TRUNCATE` từng bảng phải nhớ thứ tự khoá ngoại và nhớ thêm bảng mới; rollback thì không
cần nhớ gì.

### Bẫy 13.1 — `TestClient(app)` không có `with`

```python
client = TestClient(app)              # ❌ lifespan KHÔNG chạy
with TestClient(app) as client: ...   # ✅ startup/shutdown chạy đầy đủ
```

Không có `with`, mọi thứ khởi tạo trong `lifespan` (kết nối Mongo, httpx client…) là `None`, và
test đỏ với `AttributeError: 'NoneType' object has no attribute ...` ở chỗ chẳng liên quan gì.

---

## 13.4 Factory fixture

Viết tay dữ liệu mẫu trong từng test khiến test dài và giòn. Dùng factory:

```python
# tests/factories.py
from itertools import count

_email_seq = count(1)


def make_user(db, *, role="buyer", email=None, password="Matkhau@123", **kwargs) -> User:
    user = User(
        email=email or f"user{next(_email_seq)}@test.local",
        hashed_password=hash_password(password),
        role=role,
        profile=Profile(display_name=kwargs.pop("display_name", "Người dùng test")),
        **kwargs,
    )
    db.add(user)
    db.flush()          # flush, KHÔNG commit — để rollback vẫn dọn được
    return user


def make_asset(db, *, owner=None, **kwargs) -> Asset:
    owner = owner or make_user(db, role="seller")
    defaults = dict(
        title="Model test", slug=f"model-{next(_email_seq)}",
        price=Decimal("10.00"), format="glb", polygon_count=1000,
        is_published=True, owner_id=owner.id,
    )
    asset = Asset(**{**defaults, **kwargs})
    db.add(asset)
    db.flush()
    return asset
```

```python
# tests/conftest.py
@pytest.fixture
def seller(db):
    return make_user(db, role="seller")


@pytest.fixture
def auth_headers(client):
    def _make(user, password="Matkhau@123"):
        r = client.post("/api/v1/auth/login",
                        data={"username": user.email, "password": password})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}
    return _make
```

Nguyên tắc: **factory nhận override cho mọi trường**. Test chỉ khai những giá trị *quan trọng
với chính nó*, phần còn lại để mặc định.

```python
def test_khong_mua_duoc_model_chua_xuat_ban(client, db, buyer, auth_headers):
    asset = make_asset(db, is_published=False)      # ← chỉ nói điều đang test
    r = client.post(f"/api/v1/orders", json={"asset_ids": [asset.id]},
                    headers=auth_headers(buyer))
    assert r.status_code == 404
```

---

## 13.5 Ba tầng test

### Tầng 1 — Unit: hàm thuần, không I/O

```python
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Cây Thông Low-Poly", "cay-thong-low-poly"),
        ("  Xe   Hơi  ", "xe-hoi"),
        ("Model #1 (v2)", "model-1-v2"),
        ("Đường", "duong"),
    ],
)
def test_slugify(raw, expected):
    assert slugify(raw) == expected
```

Nhanh, không cần DB. Đây là nơi `parametrize` phát huy: bốn trường hợp, một hàm test.

### Tầng 2 — Service: có DB, không có HTTP

```python
def test_khong_tao_duoc_hai_asset_trung_slug(db, seller):
    payload = AssetCreate(title="A", slug="trung-slug", price=Decimal("1"),
                          format="glb", polygon_count=10)
    service.create_asset(db, payload, owner_id=seller.id)

    with pytest.raises(DuplicateAssetSlug):
        service.create_asset(db, payload, owner_id=seller.id)


def test_update_chi_doi_truong_duoc_gui(db, seller):
    asset = make_asset(db, title="Tên gốc", price=Decimal("50.00"), owner=seller)

    service.update_asset(db, asset.id, AssetUpdate(title="Tên mới"))

    assert asset.title == "Tên mới"
    assert asset.price == Decimal("50.00")     # ← không bị xoá về None
```

Test thứ hai bảo vệ đúng cái bẫy `exclude_unset` ở chương 2. Nó **sẽ đỏ** nếu ai đó đổi
`model_dump(exclude_unset=True)` thành `model_dump()` — chính xác là điều một test tốt phải làm.

### Tầng 3 — API: đi qua toàn bộ ngăn xếp

```python
def test_luong_mua_hoan_chinh(client, db, buyer, auth_headers):
    asset = make_asset(db, price=Decimal("25.00"))
    headers = auth_headers(buyer)

    r = client.post("/api/v1/orders", json={"asset_ids": [asset.id]}, headers=headers)
    assert r.status_code == 201
    order = r.json()
    assert order["total"] == "25.00"
    assert len(order["items"]) == 1

    r = client.get(f"/api/v1/orders/{order['id']}", headers=headers)
    assert r.status_code == 200

    r = client.get(f"/api/v1/assets/{asset.id}/download", headers=headers)
    assert r.status_code == 200
```

Ít test loại này, nhưng mỗi cái bảo vệ một **luồng nghiệp vụ** hoàn chỉnh.

### Tỉ lệ

```
        /\        vài test API (luồng chính)
       /  \
      /────\      nhiều test service (nghiệp vụ + DB)
     /      \
    /────────\    rất nhiều unit test (hàm thuần)
```

Test API chậm nhất và giòn nhất (đổi một tên trường là hỏng); unit test nhanh nhất nhưng không
chứng minh được hệ thống ghép lại chạy đúng. **Test service là điểm ngọt** cho phần lớn logic.

---

## 13.6 Test bảo mật — nhóm dễ bị bỏ quên nhất

```python
class TestPhanQuyen:
    def test_khong_dang_nhap_tra_401(self, client):
        assert client.post("/api/v1/assets", json={}).status_code == 401

    def test_buyer_khong_dang_ban_duoc(self, client, buyer, auth_headers):
        r = client.post("/api/v1/assets", json=VALID_ASSET, headers=auth_headers(buyer))
        assert r.status_code == 403

    def test_seller_khong_sua_duoc_asset_nguoi_khac(self, client, db, auth_headers):
        a, b = make_user(db, role="seller"), make_user(db, role="seller")
        asset = make_asset(db, owner=a)
        r = client.patch(f"/api/v1/assets/{asset.id}",
                         json={"title": "Bị chiếm"}, headers=auth_headers(b))
        assert r.status_code == 403

    def test_response_khong_bao_gio_chua_hashed_password(self, client, buyer, auth_headers):
        body = client.get("/api/v1/auth/me", headers=auth_headers(buyer)).json()
        assert "hashed_password" not in body

    def test_token_het_han_tra_401(self, client, buyer):
        token = create_access_token(buyer.id, buyer.role, expires_minutes=-1)
        r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401

    def test_khong_sap_xep_duoc_bang_sql_tuy_y(self, client):
        r = client.get("/api/v1/assets?sort_by=id;DROP TABLE assets--")
        assert r.status_code == 422        # bị chặn ở tầng validate, không tới DB
```

Sáu test này bảo vệ sáu lỗ hổng thật. Chúng cũng là **tài liệu sống** cho quy tắc phân quyền —
đọc chúng nhanh hơn đọc code.

---

## 13.7 Mutation testing

### Cách làm tay

Chọn một dòng có ý nghĩa, làm hỏng nó, chạy test:

| Làm hỏng | Test phải đỏ |
|---|---|
| Xoá `if asset.owner_id != user.id` trong `get_owned_asset` | `test_seller_khong_sua_duoc_asset_nguoi_khac` |
| Đổi `exclude_unset=True` → `model_dump()` | `test_update_chi_doi_truong_duoc_gui` |
| Đổi `status_code=403` → `200` | `test_buyer_khong_dang_ban_duoc` |
| Xoá `selectinload(...)` | `test_khong_co_n_plus_1` |
| Đổi `ge=0` thành `ge=-1000` ở `price` | test validate giá âm |
| Xoá `verify_password(...)` trong `authenticate` | test đăng nhập sai mật khẩu |

**Bất kỳ dòng nào ở cột trái mà test vẫn xanh → thiếu test.** Ghi ngay vào `LEARNING.md` và viết
bổ sung.

Quy trình gọn:

```bash
git stash                        # cất thay đổi đang làm
# sửa một dòng cho hỏng
uv run pytest -x -q
git checkout -- src/             # hoàn nguyên
git stash pop
```

### Tự động bằng `mutmut`

```bash
uv add --dev mutmut
uv run mutmut run --paths-to-mutate src/assets/
uv run mutmut results
uv run mutmut show <id>          # xem đột biến nào sống sót
```

`mutmut` tự sinh hàng trăm đột biến (`>` → `>=`, `True` → `False`, xoá lời gọi hàm) và báo cái
nào **sống sót** — mỗi cái sống sót là một lỗ hổng trong bộ test.

Chạy chậm (mỗi đột biến là một lần chạy pytest), nên dùng cho **module quan trọng nhất** thôi:
`auth/`, `orders/`. Không chạy toàn repo trong CI mỗi commit.

### Vì sao coverage không thay thế được

```python
def test_vo_dung(client):
    client.get("/api/v1/assets")     # coverage 100% cho endpoint này
                                     # không assert gì cả
```

Coverage đo **dòng nào được chạy**, không đo **hành vi nào được kiểm tra**. 100% coverage với 0
assertion là chuyện hoàn toàn có thể. Dùng coverage để tìm vùng *chưa hề chạm tới*; dùng mutation
testing để biết vùng đã chạm có được bảo vệ không.

```bash
uv add --dev pytest-cov
uv run pytest --cov=src --cov-report=term-missing --cov-fail-under=70
```

Đặt ngưỡng vừa phải (70%). Ngưỡng 100% khuyến khích viết test rác cho `__repr__`.

---

## 13.8 Vài kỹ thuật hay cần

### Test thời gian mà không phải chờ

```bash
uv add --dev time-machine
```

```python
import time_machine


def test_token_het_han_sau_30_phut(client, buyer):
    with time_machine.travel("2026-09-04 10:00:00", tick=False):
        token = create_access_token(buyer.id, buyer.role)

    with time_machine.travel("2026-09-04 10:31:00", tick=False):
        r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401
```

### Mock dịch vụ ngoài

```python
def test_upload_khong_goi_minio_that(client, seller, auth_headers, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.storage.service.upload_file",
        lambda *a, **kw: calls.append((a, kw)) or "assets/fake-key.glb",
    )

    r = client.post("/api/v1/assets/1/file",
                    files={"file": ("m.glb", b"binary", "model/gltf-binary")},
                    headers=auth_headers(seller))

    assert r.status_code == 200
    assert len(calls) == 1        # kiểm tra ĐÃ GỌI, không chỉ kiểm tra không lỗi
```

`monkeypatch` tự hoàn nguyên sau mỗi test — an toàn hơn gán tay.

### Test song song

```bash
uv add --dev pytest-xdist
uv run pytest -n auto
```

Chỉ chạy được nếu test **thật sự độc lập**. Chạy `-n auto` mà đỏ trong khi chạy tuần tự thì
xanh → có test đang phụ thuộc trạng thái chung. Đây cũng là một phép kiểm tra chất lượng bộ test.

---

## 13.9 Kiểm chứng chính bộ test

```bash
# 1. Toàn bộ test xanh
uv run pytest -q

# 2. Thứ tự ngẫu nhiên vẫn xanh (phát hiện test phụ thuộc nhau)
uv add --dev pytest-randomly && uv run pytest -q

# 3. Chạy song song vẫn xanh
uv run pytest -n auto -q

# 4. Không có test nào bị bỏ qua âm thầm
uv run pytest -q -rs           # liệt kê lý do skip

# 5. Vùng chưa được test
uv run pytest --cov=src --cov-report=term-missing

# 6. Mutation cho module quan trọng nhất
uv run mutmut run --paths-to-mutate src/auth/
```

Lệnh 2 và 3 phát hiện nhóm lỗi mà lệnh 1 không bao giờ thấy: **test phụ thuộc thứ tự**. Đó là
loại lỗi biến bộ test thành thứ không ai tin nữa.

---

## 13.10 Bẫy còn lại

### Bẫy 13.2 — Assert vào toàn bộ response

```python
assert r.json() == {"id": 1, "title": "X", "created_at": "2026-09-04T10:00:00Z", ...}  # ❌ giòn
assert r.json()["title"] == "X"                                                          # ✅
```

So sánh nguyên khối khiến mọi thay đổi vô hại (thêm một trường) làm đỏ hàng chục test. Assert
đúng thứ test đó quan tâm.

### Bẫy 13.3 — Test dùng chung `app` toàn cục

`from src.main import app` là **một object duy nhất** cho cả phiên test. Middleware thêm trong
một test còn nguyên ở test sau; `dependency_overrides` không dọn thì rò rỉ. Luôn dọn trong
teardown của fixture.

### Bẫy 13.4 — Test DB thật nhưng dùng chung DB dev

Chạy test một lần là mất sạch dữ liệu dev (`drop_all` ở fixture `engine`). Bắt buộc dùng DB
riêng (`voxel_test`), và tốt hơn nữa là chặn nhầm lẫn:

```python
@pytest.fixture(scope="session", autouse=True)
def _chan_chay_test_tren_db_that(settings):
    assert settings.postgres_db.endswith("_test"), \
        f"Test đang trỏ vào DB {settings.postgres_db!r} — DỪNG LẠI"
```

### Bẫy 13.5 — `assert` bên trong `try`

```python
try:
    service.create_asset(db, payload)
    assert False, "phải ném lỗi"      # ❌ khó đọc, dễ nuốt lỗi
except DuplicateAssetSlug:
    pass

with pytest.raises(DuplicateAssetSlug):   # ✅
    service.create_asset(db, payload)
```

`pytest.raises` còn cho kiểm tra nội dung lỗi: `pytest.raises(X, match="slug")`.

---

## 13.11 Tự kiểm

1. Câu hỏi nào phải trả lời trước khi coi một test là "xong"?
2. `join_transaction_mode="create_savepoint"` giải quyết vấn đề gì?
3. Vì sao factory dùng `db.flush()` chứ không `db.commit()`?
4. Coverage 100% có nghĩa là bộ test tốt không? Vì sao?
5. Test xanh khi chạy tuần tự nhưng đỏ khi chạy `-n auto` — nguyên nhân thuộc loại nào?
6. Nêu ba dòng code trong Voxel mà nếu xoá đi, bộ test hiện tại **vẫn xanh**.

→ [Chương 14: WebSocket](14-websocket.md)
