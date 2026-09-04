# Chương 17 — GraphQL nâng cao

> **Mục tiêu:** diệt N+1 bằng DataLoader, cache đúng chỗ, gọi API ngoài từ resolver, và test
> GraphQL nhanh hơn qua HTTP.

---

## 17.1 N+1 trong GraphQL là **cấu trúc**, không phải sơ suất

Ở chương 6, N+1 xảy ra khi bạn quên `selectinload`. Ở GraphQL, nó là **hệ quả tất yếu** của
thiết kế: mỗi trường có resolver riêng, và resolver không biết nó đang được gọi lần thứ mấy.

```graphql
{ assets(limit: 20) { title owner { profile { displayName } } } }
```

```
1  câu: lấy 20 asset
20 câu: lấy owner cho từng asset
20 câu: lấy profile cho từng owner
────────────────────────────────
41 câu SQL cho một truy vấn
```

Bạn **không thể** sửa bằng `selectinload` trong resolver `assets`, vì lúc đó chưa biết client
có hỏi `owner` hay không — mà đó chính là điểm hay của GraphQL.

---

## 17.2 DataLoader

Ý tưởng: thay vì chạy truy vấn ngay, **gom** mọi lời gọi trong cùng một vòng lặp sự kiện lại,
rồi chạy **một** truy vấn `WHERE id IN (...)`.

```python
# src/graphql/loaders.py
from dataclasses import dataclass

from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from strawberry.dataloader import DataLoader


def make_user_loader(db) -> DataLoader:
    async def load_users(keys: list[int]) -> list[User | None]:
        def query():
            rows = db.scalars(select(User).where(User.id.in_(keys))).all()
            by_id = {u.id: u for u in rows}
            return [by_id.get(k) for k in keys]      # ← thứ tự PHẢI khớp keys
        return await run_in_threadpool(query)

    return DataLoader(load_fn=load_users)


def make_reviews_loader(db) -> DataLoader:
    async def load_reviews(asset_ids: list[int]) -> list[list[Review]]:
        def query():
            rows = db.scalars(
                select(Review).where(Review.asset_id.in_(asset_ids))
                .order_by(Review.created_at.desc())
            ).all()
            grouped: dict[int, list[Review]] = {aid: [] for aid in asset_ids}
            for r in rows:
                grouped[r.asset_id].append(r)
            return [grouped[aid] for aid in asset_ids]
        return await run_in_threadpool(query)

    return DataLoader(load_fn=load_reviews)


@dataclass
class Loaders:
    user: DataLoader
    reviews: DataLoader


def make_loaders(db) -> Loaders:
    return Loaders(user=make_user_loader(db), reviews=make_reviews_loader(db))
```

Dùng trong resolver:

```python
@strawberry.field
async def owner(self, info: strawberry.Info) -> UserType:
    user = await info.context["loaders"].user.load(self._owner_id)
    return to_user_type(user)
```

41 câu SQL → **3 câu**.

### Hai quy tắc bất di bất dịch của `load_fn`

**1. Trả về đúng số phần tử, đúng thứ tự với `keys`.**

```python
return db.scalars(select(User).where(User.id.in_(keys))).all()   # ❌ SAI
```

`IN` không đảm bảo thứ tự, và user bị xoá sẽ không có trong kết quả → danh sách ngắn hơn `keys`
→ DataLoader gán **nhầm dữ liệu của người này cho người khác**. Đây là loại lỗi tệ nhất: không
crash, chỉ trả sai dữ liệu người dùng. Luôn dựng dict rồi map lại theo `keys`, điền `None` cho
khoá không tìm thấy.

**2. Loader phải tạo mới cho mỗi request.**

```python
# ❌ Loader toàn cục — cache sống mãi, user thấy dữ liệu cũ của phiên trước
user_loader = DataLoader(load_fn=load_users)

# ✅ Tạo trong context_getter, chết cùng request
async def get_context(db: DbSession) -> dict:
    return {"db": db, "loaders": make_loaders(db)}
```

