# Chương 15 — GraphQL với Strawberry

> **Mục tiêu:** dựng schema GraphQL cho Voxel bằng type hint Python, gắn vào cùng app FastAPI
> đang chạy REST, và biết khi nào **không nên** dùng GraphQL.

---

## 15.1 GraphQL giải quyết vấn đề gì

REST của Voxel có vấn đề thật: trang chi tiết một model cần **bốn** request.

```
GET /assets/42                  → thông tin model
GET /assets/42/reviews          → đánh giá
GET /users/7/profile            → hồ sơ người bán
GET /assets/42/related          → model liên quan
```

Mobile trên 3G: bốn round-trip nối tiếp nhau. Và mỗi response trả **toàn bộ** trường dù màn hình
chỉ hiển thị ba cái.

GraphQL gộp thành một request, client tự khai cần gì:

```graphql
query {
  asset(id: 42) {
    title
    price
    owner { profile { displayName avatarKey } }
    reviews(limit: 3) { rating comment }
    categories { name }
  }
}
```

### Cái giá phải trả

| Được | Mất |
|---|---|
| Một request thay vì bốn | Cache HTTP gần như vô dụng (mọi thứ là `POST /graphql`) |
| Client lấy đúng trường cần | N+1 thành mặc định, phải dùng DataLoader (chương 17) |
| Schema có kiểu, tự tài liệu hoá | Rate limit theo endpoint không còn ý nghĩa |
| Không cần version API | Truy vấn lồng sâu có thể làm sập server (cần giới hạn độ sâu) |

**Đừng thay REST bằng GraphQL.** Voxel giữ REST cho phần lớn API và thêm `/graphql` cho màn hình
đọc phức tạp. Đó cũng là điều phần lớn dự án thật làm.

---

## 15.2 Vì sao Strawberry

```bash
uv add strawberry-graphql
```

Tài liệu FastAPI khuyến nghị Strawberry vì cùng triết lý: **schema sinh từ type hint**, không
phải từ file `.graphql` riêng hay decorator mô tả kiểu.

So với Nest (dùng `@nestjs/graphql` + `code first` hoặc `schema first` với file `.graphql` và
codegen sinh typings): Strawberry chỉ có "code first", và không cần bước codegen nào.

---

## 15.3 Type

```python
# src/graphql/types.py
from datetime import datetime
from decimal import Decimal

import strawberry


@strawberry.type
class ProfileType:
    display_name: str
    bio: str | None
    avatar_key: str | None


@strawberry.type
class UserType:
    id: strawberry.ID
    email: str
    role: str
    profile: ProfileType | None


@strawberry.type
class CategoryType:
    id: strawberry.ID
    name: str
    slug: str


@strawberry.type
class ReviewType:
    id: strawberry.ID
    rating: int
    comment: str | None
    created_at: datetime
    user: UserType


@strawberry.type
class AssetType:
    id: strawberry.ID
    title: str
    slug: str
    description: str | None
    price: Decimal
    format: str
    polygon_count: int
    created_at: datetime

    @strawberry.field
    async def owner(self, info: strawberry.Info) -> UserType:
        """Trường tính toán — chỉ chạy khi client hỏi tới."""
        return await info.context["loaders"].user.load(self._owner_id)

    @strawberry.field
    async def reviews(self, info: strawberry.Info, limit: int = 10) -> list[ReviewType]:
        return await info.context["loaders"].reviews.load(int(self.id))
```

### Ba điều quan trọng

**`strawberry.ID`** ánh xạ sang kiểu `ID!` của GraphQL — là chuỗi ở tầng giao thức. Đừng dùng
`int` cho khoá chính trong GraphQL; `ID` là quy ước để client biết đây là định danh chứ không
phải số để tính toán.

**Trường tính toán bằng `@strawberry.field`** chỉ chạy khi client hỏi. Client không hỏi `owner`
thì truy vấn user không bao giờ xảy ra. Đây là điểm mạnh cốt lõi của GraphQL — và cũng là nơi
sinh ra N+1 (chương 17).

