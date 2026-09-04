# Chương 16 — Xác thực GraphQL

> **Mục tiêu:** đưa cơ chế xác thực của chương 7 vào GraphQL mà không viết lại gì, và dựng
> subscription để client nhận cập nhật theo thời gian thực.

---

## 16.1 Vì sao xác thực GraphQL khó hơn REST

REST: một endpoint là một đơn vị bảo vệ. `Depends(get_current_user)` trên route đó là xong.

GraphQL: **một endpoint duy nhất** (`POST /graphql`) phục vụ mọi thứ. Một truy vấn có thể chạm
tới cả dữ liệu công khai lẫn dữ liệu riêng tư:

```graphql
query {
  assets { title price }              # công khai
  me { email orders { total } }       # riêng tư
  adminStats { revenue }              # chỉ admin
}
```

Không thể quyết định 401/403 ở tầng HTTP nữa — quyền phải kiểm tra **ở từng trường**.

---

## 16.2 Đưa user vào context

```python
# src/graphql/context.py
from fastapi.security import OAuth2PasswordBearer

optional_oauth2 = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login", auto_error=False)


async def get_context(
    db: DbSession,
    token: Annotated[str | None, Depends(optional_oauth2)] = None,
) -> dict:
    user = None
    if token:
        try:
            claims = decode_token(token)
            user = await run_in_threadpool(db.get, User, int(claims["sub"]))
        except VoxelError:
            user = None          # token hỏng = coi như khách, KHÔNG ném lỗi ở đây
    return {"db": db, "user": user, "loaders": make_loaders(db)}
```

**`auto_error=False`** là bắt buộc: mặc định `OAuth2PasswordBearer` tự ném 401 khi thiếu header,
làm hỏng mọi truy vấn công khai.

**Không ném lỗi khi token hỏng** cũng có chủ ý: `context_getter` chạy **trước** khi biết client
sẽ hỏi trường nào. Ném lỗi ở đây nghĩa là một token hết hạn chặn cả những truy vấn không cần
đăng nhập. Để `user = None`, và để từng trường tự quyết định.

---

## 16.3 Permission class

Tương đương `@UseGuards()` của Nest, và là cơ chế được Strawberry khuyến nghị:

```python
# src/graphql/permissions.py
from typing import Any

import strawberry
from strawberry.permission import BasePermission


class IsAuthenticated(BasePermission):
    message = "Cần đăng nhập"
    error_extensions = {"code": "UNAUTHENTICATED"}

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs) -> bool:
        return info.context.get("user") is not None


class HasRole(BasePermission):
    message = "Không đủ quyền"
    error_extensions = {"code": "FORBIDDEN"}

    def __init__(self, *roles: str) -> None:
        self.roles = frozenset(roles)

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs) -> bool:
        user = info.context.get("user")
        return user is not None and user.role in self.roles


IsSeller = HasRole("seller", "admin")
IsAdmin = HasRole("admin")
```

```python
@strawberry.type
class Query:
    @strawberry.field
    async def assets(self, info) -> list[AssetType]:            # công khai
        ...

    @strawberry.field(permission_classes=[IsAuthenticated])
    async def me(self, info) -> UserType:
        return to_user_type(info.context["user"])

    @strawberry.field(permission_classes=[IsAdmin])
    async def revenue_report(self, info) -> RevenueType:
        ...
```

`error_extensions` đưa mã lỗi vào response để client phân biệt được "cần đăng nhập" với "không
đủ quyền" — GraphQL không có 401/403:

```json
{"data": {"me": null},
 "errors": [{"message": "Cần đăng nhập",
             "path": ["me"],
             "extensions": {"code": "UNAUTHENTICATED"}}]}
```

### Bẫy 16.1 — Trường bị chặn làm `null` cả nhánh cha

```graphql
query { asset(id: 1) { title owner { email } } }
```

