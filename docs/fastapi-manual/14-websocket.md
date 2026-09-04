# Chương 14 — WebSocket

> **Mục tiêu:** đẩy tiến trình xử lý model 3D về client theo thời gian thực, và hiểu vì sao
> WebSocket vỡ ngay khi bạn scale lên 2 worker.

---

## 14.1 Voxel cần WebSocket ở đâu

Upload một file `.blend` 200MB xong, server còn phải: kiểm tra định dạng, đếm polygon, dựng ảnh
thumbnail, convert sang `.glb`. Mất 30–90 giây. Người dùng cần thấy tiến trình, không phải một
spinner đứng im.

```
Client                          Server
  │ ── upload file ────────────→ │
  │ ←─── {"task_id": "abc"} ──── │
  │                              │
  │ ══ ws://.../tasks/abc ═════→ │  mở WebSocket
  │ ←── {"step":"validate","pct":10}
  │ ←── {"step":"thumbnail","pct":45}
  │ ←── {"step":"convert","pct":80}
  │ ←── {"step":"done","asset_id":42}
  │ ══ đóng ══════════════════→ │
```

### Có cần WebSocket không?

| Nhu cầu | Công cụ đúng |
|---|---|
| Server đẩy dữ liệu, client chỉ nghe | **SSE** (`StreamingResponse`) — đơn giản hơn nhiều |
| Hai chiều, độ trễ thấp (chat, game, con trỏ chung) | **WebSocket** |
| Cập nhật mỗi 30 giây trở lên | **Polling** — đừng phức tạp hoá |

Với riêng thanh tiến trình, SSE là đủ và rẻ hơn. Voxel chọn WebSocket vì còn dùng cho thông báo
hai chiều (người bán nhận đơn hàng mới, hủy tác vụ đang chạy). **Hãy chắc là bạn cần hai
chiều** trước khi chọn.

**So với NestJS:** Nest dùng `@WebSocketGateway()` với Socket.IO — có sẵn phòng (rooms), tự động
kết nối lại, tự fallback sang long-polling. FastAPI dùng WebSocket **thuần**: nhẹ hơn, nhanh
hơn, và **bạn phải tự viết** những tiện ích đó.

---

## 14.2 Endpoint đầu tiên

```python
# src/realtime/router.py
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter(tags=["realtime"])


@router.websocket("/ws/echo")
async def echo(websocket: WebSocket):
    await websocket.accept()                 # BẮT BUỘC, nếu không kết nối bị từ chối
    try:
        while True:
            message = await websocket.receive_text()
            await websocket.send_text(f"echo: {message}")
    except WebSocketDisconnect:
        pass                                 # client đóng — chuyện bình thường, không phải lỗi
```

Ba điều khác hẳn HTTP endpoint:

1. **`async def` bắt buộc.** WebSocket không có phiên bản đồng bộ.
2. **`await websocket.accept()`** phải gọi trước mọi thứ — đây là lúc hoàn tất bắt tay nâng cấp
   giao thức.
3. **Vòng lặp vô hạn.** Hàm sống suốt thời gian kết nối mở, không phải trả về rồi kết thúc.

`WebSocketDisconnect` **không phải lỗi**. Người dùng đóng tab, mất mạng, chuyển trang — tất cả
đều ném exception này. Không bắt nó thì log đầy traceback vô nghĩa.

---

## 14.3 Xác thực

Vấn đề: **API WebSocket của trình duyệt không cho đặt header tuỳ ý.**

```javascript
new WebSocket(url, { headers: {...} })    // ❌ không tồn tại trong trình duyệt
```

Nên `Authorization: Bearer ...` không dùng được. Ba lựa chọn:

| Cách | Đánh giá |
|---|---|
| Token trong **query string** | Đơn giản nhất, nhưng token **lọt vào log** của proxy/nginx |
| Token trong **cookie** | Trình duyệt tự gửi; cần chống CSRF |
| **Tin nhắn đầu tiên** sau khi accept | An toàn nhất, phức tạp hơn một chút |