**`snake_case` tự thành `camelCase`.** `polygon_count` trong Python xuất hiện là `polygonCount`
trong schema. Strawberry chuyển đổi tự động theo quy ước GraphQL. Muốn giữ nguyên:

```python
schema = strawberry.Schema(query=Query, config=StrawberryConfig(auto_camel_case=False))
```

### Chuyển từ model SQLAlchemy sang type

```python
def to_asset_type(asset: Asset) -> AssetType:
    obj = AssetType(
        id=strawberry.ID(str(asset.id)),
        title=asset.title,
        slug=asset.slug,
        description=asset.description,
        price=asset.price,
        format=asset.format,
        polygon_count=asset.polygon_count,
        created_at=asset.created_at,
    )
    obj._owner_id = asset.owner_id      # giữ lại cho resolver, không lộ ra schema
    return obj
```

Viết tay có vẻ nhàm, nhưng nó **tách schema GraphQL khỏi schema DB** — đổi cột trong DB không
làm vỡ hợp đồng với client. Cùng lý do mà `AssetRead` tách khỏi model ở chương 2.

Muốn tự động: `strawberry-sqlalchemy-mapper` làm hộ, đổi lại là schema bị buộc chặt vào bảng.

---

## 15.4 Query

```python
# src/graphql/queries.py
@strawberry.type
class Query:
    @strawberry.field
    async def asset(self, info: strawberry.Info, id: strawberry.ID) -> AssetType | None:
        db = info.context["db"]
        asset = await run_in_threadpool(db.get, Asset, int(id))
        return to_asset_type(asset) if asset else None

    @strawberry.field
    async def assets(
        self,
        info: strawberry.Info,
        search: str | None = None,
        category_slug: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[AssetType]:
        db = info.context["db"]

        def query():
            stmt = select(Asset).where(Asset.is_published.is_(True))
            if search:
                stmt = stmt.where(Asset.title.ilike(f"%{search}%"))
            if category_slug:
                stmt = stmt.join(Asset.categories).where(Category.slug == category_slug)
            return db.scalars(stmt.limit(min(limit, 100)).offset(offset)).all()

        return [to_asset_type(a) for a in await run_in_threadpool(query)]
```

### Bẫy 15.1 — Resolver đồng bộ chặn cả worker

Tài liệu Strawberry nói rõ:

> *FastAPI xử lý endpoint đồng bộ trong threadpool và endpoint async trên event loop. Nhưng
> **Strawberry xử lý cả trường sync và async trên event loop**, nghĩa là dùng `def` sẽ chặn
> toàn bộ worker.*

Khác hẳn REST của FastAPI. Với Voxel (SQLAlchemy đồng bộ), quy tắc là:

> **Mọi resolver khai `async def`, và mọi lời gọi DB bọc trong `run_in_threadpool`.**

Đây là lý do code ở trên trông rườm rà. Nó rườm rà một cách cần thiết.

### Giới hạn `limit`

`min(limit, 100)` không phải chi tiết vụn vặt. Không có nó, `assets(limit: 1000000)` là một
cách làm sập server hoàn toàn hợp lệ về mặt schema. GraphQL không có khái niệm "endpoint quá
tải" — mọi giới hạn phải tự đặt.

---

## 15.5 Mutation

