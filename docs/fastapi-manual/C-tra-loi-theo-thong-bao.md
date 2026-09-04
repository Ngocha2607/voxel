# Phụ lục C — Tra lỗi theo thông báo

> Bạn đang gặp một lỗi. Tìm chuỗi gần giống nhất trong bảng, đọc **cơ chế**, rồi mở chương nếu
> cần hiểu sâu. Dùng `Ctrl+F` với vài từ đặc trưng trong thông báo lỗi.
>
> Mục [C.9](#c9-nhóm-nguy-hiểm-nhất--lỗi-không-báo-gì) là nhóm quan trọng nhất: những hỏng hóc
> **không sinh ra thông báo nào**.

---

## C.1 Khởi động app

| Thông báo | Cơ chế | Chương |
|---|---|---|
| `ValidationError: N validation errors for Settings` / `Field required` khi chạy test không đụng DB | `src/__init__.py` không rỗng → import bất cứ thứ gì trong `src` cũng kéo theo `database.py` → `create_engine` chạy → đòi biến môi trường | [1](01-bat-dau-voi-fastapi.md) |
| `uv sync` báo cài **0 gói**, không lỗi gì | Một `[tool.*]` bị chèn vào giữa `[project]` — TOML không có dấu đóng bảng nên `dependencies` bị nuốt vào section đó | [1](01-bat-dau-voi-fastapi.md) |
| `RuntimeError: Form data requires "python-multipart" to be installed` | Dùng `OAuth2PasswordRequestForm` hoặc `UploadFile` mà thiếu gói. Có sẵn trong `fastapi[standard]` | [7](07-authentication.md), [B](B-upload-file-minio.md) |
| `AttributeError: module 'bcrypt' has no attribute '__about__'` | Đang dùng `passlib` (ngừng phát triển 2020) với `bcrypt >= 4.1`. Đổi sang `pwdlib[argon2]` | [7](07-authentication.md) |
| `ImportError: cannot import name 'X' (most likely due to a circular import)` | Hai file models import thẳng lẫn nhau. Dùng `if TYPE_CHECKING:` + annotation dạng chuỗi | [6](06-quan-he-relations.md) |
| App chạy nhưng `/docs` trả 404 | `docs_url=None` vì `DEBUG=false`. Trên production đó là **đúng** | [10](10-openapi-swagger.md), [12](12-deploy.md) |
| `/docs` mở ra trang trắng | Swagger UI tải JS/CSS từ CDN — môi trường chặn Internet. Tự phục vụ file tĩnh | [10](10-openapi-swagger.md) |

---

## C.2 Cơ sở dữ liệu và SQLAlchemy

| Thông báo | Cơ chế | Chương |
|---|---|---|
| `MissingGreenlet: greenlet_spawn has not been called` | Chạm vào quan hệ chưa nạp trên engine **bất đồng bộ**. Voxel dùng engine đồng bộ chính vì lỗi này không nói gì về nguyên nhân thật | [5](05-sqlalchemy-postgres.md) |
| `DetachedInstanceError: Instance <X> is not bound to a Session` | Dùng object ORM sau khi session đóng, hoặc `expire_on_commit=True` khiến object hết hạn sau `commit()` | [5](05-sqlalchemy-postgres.md), [6](06-quan-he-relations.md) |
| `InFailedSqlTransaction: current transaction is aborted, commands ignored until end of transaction block` | Một câu lệnh đã lỗi mà **chưa `db.rollback()`**. Postgres huỷ cả transaction | [5](05-sqlalchemy-postgres.md) |
| `OperationalError: server closed the connection unexpectedly` | Kết nối trong pool đã chết (DB restart, firewall cắt). Bật `pool_pre_ping=True` | [5](05-sqlalchemy-postgres.md) |
| `UndefinedColumn: column assets.is_published does not exist` | Sửa model nhưng chưa sinh/áp migration. Chạy `alembic check` | [8](08-migrations-seeding.md) |
| `InvalidRequestError: expression 'Asset' failed to locate a name` | Class trong annotation dạng chuỗi chưa được import ở đâu cả — registry của `Base` không phân giải được tên | [6](06-quan-he-relations.md) |
| `IntegrityError: duplicate key value violates unique constraint` | Vi phạm `UNIQUE`. Bắt nó, **`db.rollback()`**, rồi ném lỗi domain (409) | [5](05-sqlalchemy-postgres.md) |
| `ForeignKeyViolation: update or delete on table "users" violates foreign key constraint` | Xoá bản ghi cha khi thiếu `cascade` ở ORM và `ondelete` ở DB | [6](06-quan-he-relations.md) |
| `MultipleResultsFound` | `one()` / `one_or_none()` nhận nhiều hơn một dòng — dữ liệu sai giả định. Đây là lỗi **tốt**: `first()` sẽ giấu nó đi | [5](05-sqlalchemy-postgres.md) |
| Build `psycopg2-binary` hỏng trên Windows / Python 3.14 | Chưa có wheel. Dùng `psycopg[binary]` (bản 3) và URL `postgresql+psycopg://` | [5](05-sqlalchemy-postgres.md) |
| `FATAL: sorry, too many clients already` | `workers × (pool_size + max_overflow)` vượt `max_connections` của Postgres | [12](12-deploy.md) |

---

## C.3 Alembic

| Thông báo | Cơ chế | Chương |
|---|---|---|
| `InterpolationSyntaxError: '%' must be followed by '%' or '('` | Mật khẩu DB chứa `%`, mà `alembic.ini` đọc bằng `configparser`. Dùng `.replace("%", "%%")` | [8](08-migrations-seeding.md) |
| `FAILED: Multiple head revisions are present for given argument 'head'` | Hai người cùng tạo migration từ cùng một `down_revision`. `alembic merge` | [8](08-migrations-seeding.md) |
| `NotNullViolation: column "x" of relation "y" contains null values` | Thêm cột `NOT NULL` vào bảng đã có dữ liệu. Quy trình: nullable → điền → siết | [8](08-migrations-seeding.md) |
| `NameError: name 'sqlmodel' is not defined` trong file migration | Alembic sinh kiểu `sqlmodel.sql.sqltypes.AutoString` nhưng không tự thêm import. Sửa `script.py.mako` | [18](18-sqlmodel.md) |
| `NameError: name 'Vector' is not defined` trong file migration | Tương tự, với `pgvector`. Thêm `from pgvector.sqlalchemy import Vector` | [23](23-tim-kiem-ngu-nghia-pgvector.md) |
| Thiếu biến môi trường khi chạy `alembic` | `pydantic-settings` đọc `.env` theo **thư mục hiện tại**. Chạy từ gốc dự án | [8](08-migrations-seeding.md) |

---

## C.4 Xác thực

| Thông báo | Cơ chế | Chương |
|---|---|---|
| `InvalidSubjectError: Subject must be a string` | `sub` trong JWT là số. RFC 7519 buộc là chuỗi; PyJWT ≥ 2.10 từ chối | [7](07-authentication.md) |
| `ExpiredSignatureError` | Token hết hạn — trả **401**, không phải 403, để client biết đường refresh | [7](07-authentication.md) |
| `InvalidTokenError` / `DecodeError` | Chữ ký sai: `SECRET_KEY` đã đổi, hoặc token bị sửa, hoặc token của môi trường khác | [7](07-authentication.md) |
| Endpoint có `Security(..., scopes=[...])` nhưng **không kiểm tra scope** | Dùng `Depends()` thay vì `Security()` → `security_scopes.scopes` rỗng, bỏ qua im lặng | [25](25-oauth2-scopes.md) |
| Webhook luôn trả **401 chữ ký sai** dù secret đúng | Body đã bị parse rồi `json.dumps` lại — chữ ký tính trên byte khác byte gốc | [26](26-webhook-thanh-toan.md) |
| `await request.body()` trả về **rỗng** | Một `BaseHTTPMiddleware` đã tiêu thụ luồng trước đó | [26](26-webhook-thanh-toan.md) |
| Body JSON bị từ chối vì thiếu `Content-Type` | `strict_content_type` bật mặc định từ FastAPI 0.132 | [D.15](D-tinh-nang-fastapi-con-lai.md) |
| Nhận **403** khi chưa đăng nhập (đáng lẽ 401) | Nhầm ngữ nghĩa: 401 = chưa biết bạn là ai, 403 = biết rồi nhưng không đủ quyền | [7](07-authentication.md) |
| Nút **Authorize** trong `/docs` không chạy | `tokenUrl` sai. Phải là đường dẫn **tương đối**, không có `/` đầu: `api/v1/auth/login` | [10](10-openapi-swagger.md) |
| Header `WWW-Authenticate` biến mất khỏi 401 | Handler `HTTPException` tuỳ biến quên chuyển tiếp `exc.headers` | [3](03-middleware-exception-validation.md) |
| Đặt lại mật khẩu xong, token cũ **vẫn dùng được** | Thiếu `token_version` — JWT không thu hồi được nếu không có cơ chế phiên bản | [20](20-email-khoi-phuc-tai-khoan.md) |

---

## C.5 Test

| Thông báo | Cơ chế | Chương |
|---|---|---|
| `AttributeError: 'NoneType' object has no attribute ...` ở chỗ chẳng liên quan | `TestClient(app)` không dùng `with` → `lifespan` không chạy → tài nguyên khởi tạo trong đó là `None` | [13](13-testing.md) |
| Test **xanh khi chạy riêng, đỏ khi chạy cả bộ** | Rò rỉ trạng thái: quên `app.dependency_overrides.clear()`, hoặc dữ liệu không được rollback | [4](04-dependency-injection.md), [13](13-testing.md) |
| Test xanh tuần tự, đỏ với `pytest -n auto` | Test phụ thuộc lẫn nhau hoặc dùng chung tài nguyên | [13](13-testing.md) |
| `CollectionWasNotInitialized` trong test Mongo | Fixture chưa gọi `init_beanie`, hoặc thiếu class trong `document_models` | [11](11-mongodb-beanie.md) |
| Dữ liệu test dính sang nhau | Fixture `db` chưa dùng transaction + rollback (`join_transaction_mode="create_savepoint"`) | [13](13-testing.md) |
| Test LLM đỏ ngẫu nhiên | Đang assert bằng nhau trên output không xác định. Chuyển sang assert **tính chất** | [24](24-eval-tinh-nang-llm.md) |

---

## C.6 Chạy nền và hạ tầng

| Thông báo | Cơ chế | Chương |
|---|---|---|
| Celery treo hoặc lỗi khi khởi động trên **Windows** | Pool `prefork` cần `fork()` của Unix. Dùng `--pool=solo` lúc dev, hoặc chạy worker trong Docker | [19](19-chay-nen-celery.md) |
| `EncodeError` / `Object of type Asset is not JSON serializable` | Truyền object ORM làm tham số task. Truyền `asset.id` | [19](19-chay-nen-celery.md) |
| Trạng thái task luôn là `PENDING` | Celery không lưu task chưa tồn tại — `task_id` bịa cũng trả `PENDING`. Tự lưu `task_id` để đối chiếu | [19](19-chay-nen-celery.md) |
| Việc trong hàng đợi **biến mất** sau khi Redis đầy | `maxmemory-policy` mặc định xoá key cũ. Đặt `noeviction` | [19](19-chay-nen-celery.md) |
| Lịch Beat chạy **hai lần** mỗi kỳ | Đang chạy hai tiến trình Beat. Chỉ được có một | [19](19-chay-nen-celery.md) |
| `connection refused` khi gọi API trong container | Server nghe `127.0.0.1` (loopback của chính container). Dùng `--host 0.0.0.0` | [12](12-deploy.md) |
| `connection refused` tới Postgres **trong CI** | Job chạy trong `container:` thì phải gọi bằng **tên service**, không phải `localhost` | [21](21-kiem-tra-kieu-va-ci.md) |
| Redirect từ HTTPS về HTTP sau nginx | Thiếu `--proxy-headers` nên app không đọc `X-Forwarded-Proto` | [12](12-deploy.md) |
| WebSocket bị nginx từ chối | Thiếu `proxy_set_header Upgrade` và `Connection "upgrade"` | [14](14-websocket.md) |
| Client WebSocket chỉ nhận được một phần thông báo broadcast | `ConnectionManager` nằm trong RAM một tiến trình; 4 worker = 4 manager. Cần Redis pub/sub | [14](14-websocket.md) |

---

## C.7 Cấu hình

| Thông báo | Cơ chế | Chương |
|---|---|---|
| `SettingsError: error parsing value for field "cors_origins" from source "DotEnvSettingsSource"` | Kiểu phức tạp (`list`, `dict`) trong `.env` phải là **JSON**: `["a","b"]`, không phải `a,b` | [9](09-configuration.md) |
| `Field required` cho biến rõ ràng **có** trong `.env` | Gõ nhầm tên biến; `extra="ignore"` bỏ qua biến lạ im lặng. Tạm đổi `extra="forbid"` để tìm | [9](09-configuration.md) |
| Đổi `.env` mà app không đổi hành vi | `get_settings` có `@lru_cache` — phải khởi động lại tiến trình | [9](09-configuration.md) |

---

## C.8 API và AI

| Thông báo | Cơ chế | Chương |
|---|---|---|
| `ResponseValidationError` → **500** ở endpoint trông có vẻ đúng | Dữ liệu trả về không khớp `response_model` (thiếu trường, sai kiểu) | [10](10-openapi-swagger.md) |
| **422** khi gọi `/assets/featured` | Route tĩnh khai **sau** route động `/{asset_id}` → khớp nhầm rồi thử ép `"featured"` sang `int` | [2](02-xay-rest-api.md) |
| Response **thiếu trường** mà service rõ ràng có trả | `response_model` lọc bỏ trường không khai — đây là tính năng bảo mật | [2](02-xay-rest-api.md) |
| `Duplicate Operation ID` | Hai hàm endpoint trùng tên sau khi đặt lại `operation_id` | [10](10-openapi-swagger.md) |
| `TypeError: Object of type ObjectId is not JSON serializable` | Khoá chính Mongo. Dùng `PydanticObjectId` với `alias="_id"` | [11](11-mongodb-beanie.md) |
| `AttributeError: 'ThinkingBlock' object has no attribute 'text'` | Đọc `response.content[0].text`. Phải lọc `if block.type == "text"` | [22](22-tich-hop-llm.md) |
| **400** khi gửi `budget_tokens` | Đã bị gỡ trên Claude Opus 5. Dùng `output_config={"effort": ...}` | [22](22-tich-hop-llm.md) |
| **400** khi gửi `temperature` / `top_p` / `top_k` | Cũng đã bị gỡ trên các model hiện tại — mọi hướng dẫn cũ đều mở đầu bằng `temperature=0` | [24](24-eval-tinh-nang-llm.md) |
| `ValueError` khi gọi non-streaming với `max_tokens` lớn | SDK từ chối request nó ước tính chạy quá ~10 phút. Dùng `messages.stream()` | [22](22-tich-hop-llm.md) |
| Toàn bộ API đứng khi Anthropic chậm | Timeout mặc định của SDK là **10 phút**. Đặt `timeout=60.0` | [22](22-tich-hop-llm.md) |
| `DataException: expected 768 dimensions, not 384` | Số chiều `Vector(n)` không khớp model nhúng | [23](23-tim-kiem-ngu-nghia-pgvector.md) |

---

## C.9 Nhóm nguy hiểm nhất — lỗi **không báo gì**

Không có traceback nào để tra. Bạn chỉ phát hiện khi đi tìm, nên bảng này đáng đọc **trước** khi
gặp sự cố.

| Triệu chứng | Nguyên nhân | Cách phát hiện | Chương |
|---|---|---|---|
| `alembic upgrade head` chạy xong, **không có bảng nào** | `ruff --fix` xoá dòng import model trong `env.py` vì "không dùng" → `Base.metadata` rỗng → migration rỗng | `grep -c "op\." alembic/versions/*.py` phải > 0 | [8](08-migrations-seeding.md) |
| Endpoint 20ms lúc dev, 3 giây trên production | N+1: chạm quan hệ trong vòng lặp | `echo=True` rồi **đếm câu SQL**; test đếm truy vấn | [6](06-quan-he-relations.md) |
| Cả server đứng hình dưới tải | Code đồng bộ chạy trong `async def` → chặn event loop. Không lỗi, chỉ chậm | Rà mọi `async def` xem có gọi I/O đồng bộ không | [1](01-bat-dau-voi-fastapi.md), [11](11-mongodb-beanie.md) |
| PATCH làm mất sạch các trường khác | `model_dump()` thiếu `exclude_unset=True` → trường không gửi bị ghi `None` | Test: PATCH một trường, assert trường khác không đổi | [2](02-xay-rest-api.md) |
| Hoá đơn LLM cao bất thường | Prompt cache không ăn (timestamp hoặc dict không sắp xếp trong tiền tố) | `usage.cache_read_input_tokens` bằng 0 suốt | [22](22-tich-hop-llm.md) |
| Tìm kiếm vector đúng nhưng rất chậm | Truy vấn dùng toán tử khoảng cách khác với loại index → Postgres bỏ qua index | `EXPLAIN ANALYZE` thấy `Seq Scan` | [23](23-tim-kiem-ngu-nghia-pgvector.md) |
| Người dùng này thấy dữ liệu của người khác | DataLoader tạo ở cấp module → cache sống xuyên request | Loader phải tạo trong `context_getter` | [17](17-graphql-nang-cao.md) |
| DataLoader trả **nhầm dữ liệu** giữa các bản ghi | `load_fn` trả về danh sách không đúng thứ tự/độ dài của `keys` | Luôn dựng dict rồi map lại theo `keys` | [17](17-graphql-nang-cao.md) |
| Task Celery báo thành công nhưng không làm gì | Thân task nuốt exception mà không `raise` lại | Flower xanh nhưng dữ liệu không đổi | [19](19-chay-nen-celery.md) |
| Tác vụ chạy hai lần (trừ tiền hai lần) | `task_acks_late` giao **at-least-once**; task chưa bất biến | Test "chạy hai lần không hỏng" | [19](19-chay-nen-celery.md) |
| Biến trong `.env` bị bỏ qua | Gõ nhầm tên + `extra="ignore"` | Tạm bật `extra="forbid"` | [9](09-configuration.md) |
| Frontend hỏng sau khi deploy backend | Xoá/đổi tên trường mà không ai để ý | Diff `openapi.json` / `schema.graphql` trong CI | [10](10-openapi-swagger.md), [21](21-kiem-tra-kieu-va-ci.md) |
| Bucket MinIO tải được không cần đăng nhập | Bucket để public → mọi kiểm tra quyền ở API thành vô nghĩa | `curl` thẳng vào URL object, mong đợi 403 | [B](B-upload-file-minio.md) |
| Điểm eval đẹp nhưng người dùng không xài | Bộ mẫu vàng không phản ánh thực tế, hoặc prompt đã overfit vào bộ mẫu | So với tỉ lệ "dùng gợi ý này" trên production | [24](24-eval-tinh-nang-llm.md) |
| Test **không thể đỏ** | Test không có assert có ý nghĩa | Mutation testing: làm hỏng code, test phải đỏ | [13](13-testing.md) |

---

## C.10 Bốn lệnh chẩn đoán dùng được cho hầu hết mọi thứ

```bash
# 1. Xem SQL thật sự chạy (số một cho mọi vấn đề DB và hiệu năng)
#    Bật echo=True trong create_engine, gọi lại endpoint, ĐẾM số câu SELECT

# 2. Trạng thái thật của tầng hạ tầng
docker compose ps                 # cột STATUS phải là (healthy), không phải chỉ Up
docker compose logs -f --tail=50 api worker

# 3. Model và DB có khớp nhau không
uv run alembic check              # "No new upgrade operations detected."

# 4. Môi trường có đúng lockfile không
uv sync --dry-run                 # "Would make no changes"
```

Và nguyên tắc bao trùm cả cuốn sách: **chạy thật để kiểm chứng, đừng đọc code rồi đoán.** Phần
lớn các mục trong phụ lục này được thêm vào sau khi một suy luận nghe rất hợp lý hoá ra sai.