Voxel dùng cách 3, kèm token dùng-một-lần lấy từ endpoint HTTP đã xác thực:

```python
@router.websocket("/ws/tasks/{task_id}")
async def task_progress(websocket: WebSocket, task_id: str):
    await websocket.accept()

    # Chờ tin nhắn xác thực, tối đa 5 giây
    try:
        auth = await asyncio.wait_for(websocket.receive_json(), timeout=5.0)
    except (TimeoutError, WebSocessionDisconnect):
        await websocket.close(code=1008, reason="Không gửi thông tin xác thực")
        return

    try:
        claims = decode_token(auth.get("token", ""), expected_type="ws")
    except VoxelError:
        await websocket.close(code=1008, reason="Token không hợp lệ")
        return

    user_id = int(claims["sub"])
    await manager.connect(websocket, task_id=task_id, user_id=user_id)
    ...
```

Mã đóng theo chuẩn WebSocket: **1008** = vi phạm chính sách (dùng cho lỗi xác thực),
**1000** = đóng bình thường, **1011** = lỗi server.

### Dependency vẫn dùng được

```python
@router.websocket("/ws/notifications")
async def notifications(
    websocket: WebSocket,
    token: Annotated[str, Query()],
    db: DbSession,                # ← Depends hoạt động bình thường với WebSocket
):
    ...
```

Nhưng nhớ: `db` là session **đồng bộ**, còn handler là `async` — chạm vào nó là chặn event
loop (Bẫy 11.1). Trong WebSocket handler, đẩy truy vấn qua `run_in_threadpool`.

---

## 14.4 Connection manager

Việc mà Socket.IO làm hộ Nest, ở đây phải tự viết:

```python
# src/realtime/manager.py
import asyncio
from collections import defaultdict

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self._rooms: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, room: str) -> None:
        async with self._lock:
            self._rooms[room].add(ws)

    async def disconnect(self, ws: WebSocket, room: str) -> None:
        async with self._lock:
            self._rooms[room].discard(ws)
            if not self._rooms[room]:
                del self._rooms[room]           # dọn phòng rỗng, tránh rò rỉ bộ nhớ

    async def broadcast(self, room: str, message: dict) -> None:
        async with self._lock:
            targets = list(self._rooms.get(room, ()))

        chet = []
        for ws in targets:
            try:
                await ws.send_json(message)
            except (WebSocketDisconnect, RuntimeError):
                chet.append(ws)

        for ws in chet:                          # dọn kết nối đã chết
            await self.disconnect(ws, room)


manager = ConnectionManager()
```

Ba chi tiết dễ bỏ sót:

**`asyncio.Lock`** — nhiều coroutine sửa cùng một `set` sẽ gây `RuntimeError: Set changed size
during iteration`. Khoá lại, và **copy ra list trước khi gửi** để không giữ khoá suốt quá trình
gửi (gửi có thể chậm).

**Dọn kết nối chết** — client tắt máy đột ngột không gửi frame đóng. Server chỉ biết khi thử
gửi và thất bại. Không dọn thì `_rooms` phình mãi.

**Xoá phòng rỗng** — `defaultdict` tạo entry mới mỗi lần truy cập. Không xoá thì rò rỉ bộ nhớ
theo số phòng đã từng tồn tại.

### Endpoint hoàn chỉnh

```python
@router.websocket("/ws/tasks/{task_id}")
async def task_progress(websocket: WebSocket, task_id: str):
    await websocket.accept()
    # ... xác thực như mục 14.3 ...
    await manager.connect(websocket, room=f"task:{task_id}")

    try:
        while True:
            msg = await websocket.receive_json()
            if msg.get("action") == "cancel":
                await tasks.cancel(task_id)
            elif msg.get("action") == "ping":
                await websocket.send_json({"action": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(websocket, room=f"task:{task_id}")
```

Khối `finally` là bắt buộc: mọi đường thoát khỏi hàm đều phải gỡ kết nối khỏi manager.

Bên xử lý tác vụ đẩy tiến trình vào:

```python
async def process_upload(task_id: str, asset_id: int) -> None:
    room = f"task:{task_id}"
    for step, pct in [("validate", 10), ("thumbnail", 45), ("convert", 80)]:
        await do_step(step, asset_id)
        await manager.broadcast(room, {"step": step, "pct": pct})
    await manager.broadcast(room, {"step": "done", "asset_id": asset_id, "pct": 100})
```

---

## 14.5 Bẫy lớn nhất: nhiều worker

```
                 ┌── worker 1  (client A đang kết nối ở đây)
nginx ── LB ─────┤
                 └── worker 2  (tác vụ chạy ở đây, broadcast vào RAM của worker 2)
```

`manager` là một object Python **trong bộ nhớ của một tiến trình**. Với `--workers 4`, có **bốn**
manager không biết gì về nhau. Client kết nối vào worker 1 sẽ **không bao giờ** nhận được tin
nhắn phát từ worker 2.

Triệu chứng kinh điển: chạy local (1 worker) thì hoàn hảo, lên production thì "thỉnh thoảng
không nhận được tin" — thực ra là đúng 3/4 số lần.

### Cách sửa: Redis pub/sub

```bash
uv add redis
```

```python
# src/realtime/manager.py
import redis.asyncio as redis


class RedisConnectionManager(ConnectionManager):
    def __init__(self, url: str) -> None:
        super().__init__()
        self._redis = redis.from_url(url, decode_responses=True)

    async def broadcast(self, room: str, message: dict) -> None:
        """Phát qua Redis — MỌI worker đều nhận."""
        await self._redis.publish(f"ws:{room}", json.dumps(message))

    async def _send_local(self, room: str, message: dict) -> None:
        await super().broadcast(room, message)

    async def listen(self) -> None:
        """Chạy nền trong lifespan của từng worker."""
        pubsub = self._redis.pubsub()
        await pubsub.psubscribe("ws:*")
        async for item in pubsub.listen():
            if item["type"] == "pmessage":
                room = item["channel"].removeprefix("ws:")
                await self._send_local(room, json.loads(item["data"]))
```

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(manager.listen())
    yield
    task.cancel()
```

Mỗi worker đăng ký nghe Redis và chuyển tiếp vào các kết nối **cục bộ** của mình. Broadcast từ
bất kỳ worker nào cũng tới được mọi client.

Đây chính xác là thứ Socket.IO của Nest gọi là *adapter* (`@socket.io/redis-adapter`). Cùng một
bài toán, chỉ khác là ở đây bạn nhìn thấy toàn bộ cơ chế.

---

## 14.6 Giữ kết nối sống

Proxy và load balancer đóng kết nối idle sau 30–60 giây. Cần nhịp tim:

```python
async def heartbeat(websocket: WebSocket, interval: int = 25) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await websocket.send_json({"type": "ping"})
        except Exception:
            return
```

```python
hb = asyncio.create_task(heartbeat(websocket))
try:
    ...vòng lặp chính...
finally:
    hb.cancel()
    await manager.disconnect(...)
```

Cấu hình nginx tương ứng:

```nginx
location /ws/ {
    proxy_pass http://api:8000;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;      # bắt buộc, nếu không WS không nâng cấp được
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 3600s;
}
```

Thiếu hai dòng `Upgrade`/`Connection`, kết nối WebSocket bị nginx xử lý như HTTP thường và bị
từ chối — lỗi phổ biến nhất khi đưa WebSocket lên production.

---

## 14.7 Test WebSocket

`TestClient` hỗ trợ sẵn:

```python
def test_echo(client):
    with client.websocket_connect("/ws/echo") as ws:
        ws.send_text("xin chào")
        assert ws.receive_text() == "echo: xin chào"


