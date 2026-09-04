# Phụ lục A — NestJS → FastAPI: bảng đối chiếu

> Tra nhanh. Gần như không có code — mỗi dòng chỉ vào chương tương ứng.

---

## A.1 Khái niệm cốt lõi

| NestJS | FastAPI | Khác biệt cần nhớ | Chương |
|---|---|---|---|
| `@Module({})` | package Python (thư mục) | Không có class module, không khai `imports`/`providers`. Thư mục **là** module. | 1 |
| `@Controller()` | `APIRouter()` | Là **object**, không phải class. Không DI qua constructor. | 2 |
| `@Injectable()` | hàm/class thường | Không decorator, không container. Muốn dùng thì `import`. | 2 |
| `@Get()` / `@Post()` | `@router.get()` / `@router.post()` | Gần như giống hệt | 2 |
| `@Param('id') id: number` | `id: int` (tên trùng path) | Suy ra từ **tên tham số**, không cần decorator | 2 |
| `@Query('q') q: string` | `q: str \| None = None` | Không trùng path + có default → query param | 2 |
| `@Body() dto: CreateDto` | `payload: AssetCreate` | Tham số kiểu Pydantic → tự là body | 2 |
| `@Headers()` | `Annotated[str, Header()]` | | 2 |
| DTO + `class-validator` | Pydantic `BaseModel` | Validate là **hệ quả của kiểu**, không phải decorator thêm | 2 |
| `PartialType(CreateDto)` | class kế thừa, mọi trường `\| None` | Không cần thư viện | 2 |
| `ValidationPipe` global | *(không có)* | Validate **luôn bật**, không tắt được | 3 |
| Custom Pipe (transform) | `Annotated[T, AfterValidator(f)]` | Gắn vào **kiểu**, không vào tham số | 3 |
| `ParseIntPipe` | annotation `int` | Không cần gì thêm | 2 |
| Middleware | `@app.middleware("http")` | Thứ tự **ngược**: thêm sau chạy trước | 3 |
| `ExceptionFilter` + `@Catch()` | `@app.exception_handler(Exc)` | Dò theo cây kế thừa (MRO) | 3 |
| `HttpException` | `HTTPException` | Gần như giống hệt | 3 |
| Guard + `@UseGuards()` | `Depends(f)` ném lỗi | Guard và "lấy dữ liệu" gộp làm một | 4, 7 |
| `@Roles('admin')` | `Depends(RequireRole("admin"))` | Class có `__call__` để nhận tham số | 4, 7 |
| Interceptor | middleware, hoặc dependency có `yield` | Không có khái niệm riêng | 3, 4 |
| `@nestjs/config` | `pydantic-settings` | Có kiểu + validate sẵn | 9 |
| `ConfigService.get('x')` | `settings.x` | Truy cập thuộc tính, IDE gợi ý được | 9 |

---

## A.2 Dependency Injection

| NestJS | FastAPI | Chương |
|---|---|---|
| DI container quét metadata lúc khởi động | *(không có container)* | 4 |
| Tiêm qua constructor | Tham số hàm + `Depends` | 4 |
| `useClass` | `Depends(TheClass)` | 4 |
| `useValue` | hằng số module / `app.state.x` | 4 |
| `useFactory` | hàm thường | 4 |
| `useExisting` | gán biến (`alias = original`) | 4 |
| Scope `DEFAULT` (singleton) | `@lru_cache` trên factory | 4 |
| Scope `REQUEST` | `Depends(f)` (mặc định) | 4 |
| Scope `TRANSIENT` | `Depends(f, use_cache=False)` | 4 |
| `forwardRef()` cho phụ thuộc vòng | annotation dạng chuỗi + `TYPE_CHECKING` | 6 |
| `OnModuleInit` / `OnModuleDestroy` | `lifespan` (asynccontextmanager) | 4 |
| `Test.createTestingModule().overrideProvider()` | `app.dependency_overrides[f] = g` | 4, 13 |

---

## A.3 Cơ sở dữ liệu

| NestJS + TypeORM | FastAPI + SQLAlchemy 2.0 | Chương |
|---|---|---|
| `@Entity()` | `class X(Base)` + `__tablename__` | 5 |
| `@Column()` | `Mapped[T] = mapped_column(...)` | 5 |
| `@PrimaryGeneratedColumn()` | `mapped_column(primary_key=True)` | 5 |
| `@OneToOne` + `@JoinColumn` | `relationship(uselist=False)` + FK `unique=True` | 6 |
| `@OneToMany` / `@ManyToOne` | `relationship(back_populates=...)` | 6 |
| `@ManyToMany` + `@JoinTable` | `relationship(secondary=bang_noi)` | 6 |
| `@InjectRepository(X)` | `db: Session` truyền vào service | 5 |
| `repository.find()` | `db.scalars(select(X)).all()` | 5 |
| `repository.findOne({where})` | `db.scalars(select(X).where(...)).one_or_none()` | 5 |
| `repository.findOneBy({id})` | `db.get(X, id)` | 5 |
| `repository.save(entity)` | `db.add(x)` + `db.commit()` | 5 |
| `relations: ['owner']` | `.options(selectinload(X.owner))` | 6 |
| `eager: true` | `lazy="selectin"` trên relationship | 6 |
| `typeorm migration:generate` | `alembic revision --autogenerate` | 8 |
| `typeorm migration:run` | `alembic upgrade head` | 8 |
| Migration sinh ra SQL | Migration sinh ra **Python chạy được** | 8 |
| `@nestjs/mongoose` + Schema | Beanie `Document` | 11 |
| `populate()` | `fetch_links=True` | 11 |

---

## A.4 Xác thực