Nếu `owner.email` bị chặn và kiểu khai là `String!` (không nullable), GraphQL **không thể** đặt
`null` vào đó → nó lan lỗi lên cha: `owner` thành null; nếu `owner` cũng `!` thì `asset` thành
null. Client mất **toàn bộ** dữ liệu chỉ vì một trường bị chặn.

Trường có thể bị từ chối vì quyền nên khai **nullable**:

```python
@strawberry.field(permission_classes=[IsAuthenticated])
async def email(self) -> str | None:        # String, không phải String!
    ...
```

---

## 16.4 Quyền ở mức bản ghi

Permission class biết "user này là seller", không biết "asset này có phải của họ không". Kiểm
tra đó nằm trong resolver:

```python
@strawberry.mutation(permission_classes=[IsSeller])
async def update_asset(
    self, info: strawberry.Info, id: strawberry.ID, input: UpdateAssetInput
) -> UpdateAssetResult:
    db, user = info.context["db"], info.context["user"]

    asset = await run_in_threadpool(db.get, Asset, int(id))
    if asset is None:
        return AssetError(message="Không tìm thấy asset", code="not_found")

    if asset.owner_id != user.id and user.role != "admin":
        # Trả về "không tìm thấy", KHÔNG phải "không đủ quyền" — xem giải thích
        return AssetError(message="Không tìm thấy asset", code="not_found")

    ...
```

**Vì sao trả "không tìm thấy" thay vì "không đủ quyền":** trả 403 xác nhận rằng asset id đó
**tồn tại**. Kẻ dò có thể quét id để lập bản đồ dữ liệu của người khác. Với tài nguyên riêng
tư, "không tìm thấy" là câu trả lời an toàn hơn.

Đánh đổi: khó debug hơn cho người dùng thật. Với dữ liệu công khai như `Asset` của Voxel, 403
rõ ràng cũng chấp nhận được — miễn là **quyết định có ý thức**.

---

## 16.5 Subscription

Subscription là GraphQL chạy trên WebSocket. Voxel dùng để đẩy tiến trình xử lý model (đúng bài
toán ở chương 14, nhưng qua GraphQL):

```python
# src/graphql/subscriptions.py
import asyncio
from collections.abc import AsyncGenerator

import strawberry


@strawberry.type
class TaskProgress:
    task_id: str
    step: str
    pct: int
    asset_id: strawberry.ID | None = None


@strawberry.type
class Subscription:
    @strawberry.subscription(permission_classes=[IsAuthenticated])
    async def task_progress(
        self, info: strawberry.Info, task_id: str
    ) -> AsyncGenerator[TaskProgress, None]:
        queue = task_bus.subscribe(task_id)         # asyncio.Queue
        try:
            while True:
                event = await queue.get()
                yield TaskProgress(**event)
                if event["step"] == "done":
                    return
        finally:
            task_bus.unsubscribe(task_id, queue)    # dọn dẹp — bắt buộc
```

```python
schema = strawberry.Schema(query=Query, mutation=Mutation, subscription=Subscription)
```

Client:

```graphql
subscription {
  taskProgress(taskId: "abc") { step pct assetId }
}
```

`GraphQLRouter` hỗ trợ sẵn cả hai giao thức WebSocket (`graphql-transport-ws` mới và
`graphql-ws` cũ), không cần cấu hình thêm.

### Xác thực subscription

Vẫn là vấn đề của chương 14: trình duyệt không gửi được header qua WebSocket. Giao thức
`graphql-transport-ws` giải quyết bằng `connection_init` payload:

```javascript
// client
createClient({
  url: 'ws://localhost:8000/graphql',
  connectionParams: { token: accessToken },
})
```

```python
async def get_context(request: Request = None, websocket: WebSocket = None, ...) -> dict:
    token = None
    if websocket is not None:
        params = websocket.scope.get("connection_params") or {}
        token = params.get("token")
    elif request is not None:
        token = _bearer_from_header(request)
    ...
```

`context_getter` nhận `request` **hoặc** `websocket` tuỳ theo truy vấn đến bằng HTTP hay
WebSocket — phải xử lý cả hai.