def test_khong_xac_thuc_bi_dong(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/tasks/abc") as ws:
            ws.send_json({"token": "rac"})
            ws.receive_json()
    assert exc.value.code == 1008


def test_broadcast_toi_moi_client(client, valid_ws_token):
    with client.websocket_connect("/ws/tasks/t1") as a, \
         client.websocket_connect("/ws/tasks/t1") as b:
        a.send_json({"token": valid_ws_token})
        b.send_json({"token": valid_ws_token})

        asyncio.run(manager.broadcast("task:t1", {"step": "done"}))

        assert a.receive_json()["step"] == "done"
        assert b.receive_json()["step"] == "done"
```

**Mutation test:** xoá `await manager.disconnect(...)` trong khối `finally`, rồi viết một test
kiểm tra `len(manager._rooms) == 0` sau khi client ngắt. Nếu test hiện tại vẫn xanh, rò rỉ kết
nối đang không được bảo vệ.

---

## 14.8 Kiểm chứng

```bash
# 1. Có công cụ dòng lệnh
npx wscat -c ws://127.0.0.1:8000/ws/echo
> xin chào
< echo: xin chào

# 2. Hoặc bằng Python
uv run --no-project --with websockets python -c "
import asyncio, websockets
async def main():
    async with websockets.connect('ws://127.0.0.1:8000/ws/echo') as ws:
        await ws.send('test')
        print(await ws.recv())
asyncio.run(main())
"

# 3. Đếm kết nối đang mở (kiểm tra rò rỉ)
curl http://127.0.0.1:8000/api/v1/admin/ws-stats

# 4. Thử với nhiều worker — bài kiểm tra thật sự
uv run uvicorn src.main:app --workers 4
#    Mở 2 client, kích hoạt broadcast. Không có Redis → chỉ 1 client nhận được.
```

Lệnh 4 là cách duy nhất tự thuyết phục mình rằng vấn đề nhiều worker là **có thật**.

---

## 14.9 Bẫy còn lại

### Bẫy 14.1 — Code đồng bộ chặn trong handler

```python
@router.websocket("/ws/x")
async def x(websocket: WebSocket, db: DbSession):
    await websocket.accept()
    while True:
        data = await websocket.receive_json()
        assets = db.scalars(select(Asset)).all()      # ❌ chặn MỌI kết nối WebSocket
```

Một truy vấn 200ms làm đứng toàn bộ WebSocket của worker đó. Dùng
`await run_in_threadpool(...)`.

### Bẫy 14.2 — Không giới hạn số kết nối

Mỗi WebSocket giữ một socket và một coroutine. Không giới hạn thì một script mở 100.000 kết nối
là hết file descriptor. Giới hạn theo user và theo IP:

```python
if len(manager.connections_of(user_id)) >= 5:
    await websocket.close(code=1008, reason="Quá nhiều kết nối")
    return
```

### Bẫy 14.3 — Tin tưởng dữ liệu client gửi qua WebSocket

Dữ liệu qua WebSocket **không** đi qua Pydantic tự động — không có `response_model`, không có
validate. Phải tự làm:

```python
try:
    command = WsCommand.model_validate(await websocket.receive_json())
except ValidationError as exc:
    await websocket.send_json({"error": "Lệnh không hợp lệ", "detail": exc.errors()})
    continue
```

Quên bước này là để ngỏ một cửa vào hoàn toàn không được kiểm tra.

### Bẫy 14.4 — Client không tự kết nối lại

Socket.IO tự reconnect; WebSocket thuần thì không. Frontend phải tự viết vòng lặp kết nối lại
có backoff. Backend nên hỗ trợ bằng cách cho phép **lấy lại trạng thái hiện tại** khi kết nối
lại (gửi snapshot ngay sau khi accept), thay vì chỉ phát sự kiện thay đổi.

---

## 14.10 Tự kiểm

1. Khi nào SSE đủ, khi nào cần WebSocket?
2. Vì sao không gửi được `Authorization` header từ trình duyệt? Ba cách thay thế?
3. `ConnectionManager` trong RAM hỏng thế nào khi chạy 4 worker? Cách sửa?
4. Vì sao `WebSocketDisconnect` không nên coi là lỗi?
5. Hai dòng nginx nào bắt buộc phải có cho WebSocket?

→ [Chương 15: GraphQL với Strawberry](15-graphql-strawberry.md)