```python
# src/graphql/mutations.py
@strawberry.input
class CreateAssetInput:
    title: str
    slug: str
    price: Decimal
    format: str
    polygon_count: int
    description: str | None = None
    category_ids: list[int] = strawberry.field(default_factory=list)


@strawberry.type
class AssetError:
    message: str
    code: str
    field: str | None = None


# Union: mutation trả về HOẶC kết quả HOẶC lỗi có kiểu
CreateAssetResult = strawberry.union("CreateAssetResult", (AssetType, AssetError))


@strawberry.type
class Mutation:
    @strawberry.mutation(permission_classes=[IsSeller])
    async def create_asset(
        self, info: strawberry.Info, input: CreateAssetInput
    ) -> CreateAssetResult:
        db, user = info.context["db"], info.context["user"]

        payload = AssetCreate(**strawberry.asdict(input))
        try:
            asset = await run_in_threadpool(service.create_asset, db, payload, user.id)
        except DuplicateAssetSlug as exc:
            return AssetError(message=exc.message, code=exc.code, field="slug")
        except VoxelError as exc:
            return AssetError(message=exc.message, code=exc.code)

        return to_asset_type(asset)
```

### Lỗi kiểu union — cách làm đúng của GraphQL

GraphQL **không có mã trạng thái HTTP**. Mọi response đều là `200 OK`, kể cả khi thất bại. Hai
cách xử lý lỗi:

```graphql
# Cách 1: ném exception → mảng "errors" chung, không có kiểu
{"data": {"createAsset": null},
 "errors": [{"message": "Slug đã tồn tại"}]}

# Cách 2: union → lỗi là một phần của schema, client BUỘC phải xử lý
{"data": {"createAsset": {"__typename": "AssetError", "code": "duplicate_asset_slug",
                          "message": "Slug đã tồn tại", "field": "slug"}}}
```

Cách 2 tốt hơn hẳn: client viết `... on AssetError { code message }` và trình biên dịch của họ
báo lỗi nếu quên. Lỗi trở thành **một phần hợp đồng**, không phải chuyện xảy ra bên lề.

Client truy vấn:

```graphql
mutation {
  createAsset(input: {title: "Cây thông", slug: "cay-thong", price: "12.50",
                      format: "glb", polygonCount: 842}) {
    __typename
    ... on AssetType { id title }
    ... on AssetError { code message field }
  }
}
```

---

## 15.6 Gắn vào FastAPI

```python
# src/graphql/router.py
import strawberry
from strawberry.fastapi import GraphQLRouter

from .mutations import Mutation
from .queries import Query

schema = strawberry.Schema(query=Query, mutation=Mutation)


async def get_context(
    db: DbSession,
    token: Annotated[str | None, Depends(optional_oauth2_scheme)] = None,
) -> dict:
    """Dependency của FastAPI dùng được thẳng ở đây."""
    user = _user_from_token(db, token) if token else None
    return {"db": db, "user": user, "loaders": make_loaders(db)}


graphql_router = GraphQLRouter(
    schema,
    context_getter=get_context,
    graphql_ide="graphiql",              # đặt None để tắt trên production
)
```

```python
# src/main.py
app.include_router(graphql_router, prefix="/graphql")
```

Xong. GraphQL và REST chạy chung một app, chung dependency, chung DB session, chung cấu hình.
`context_getter` **là một dependency FastAPI bình thường** — mọi thứ học ở chương 4 dùng lại
được nguyên vẹn.

Mở `http://127.0.0.1:8000/graphql` để có GraphiQL: khám phá schema, tự động gợi ý, xem tài liệu.

### Bẫy 15.2 — Để GraphiQL mở trên production

Nó phơi bày **toàn bộ** schema qua introspection: mọi type, mọi trường, mọi mutation. Đó là bản
đồ hoàn chỉnh cho người muốn dò tìm.

```python
graphql_router = GraphQLRouter(
    schema,
    context_getter=get_context,
    graphql_ide="graphiql" if settings.debug else None,
)
```

Chặt hơn: tắt luôn introspection trên production bằng extension `AddValidationRules` với
`NoSchemaIntrospectionCustomRule`.

---

## 15.7 Xuất file schema

```bash
uv run strawberry export-schema src.graphql.router:schema > schema.graphql
```

```graphql
type AssetType {
  id: ID!
  title: String!
  price: Decimal!
  polygonCount: Int!
  owner: UserType!
  reviews(limit: Int! = 10): [ReviewType!]!
}
```