### Bẫy 16.2 — Subscription cũng vỡ khi nhiều worker

`task_bus` là `asyncio.Queue` trong RAM một tiến trình. Y hệt Bẫy 14.5: cần Redis pub/sub để
sự kiện phát từ worker này tới được client đang nối vào worker khác. Subscription **không**
miễn nhiễm chỉ vì nó là GraphQL.

---

## 16.6 Test

```python
# tests/test_graphql_auth.py
QUERY_ME = "{ me { id email role } }"


def test_khach_khong_goi_duoc_me(client):
    r = client.post("/graphql", json={"query": QUERY_ME})

    assert r.status_code == 200                        # GraphQL luôn 200
    body = r.json()
    assert body["data"]["me"] is None
    assert body["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"


def test_dang_nhap_thi_goi_duoc(client, buyer, auth_headers):
    r = client.post("/graphql", json={"query": QUERY_ME}, headers=auth_headers(buyer))

    body = r.json()
    assert "errors" not in body
    assert body["data"]["me"]["email"] == buyer.email


def test_buyer_khong_goi_duoc_bao_cao_admin(client, buyer, auth_headers):
    r = client.post("/graphql", json={"query": "{ revenueReport { total } }"},
                    headers=auth_headers(buyer))

    assert r.json()["errors"][0]["extensions"]["code"] == "FORBIDDEN"


def test_token_hong_van_goi_duoc_truy_van_cong_khai(client):
    r = client.post("/graphql", json={"query": "{ assets(limit: 1) { id } }"},
                    headers={"Authorization": "Bearer rac"})

    assert "errors" not in r.json()          # token hỏng KHÔNG chặn dữ liệu công khai
```

Test cuối bảo vệ quyết định thiết kế ở mục 16.2. Nó **sẽ đỏ** nếu ai đó "sửa cho chặt hơn" bằng
cách ném lỗi trong `context_getter`.

**Bẫy khi test:** `assert r.status_code == 200` gần như vô nghĩa với GraphQL — mọi thứ đều 200.
Phải assert vào `body["errors"]` và `body["data"]`. Đây là lỗi phổ biến nhất khi chuyển từ test
REST sang test GraphQL: bộ test trông đầy đủ mà thực ra không kiểm tra gì.

---

## 16.7 Kiểm chứng

```bash
# 1. Truy vấn công khai không cần token
curl -s -X POST http://127.0.0.1:8000/graphql -H "Content-Type: application/json" \
  -d '{"query":"{ assets(limit:1){ id title } }"}' | python -m json.tool

# 2. Truy vấn riêng tư không token → có errors, data.me = null, HTTP vẫn 200
curl -s -o /tmp/r.json -w "HTTP %{http_code}\n" -X POST http://127.0.0.1:8000/graphql \
  -H "Content-Type: application/json" -d '{"query":"{ me { email } }"}'
python -m json.tool /tmp/r.json

# 3. Có token → chạy
curl -s -X POST http://127.0.0.1:8000/graphql \
  -H "Content-Type: application/json" -H "Authorization: Bearer $TOKEN" \
  -d '{"query":"{ me { email role } }"}' | python -m json.tool

# 4. Introspection bị chặn khi DEBUG=false
curl -s -X POST http://127.0.0.1:8000/graphql -H "Content-Type: application/json" \
  -d '{"query":"{ __schema { types { name } } }"}' | head -5
```

---

## 16.8 Tự kiểm

1. Vì sao không thể quyết định 401/403 ở tầng HTTP với GraphQL?
2. `auto_error=False` trong `context_getter` giải quyết vấn đề gì?
3. Trường non-nullable bị permission chặn gây hậu quả gì cho response?
4. Vì sao trả "không tìm thấy" thay vì "không đủ quyền" với tài nguyên riêng tư?
5. Test GraphQL phải assert vào đâu, và vì sao `status_code == 200` là vô nghĩa?

→ [Chương 17: GraphQL nâng cao](17-graphql-nang-cao.md)