DataLoader **có cache**. Cache trong phạm vi một request là thứ ta muốn (hỏi user 7 mười lần →
một truy vấn). Cache sống qua nhiều request là bug: dữ liệu cũ, và rò rỉ dữ liệu giữa các user.

### Cơ chế: vì sao gom được

`DataLoader.load(key)` trả về một future và **ghi key vào hàng đợi**, chưa chạy gì. Khi event
loop hết việc đồng bộ trong tick hiện tại, DataLoader lấy toàn bộ hàng đợi gọi `load_fn` **một
lần**.

Nghĩa là nó **chỉ hoạt động với `async`**. Resolver đồng bộ gọi tuần tự thì không có gì để gom
— thêm một lý do nữa cho quy tắc "mọi resolver là `async def`" ở chương 15.

---

## 17.3 Cache

### Cache trong request — miễn phí

Đã có sẵn nhờ DataLoader. Truy vấn hỏi cùng một user ở mười nhánh khác nhau chỉ tốn một lần
tải.

### Cache giữa các request

HTTP cache không dùng được (mọi thứ là `POST /graphql`). Phải tự cache ở tầng dữ liệu:

```python
from functools import lru_cache

import redis.asyncio as redis

_redis = redis.from_url(settings.redis_url, decode_responses=True)


async def get_categories_cached() -> list[dict]:
    """Danh mục hầu như không đổi — cache 1 giờ."""
    cached = await _redis.get("categories:all")
    if cached:
        return json.loads(cached)

    rows = await run_in_threadpool(lambda: db.scalars(select(Category)).all())
    data = [{"id": c.id, "name": c.name, "slug": c.slug} for c in rows]
    await _redis.setex("categories:all", 3600, json.dumps(data))
    return data
```

Cache đúng chỗ: **dữ liệu ít đổi, đọc nhiều** (danh mục, cấu hình, bảng phí). Đừng cache dữ liệu
riêng của user trừ khi khoá cache có id user — nếu không sẽ phục vụ dữ liệu người này cho người
khác.

### Persisted query

Client gửi **mã băm** thay vì cả chuỗi truy vấn:

```
POST /graphql {"extensions": {"persistedQuery": {"sha256Hash": "abc123..."}}}
```

Ba lợi ích: request nhỏ hơn, và **quan trọng nhất** — server chỉ chấp nhận truy vấn nằm trong
danh sách đã đăng ký, nên toàn bộ nhóm tấn công "truy vấn tuỳ ý làm sập server" biến mất. Với
API công khai, đây là biện pháp mạnh hơn mọi giới hạn độ sâu.

---

## 17.4 Gọi API ngoài từ resolver

Tương đương `RESTDataSource` của Apollo (sách Nest có mục này). Voxel cần tỉ giá để hiển thị giá
theo nhiều tiền tệ:

```python
# src/graphql/datasources.py
import httpx


class ExchangeRateSource:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._cache: dict[str, float] = {}       # cache trong phạm vi request

    async def rate(self, base: str, quote: str) -> float:
        key = f"{base}:{quote}"
        if key not in self._cache:
            r = await self._client.get(f"/latest", params={"base": base, "symbols": quote})
            r.raise_for_status()
            self._cache[key] = r.json()["rates"][quote]
        return self._cache[key]
```

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient(
        base_url="https://api.exchangerate.host",
        timeout=httpx.Timeout(5.0, connect=2.0),      # BẮT BUỘC có timeout
        limits=httpx.Limits(max_connections=20),
    )
    yield
    await app.state.http.aclose()
```

```python
@strawberry.field
async def price_in(self, info: strawberry.Info, currency: str) -> Decimal | None:
    try:
        rate = await info.context["rates"].rate("USD", currency)
    except (httpx.HTTPError, KeyError):
        return None            # dịch vụ ngoài chết KHÔNG được làm chết cả truy vấn
    return (self.price * Decimal(str(rate))).quantize(Decimal("0.01"))