| NestJS | FastAPI | Chương |
|---|---|---|
| `@nestjs/passport` + Strategy | một hàm dependency | 7 |
| `PassportStrategy.validate()` | thân hàm `get_current_user` | 7 |
| `@UseGuards(AuthGuard('jwt'))` | `user: CurrentUser` trong tham số | 7 |
| `JwtModule.register({secret})` | đọc từ `Settings` | 7, 9 |
| `@nestjs/jwt` | `pyjwt` | 7 |
| `bcrypt` | `pwdlib[argon2]` (**không** `passlib`) | 7 |
| API key strategy | `APIKeyHeader` | 7 |
| `speakeasy` (2FA) | `pyotp` | 7 |

---

## A.5 Tài liệu, GraphQL, WebSocket

| NestJS | FastAPI | Chương |
|---|---|---|
| `@nestjs/swagger` + `@ApiProperty()` | *(không cần gì)* — sinh từ type hint | 10 |
| `@ApiOperation({summary})` | tham số `summary=` hoặc docstring | 10 |
| `@ApiResponse({status, type})` | `responses={404: {...}}` | 10 |
| `@ApiBearerAuth()` | tự có khi dùng `oauth2_scheme` | 10 |
| Plugin swagger trong `nest-cli.json` | *(không có bước này)* | 10 |
| `@nestjs/graphql` (code first) | Strawberry | 15 |
| File `.graphql` + codegen typings | *(không cần)* — schema từ type hint | 15 |
| `@Resolver()` / `@Query()` / `@Mutation()` | `@strawberry.type` / `.field` / `.mutation` | 15 |
| `@UseGuards()` trong resolver | `permission_classes=[...]` | 16 |
| `@nestjs/websockets` + Socket.IO | `@router.websocket` (WS thuần) | 14 |
| Rooms có sẵn | tự viết `ConnectionManager` | 14 |
| Tự reconnect | **không có** — frontend tự lo | 14 |
| `@socket.io/redis-adapter` | tự viết Redis pub/sub | 14 |

---

## A.6 Testing và công cụ

| NestJS | FastAPI | Chương |
|---|---|---|
| Jest | pytest | 13 |
| `describe` / `it` | `class Test*` / `def test_*` | 13 |
| `beforeEach` | fixture | 13 |
| `jest.fn()` | `unittest.mock.Mock` / `monkeypatch` | 13 |
| `jest.spyOn` | `monkeypatch.setattr` | 13 |
| `supertest` | `TestClient` | 13 |
| `Test.createTestingModule` | `app.dependency_overrides` | 13 |
| `it.each([...])` | `@pytest.mark.parametrize` | 13 |
| npm / pnpm | `uv` | 1 |
| `package.json` | `pyproject.toml` | 1 |
| `package-lock.json` | `uv.lock` | 1 |
| `nvm` | `uv python pin` (gộp luôn) | 1 |
| ESLint + Prettier | `ruff` (gộp cả hai) | 1 |
| `nest start --watch` | `fastapi dev` | 1 |
| `nest new` | *(không có)* — tự dựng khung | 1 |
| `nest g resource` | *(không có)* | 1 |

---

## A.7 Những thứ Nest có mà FastAPI **không** có

Danh sách này quan trọng hơn mọi bảng ở trên — đây là chỗ bạn phải tự bù.

| Thiếu | Bù bằng |
|---|---|
| CLI scaffold (`nest g`) | Tự tạo thư mục, hoặc viết template cho riêng mình |
| Cấu trúc dự án ép sẵn | Quy ước tự đặt + code review (chương 1) |
| DI container | `Depends` + `@lru_cache` (chương 4) |
| Vòng đời module | `lifespan` cấp app (chương 4) |
| Socket.IO (rooms, reconnect, fallback) | Tự viết hoặc dùng `python-socketio` |
| Task scheduler (`@nestjs/schedule`) | APScheduler, Celery beat, hoặc cron hệ thống |
| Queue (`@nestjs/bull`) | Celery, ARQ, Dramatiq |
| Cache module | `redis` + tự viết, hoặc `fastapi-cache2` |
| Health check module (`@nestjs/terminus`) | Tự viết (chương 12) |
| Microservices transport | Tự chọn (gRPC, NATS, Kafka client) |

---

## A.8 Những thứ FastAPI có mà Nest không có (hoặc kém hơn)

| Có | Nghĩa là |
|---|---|
| OpenAPI **tự động, không cấu hình** | Không có `@ApiProperty` phải bảo trì song song |
| Kiểu tồn tại lúc chạy | Không cần `reflect-metadata`, không cần decorator mô tả kiểu |
| `dependency_overrides` một dòng | Không cần dựng `TestingModule` |
| Dependency **thêm query param** cho endpoint | Không có tương đương ở Nest |
| Dependency có `yield` | Setup/teardown theo request, gọn hơn Interceptor |
| Chọn sync/async **theo từng route** | Không phải async hoá cả ứng dụng |
| Pydantic gom **mọi** lỗi validate vào một response | `class-validator` cũng làm được, nhưng phải bật |

---

## A.9 Bảy điều dễ mắc nhất khi từ Nest sang

1. **Tìm DI container.** Không có. `Depends` là hàm gọi hàm.
2. **Bọc mọi thứ vào class.** Python có namespace ở cấp module; hàm là đủ.
3. **Thêm `AssetRepository` chỉ để chuyển tiếp lời gọi.** `Session` đã là repository.
4. **Viết `async def` cho mọi thứ.** Code đồng bộ trong `async def` chặn event loop.
5. **Đợi "ValidationPipe" phải bật.** Nó luôn bật.
6. **Dùng model DB làm DTO.** Chương 2 và 18 nói vì sao đó là lỗ hổng.
7. **Đặt `src/__init__.py` không rỗng.** Kéo theo chuỗi import không lường trước (chương 1).