Commit file này vào repo và kiểm tra trong CI: nếu nó đổi mà không ai chủ ý, đó là **thay đổi
phá vỡ tương thích** với frontend.

```bash
uv run strawberry export-schema src.graphql.router:schema | diff schema.graphql - \
  || { echo "Schema GraphQL đã đổi — commit lại schema.graphql nếu là chủ ý"; exit 1; }
```

Frontend sinh type từ file này bằng `graphql-codegen` — cùng ý tưởng với `openapi-typescript` ở
chương 10.

---

## 15.8 Kiểm chứng

```bash
# 1. Schema hợp lệ và xuất được
uv run strawberry export-schema src.graphql.router:schema | head -30

# 2. Truy vấn qua curl
curl -X POST http://127.0.0.1:8000/graphql \
  -H "Content-Type: application/json" \
  -d '{"query":"{ assets(limit: 3) { id title price } }"}' | python -m json.tool

# 3. Truy vấn lồng nhau — chỗ N+1 sẽ lộ ra
curl -X POST http://127.0.0.1:8000/graphql \
  -H "Content-Type: application/json" \
  -d '{"query":"{ assets(limit: 10) { title owner { email } reviews { rating } } }"}'
#    Bật echo=True và ĐẾM số câu SQL. Chưa có DataLoader → hơn 20 câu.

# 4. GraphiQL mở được ở /graphql (khi DEBUG=true)

# 5. Client không hỏi thì resolver không chạy
#    Thêm print() vào resolver owner, chạy truy vấn KHÔNG có owner → không in gì.
```

Lệnh 5 chứng minh đặc tính then chốt của GraphQL bằng thực nghiệm, không phải bằng lời.

---

## 15.9 Bẫy còn lại

### Bẫy 15.3 — Truy vấn lồng vô hạn

```graphql
{ asset(id: 1) { reviews { user { assets { reviews { user { ... } } } } } } }
```

Schema có chu trình thì client lồng bao sâu tuỳ thích — một truy vấn có thể sinh hàng triệu
dòng. Bắt buộc giới hạn:

```python
from strawberry.extensions import AddValidationRules, QueryDepthLimiter

schema = strawberry.Schema(
    query=Query,
    mutation=Mutation,
    extensions=[QueryDepthLimiter(max_depth=10)],
)
```

Nghiêm túc hơn: tính **query cost** (mỗi trường một điểm, nhân theo `limit`) và từ chối truy vấn
vượt ngưỡng.

### Bẫy 15.4 — `Decimal` và `datetime` trong GraphQL

GraphQL chuẩn chỉ có `Int`, `Float`, `String`, `Boolean`, `ID`. Strawberry tự thêm scalar cho
`Decimal`, `datetime`, `UUID` — nhưng **client phải biết cách đọc**. Chúng đi qua dây dưới dạng
chuỗi (`"12.50"`, `"2026-09-04T10:00:00+00:00"`). Ghi rõ trong tài liệu cho frontend.

### Bẫy 15.5 — Xoá một trường là thay đổi phá vỡ tương thích

GraphQL không có version. Xoá hoặc đổi tên trường sẽ làm hỏng mọi client đang dùng nó. Quy trình
đúng: đánh dấu deprecated, chờ, rồi mới xoá.

```python
@strawberry.field(deprecation_reason="Dùng `owner.profile.displayName` thay thế")
def owner_name(self) -> str: ...
```

---

## 15.10 Tự kiểm

1. Ba cái giá phải trả khi thêm GraphQL?
2. Vì sao mọi resolver trong Voxel phải là `async def` + `run_in_threadpool`?
3. Union type cho lỗi hơn gì so với ném exception?
4. Vì sao phải giới hạn `limit` và độ sâu truy vấn?
5. `context_getter` liên hệ thế nào với `Depends` của FastAPI?

→ [Chương 16: Xác thực GraphQL](16-graphql-authentication.md)