```

Ba nguyên tắc khi resolver gọi mạng:

1. **Luôn có timeout.** Không có, một API ngoài treo sẽ giữ worker của bạn vô hạn.
2. **Client dùng lại, tạo trong `lifespan`.** Tạo `AsyncClient` mỗi request là bắt tay TLS mỗi
   lần — chậm và cạn cổng.
3. **Suy giảm êm.** Trả `None` cho trường phụ thay vì làm hỏng cả truy vấn.

---

## 17.5 Test GraphQL

### Cách nhanh: gọi thẳng schema

```python
# tests/test_graphql_assets.py
from src.graphql.router import schema


async def test_query_assets(db, seller):
    make_asset(db, title="Cây thông", owner=seller)

    result = await schema.execute(
        "{ assets(limit: 10) { title price } }",
        context_value={"db": db, "user": None, "loaders": make_loaders(db)},
    )

    assert result.errors is None
    assert result.data["assets"][0]["title"] == "Cây thông"
```

Bỏ qua tầng HTTP → nhanh hơn nhiều, và **báo lỗi rõ hơn**: `result.errors` là danh sách
exception thật, không phải chuỗi JSON.

Đánh đổi: không kiểm tra được `context_getter`, middleware, xác thực qua header. Nên có **cả
hai loại**: nhiều test qua `schema.execute`, vài test qua `client.post("/graphql")` cho luồng
xác thực (như chương 16).

### Test DataLoader thật sự gom truy vấn

Đây là test đáng giá nhất chương:

```python
async def test_dataloader_gom_truy_van(db, seller):
    for i in range(20):
        make_asset(db, owner=seller, slug=f"asset-{i}")

    queries: list[str] = []
    event.listen(db.bind, "before_cursor_execute",
                 lambda conn, cur, stmt, *a: queries.append(stmt))

    result = await schema.execute(
        "{ assets(limit: 20) { title owner { email } } }",
        context_value={"db": db, "user": None, "loaders": make_loaders(db)},
    )

    assert result.errors is None
    assert len(result.data["assets"]) == 20
    assert len(queries) <= 3, f"N+1: {len(queries)} câu SQL"
```

**Mutation test:** thay `info.context["loaders"].user.load(...)` bằng truy vấn trực tiếp
`db.get(User, ...)`. Test này phải đỏ với ~21 câu SQL. Nếu vẫn xanh, listener chưa gắn đúng
engine và test đang không đo gì cả.

### Test schema không bị phá vỡ tương thích

```python
def test_schema_khong_doi_ngoai_y_muon():
    """Schema thật phải khớp file đã commit."""
    current = str(schema).strip()
    committed = Path("schema.graphql").read_text(encoding="utf-8").strip()
    assert current == committed, (
        "Schema GraphQL đã đổi. Nếu là chủ ý, chạy:\n"
        "  uv run strawberry export-schema src.graphql.router:schema > schema.graphql"
    )
```

Test này biến "vô tình xoá một trường" — thứ làm vỡ frontend lúc runtime — thành một test đỏ
trong CI.

---

## 17.6 Giới hạn chi phí truy vấn

Giới hạn độ sâu (chương 15) chưa đủ: truy vấn nông nhưng rộng vẫn giết được server.

```graphql
{ a: assets(limit:100){...} b: assets(limit:100){...} c: assets(limit:100){...} }
```

```python
from strawberry.extensions import MaxAliasesLimiter, MaxTokensLimiter, QueryDepthLimiter

schema = strawberry.Schema(
    query=Query,
    mutation=Mutation,
    subscription=Subscription,
    extensions=[
        QueryDepthLimiter(max_depth=10),
        MaxAliasesLimiter(max_alias_count=15),      # chặn nhân bản bằng alias
        MaxTokensLimiter(max_token_count=1000),     # chặn truy vấn khổng lồ
    ],
)
```

Ba lớp này chặn phần lớn kiểu lạm dụng đơn giản. API công khai thật sự thì cần tính cost theo
trường và dùng persisted query.

---

## 17.7 Quan sát: log truy vấn chậm

```python
import time

from strawberry.extensions import SchemaExtension


class TimingExtension(SchemaExtension):
    async def on_operation(self):
        start = time.perf_counter()
        yield
        elapsed = (time.perf_counter() - start) * 1000
        name = self.execution_context.operation_name or "anonymous"
        if elapsed > 500:
            logger.warning("Truy vấn GraphQL chậm: %s — %.0fms", name, elapsed)
```

Log **tên operation**, đừng log cả chuỗi truy vấn: nó có thể chứa biến với dữ liệu cá nhân. Đây
cũng là lý do nên bắt client đặt tên cho mọi operation.

---

## 17.8 Kiểm chứng

```bash
# 1. Đếm SQL cho truy vấn lồng nhau — trước và sau DataLoader
#    Bật echo=True, chạy:
curl -s -X POST http://127.0.0.1:8000/graphql -H "Content-Type: application/json" \
  -d '{"query":"{ assets(limit:20){ title owner{ email } reviews{ rating } } }"}' > /dev/null
#    Đếm dòng SELECT trong log: mong đợi ~3, không phải ~41

# 2. Giới hạn độ sâu hoạt động
curl -s -X POST http://127.0.0.1:8000/graphql -H "Content-Type: application/json" \
  -d '{"query":"{ asset(id:1){ reviews{ user{ assets{ reviews{ user{ id } } } } } } }"}' \
  | python -m json.tool     # mong đợi lỗi "depth limit"

# 3. Loader không rò rỉ giữa các request
#    Gọi cùng truy vấn hai lần sau khi UPDATE dữ liệu — lần hai phải thấy dữ liệu mới
```

Kiểm chứng 3 quan trọng: nếu lần hai vẫn trả dữ liệu cũ, loader đang là biến toàn cục.

---

## 17.9 Bẫy

### Bẫy 17.1 — DataLoader dùng chung giữa các user

Hệ quả trực tiếp của loader toàn cục: user A hỏi `me`, loader cache lại; user B hỏi `me`, nhận
được **dữ liệu của A**. Đây là lỗ hổng rò rỉ dữ liệu nghiêm trọng, và nó im lặng.

Chốt lại: **loader tạo trong `context_getter`, không bao giờ ở cấp module.**

### Bẫy 17.2 — `load_fn` ném exception làm hỏng cả lô

Một khoá lỗi thì mọi `load()` trong lô đó cùng nhận exception. Muốn lỗi cục bộ, **trả về**
exception thay vì ném:

```python
async def load_users(keys):
    ...
    return [by_id.get(k) or ValueError(f"Không có user {k}") for k in keys]
```

DataLoader hiểu quy ước: phần tử là `Exception` thì chỉ `load()` tương ứng thất bại.

### Bẫy 17.3 — Cache khoá thiếu ngữ cảnh người dùng

```python
await _redis.setex("orders:recent", 60, json.dumps(data))          # ❌ dùng chung mọi user
await _redis.setex(f"orders:recent:{user.id}", 60, json.dumps(data))  # ✅
```

Lỗi này chỉ lộ ra khi có hai user cùng lúc — nghĩa là không bao giờ lộ trên máy dev.

---

## 17.10 Tự kiểm

1. Vì sao N+1 trong GraphQL là vấn đề cấu trúc chứ không phải sơ suất?
2. Hai quy tắc bắt buộc của `load_fn`? Hậu quả nếu vi phạm quy tắc thứ nhất?
3. Vì sao DataLoader chỉ gom được khi resolver là `async`?
4. `schema.execute` hơn và kém gì so với `client.post("/graphql")` khi test?
5. Giới hạn độ sâu không chặn được kiểu lạm dụng nào?

→ [Chương 18: SQLModel](18-sqlmodel.md)
