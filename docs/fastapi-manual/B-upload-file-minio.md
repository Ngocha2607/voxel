# Phụ lục B — Upload file & MinIO

> Phần sách Nest không có, nhưng Voxel bắt buộc phải có: model 3D là **file**, và file 200MB
> không thể đi qua cùng đường với JSON 2KB.

---

## B.1 Ba cách xử lý file, chọn cách nào

| Cách | Luồng | Dùng khi |
|---|---|---|
| **Qua API** | client → FastAPI → MinIO | File nhỏ (< 10MB), cần xử lý ngay: ảnh đại diện, thumbnail |
| **Presigned upload** | client → MinIO (trực tiếp) | File lớn — **cách đúng cho model 3D** |
| **Lưu vào DB** | bytes trong cột `BYTEA` | Gần như không bao giờ |

Cách 2 quan trọng: một file `.blend` 500MB đi qua FastAPI nghĩa là worker đó bị chiếm suốt thời
gian upload — nhiều phút trên mạng chậm. Với 4 worker và 4 người cùng upload, API **chết hoàn
toàn**. Presigned URL để client nói chuyện thẳng với MinIO/S3; backend chỉ ký một cái vé.

---

## B.2 MinIO

```yaml
# docker-compose.yml
  minio:
    image: minio/minio:RELEASE.2023-05-18T00-05-36Z
    container_name: fastapi_minio
    restart: unless-stopped
    environment:
      MINIO_ROOT_USER: ${MINIO_ROOT_USER}
      MINIO_ROOT_PASSWORD: ${MINIO_ROOT_PASSWORD}
    command: server /data --console-address ":9001"
    ports:
      - "9000:9000"      # API tương thích S3
      - "9001:9001"      # giao diện web
    volumes:
      - minio_data:/data
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:9000/minio/health/live"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 20s
```

Mở `http://localhost:9001` để xem bucket bằng giao diện.

MinIO nói **đúng giao thức S3**. Code viết cho MinIO chạy nguyên trên AWS S3, Cloudflare R2,
Backblaze B2 — chỉ đổi endpoint và khoá. Đó là lý do chọn nó thay vì lưu file lên đĩa.

```bash
uv add minio
```

---

## B.3 Service lưu trữ

```python
# src/storage/service.py
from datetime import timedelta

from minio import Minio
from minio.error import S3Error


class StorageService:
    def __init__(self, settings: Settings) -> None:
        self._client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_root_user,
            secret_key=settings.minio_root_password,
            secure=settings.minio_secure,        # False cho local, True cho production
        )
        self._bucket = settings.minio_bucket
        self._ensure_bucket()

    def _ensure_bucket(self) -> None:
        if not self._client.bucket_exists(self._bucket):
            self._client.make_bucket(self._bucket)

    def presigned_put(self, key: str, expires_minutes: int = 15) -> str:
        """URL để client PUT thẳng file lên. Không đi qua API."""
        return self._client.presigned_put_object(
            self._bucket, key, expires=timedelta(minutes=expires_minutes)
        )

    def presigned_get(self, key: str, expires_minutes: int = 10) -> str:
        """URL tải về có hạn. Bucket vẫn private."""
        return self._client.presigned_get_object(
            self._bucket, key, expires=timedelta(minutes=expires_minutes)
        )

    def stat(self, key: str):
        try:
            return self._client.stat_object(self._bucket, key)
        except S3Error as exc:
            if exc.code == "NoSuchKey":
                return None
            raise

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        from io import BytesIO
        self._client.put_object(self._bucket, key, BytesIO(data), len(data),
                                content_type=content_type)

    def remove(self, key: str) -> None:
        self._client.remove_object(self._bucket, key)


@lru_cache
def get_storage() -> StorageService:
    return StorageService(get_settings())


Storage = Annotated[StorageService, Depends(get_storage)]
```

`@lru_cache` cho singleton: `Minio` client giữ pool kết nối HTTP, tạo mới mỗi request là lãng
phí (chương 4).

`_ensure_bucket()` trong `__init__` là tiện lợi cho môi trường dev. Trên production, bucket nên
tạo sẵn bằng công cụ hạ tầng — app không nên có quyền tạo bucket.

---

## B.4 Luồng presigned upload

```
1. POST /assets/{id}/upload-url   → server trả {upload_url, file_key}
2. PUT <upload_url> (client → MinIO trực tiếp, không qua API)
3. POST /assets/{id}/confirm-upload → server xác minh và kích hoạt xử lý
```

### Bước 1 — Xin vé

```python
# src/assets/router.py
ALLOWED_EXT = {".glb", ".gltf", ".fbx", ".obj", ".blend"}
MAX_SIZE = 500 * 1024 * 1024      # 500MB


@router.post("/{asset_id}/upload-url", response_model=UploadTicket)
def create_upload_url(
    asset: OwnedAsset,          # dependency đã kiểm tra quyền sở hữu (chương 7)
    payload: UploadRequest,
    storage: Storage,
    db: DbSession,
):
    ext = Path(payload.filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValidationError(f"Định dạng {ext} không được hỗ trợ", allowed=sorted(ALLOWED_EXT))
    if payload.size > MAX_SIZE:
        raise ValidationError(f"File tối đa {MAX_SIZE // 1024 // 1024}MB")

    key = f"assets/{asset.id}/{uuid.uuid4().hex}{ext}"
    asset.pending_file_key = key
    db.commit()

    return UploadTicket(upload_url=storage.presigned_put(key), file_key=key)
```

### Bước 2 — Client tự upload

```javascript
await fetch(uploadUrl, {
  method: 'PUT',
  body: file,
  headers: { 'Content-Type': 'application/octet-stream' },
})
```

Không đi qua backend. Không chiếm worker. Tiến trình upload lấy từ `XMLHttpRequest.upload`.

### Bước 3 — Xác nhận và xác minh

```python
@router.post("/{asset_id}/confirm-upload", response_model=AssetRead)
def confirm_upload(
    asset: OwnedAsset,
    storage: Storage,
    db: DbSession,
    background: BackgroundTasks,
):
    if not asset.pending_file_key:
        raise ValidationError("Chưa xin URL upload")

    info = storage.stat(asset.pending_file_key)
    if info is None:
        raise ValidationError("Chưa thấy file trên kho lưu trữ")
    if info.size > MAX_SIZE:
        storage.remove(asset.pending_file_key)      # client nói dối về kích thước
        raise ValidationError("File vượt quá giới hạn")

    asset.file_key = asset.pending_file_key
    asset.file_size = info.size
    asset.pending_file_key = None
    db.commit()

    background.add_task(process_asset_file, asset.id)
    return asset
```

### Bẫy B.1 — Tin vào kích thước client khai

`payload.size` ở bước 1 là **do client gửi**. Client nói 5MB rồi upload 5GB thì presigned URL
vẫn nhận. Bước 3 **phải** gọi `stat()` để kiểm tra kích thước thật, và xoá file nếu vượt.

Chặn từ gốc bằng `presigned_post_policy` của MinIO — nó nhúng giới hạn kích thước vào chính
chữ ký, nên MinIO từ chối ngay lúc upload.

---

## B.5 Upload nhỏ qua API

Cho ảnh đại diện, thumbnail:

```python
from fastapi import File, UploadFile

MAX_AVATAR = 2 * 1024 * 1024      # 2MB
ALLOWED_IMAGE = {"image/jpeg", "image/png", "image/webp"}


@router.post("/me/avatar", response_model=ProfileRead)
async def upload_avatar(
    file: Annotated[UploadFile, File()],
    user: CurrentUser,
    storage: Storage,
    db: DbSession,
):
    if file.content_type not in ALLOWED_IMAGE:
        raise ValidationError(f"Chỉ nhận {', '.join(sorted(ALLOWED_IMAGE))}")

    # Đọc theo khối, dừng ngay khi vượt giới hạn
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(64 * 1024):
        total += len(chunk)
        if total > MAX_AVATAR:
            raise ValidationError("Ảnh tối đa 2MB")
        chunks.append(chunk)

    data = b"".join(chunks)
    if not _la_anh_that(data):
        raise ValidationError("File không phải ảnh hợp lệ")

    key = f"avatars/{user.id}/{uuid.uuid4().hex}.webp"
    await run_in_threadpool(storage.put_bytes, key, data, "image/webp")

    user.profile.avatar_key = key
    db.commit()
    return user.profile
```

Cần `python-multipart` (đã có trong `fastapi[standard]`).

### Bẫy B.2 — `await file.read()` không tham số

```python
data = await file.read()          # ❌ nạp TOÀN BỘ file vào RAM
```

Không có giới hạn, một request 2GB làm hết RAM và giết worker. Luôn đọc theo khối và đếm — như
đoạn trên.

### Bẫy B.3 — Tin `content_type`

`file.content_type` do **client khai**, không phải server phát hiện. Đổi một file `.exe` thành
`content_type: image/png` là chuyện của một dòng code.

Kiểm tra **magic bytes**:

```python
def _la_anh_that(data: bytes) -> bool:
    return (
        data.startswith(b"\xff\xd8\xff")                      # JPEG
        or data.startswith(b"\x89PNG\r\n\x1a\n")              # PNG
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")    # WEBP
    )
```

Nghiêm túc hơn: `python-magic`, hoặc mở bằng Pillow rồi **lưu lại** — thao tác này loại bỏ luôn
payload nhúng trong metadata ảnh.

### Bẫy B.4 — Tin tên file client gửi

```python
key = f"avatars/{file.filename}"          # ❌ filename = "../../etc/passwd"
key = f"avatars/{uuid.uuid4().hex}.webp"  # ✅ server tự sinh tên
```

**Không bao giờ** dùng tên file của client làm đường dẫn lưu trữ. Sinh tên mới, giữ tên gốc ở
một cột riêng nếu cần hiển thị.

---

## B.6 Tải về có kiểm soát

Model 3D là hàng đã bán — chỉ người mua mới được tải:

```python
@router.get("/{asset_id}/download")
def download(asset_id: int, user: CurrentUser, db: DbSession, storage: Storage):
    asset = asset_service.get_asset(db, asset_id)

    da_mua = db.scalar(
        select(OrderItem.id)
        .join(Order)
        .where(Order.user_id == user.id, Order.status == "paid",
               OrderItem.asset_id == asset_id)
    )
    if not da_mua and asset.owner_id != user.id:
        raise PermissionDeniedError("Bạn chưa mua model này")

    log_download(db, asset_id, user.id)
    return RedirectResponse(storage.presigned_get(asset.file_key, expires_minutes=10))
```

**Chuyển hướng tới presigned URL, không stream qua API.** File 500MB đi qua FastAPI chiếm worker
suốt thời gian tải; presigned URL để MinIO/S3/CDN lo.

Hạn 10 phút: đủ để bắt đầu tải, đủ ngắn để URL bị chia sẻ cũng nhanh hết hiệu lực.

### Bẫy B.5 — Bucket để public

Bucket public nghĩa là ai đoán được đường dẫn cũng tải được — **mọi kiểm tra quyền ở trên trở
thành vô nghĩa**. Kiểm tra:

```bash
curl -I http://localhost:9000/voxel-assets/assets/1/abc.glb      # mong đợi 403
```

Trả 200 là bucket đang public. Sửa policy ngay.

---

## B.7 Xử lý nền

```python
def process_asset_file(asset_id: int) -> None:
    with SessionLocal() as db:                # BackgroundTasks không có session của request
        asset = db.get(Asset, asset_id)
        storage = get_storage()

        data = storage.get_bytes(asset.file_key)
        asset.polygon_count = dem_polygon(data, asset.format)

        thumb = dung_thumbnail(data, asset.format)
        thumb_key = f"thumbnails/{asset.id}/{uuid.uuid4().hex}.webp"
        storage.put_bytes(thumb_key, thumb, "image/webp")

        asset.thumbnail_key = thumb_key
        asset.processing_status = "done"
        db.commit()
```

`BackgroundTasks` của FastAPI chạy **trong cùng tiến trình, sau khi response đã gửi**. Phù hợp
với việc ngắn (vài giây). Với việc nặng như convert model 3D:

| Công cụ | Khi nào |
|---|---|
| `BackgroundTasks` | < 5 giây, mất cũng không sao (gửi email, ghi log) |
| **Celery / ARQ / Dramatiq** | Lâu hơn, cần retry, cần theo dõi, không được mất |

`BackgroundTasks` mất sạch khi tiến trình restart — deploy giữa chừng là mọi tác vụ đang chạy
biến mất, không có dấu vết.

### Bẫy B.6 — Dùng session của request trong background task

```python
background.add_task(process, db, asset.id)      # ❌ db đã đóng khi task chạy
```

`get_db` đóng session ngay sau khi response gửi đi — **trước** khi background task chạy. Task
phải tự mở session mới (`with SessionLocal() as db:`).

---

## B.8 Kiểm chứng

```bash
# 1. MinIO khoẻ
docker compose ps minio
curl -f http://localhost:9000/minio/health/live && echo " OK"

# 2. Bucket tồn tại (xem ở http://localhost:9001)

# 3. Luồng presigned đầy đủ
BASE=http://127.0.0.1:8000/api/v1
URL=$(curl -s -X POST $BASE/assets/1/upload-url -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"filename":"m.glb","size":1024}' \
  | python -c "import sys,json;print(json.load(sys.stdin)['upload_url'])")

curl -X PUT "$URL" --upload-file ./m.glb
curl -X POST $BASE/assets/1/confirm-upload -H "Authorization: Bearer $TOKEN"

# 4. Bucket KHÔNG public
curl -o /dev/null -w "%{http_code}\n" http://localhost:9000/voxel-assets/assets/1/m.glb  # → 403

# 5. Chưa mua thì không tải được
curl -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer $TOKEN_NGUOI_KHAC" \
  $BASE/assets/1/download        # → 403

# 6. Giới hạn kích thước hoạt động
head -c 3000000 /dev/urandom > /tmp/to.png
curl -i -X POST $BASE/me/avatar -H "Authorization: Bearer $TOKEN" -F "file=@/tmp/to.png"  # → 422
```

Lệnh 4 và 5 là hai bài kiểm tra bảo mật quan trọng nhất của phụ lục này.

Test tự động:

```python
def test_khong_dung_ten_file_cua_client(client, seller, auth_headers):
    r = client.post("/api/v1/me/avatar",
                    files={"file": ("../../evil.png", VALID_PNG, "image/png")},
                    headers=auth_headers(seller))
    assert r.status_code == 200
    assert ".." not in r.json()["avatar_key"]


def test_chan_file_khong_phai_anh(client, seller, auth_headers):
    r = client.post("/api/v1/me/avatar",
                    files={"file": ("x.png", b"MZ\x90\x00 day la exe", "image/png")},
                    headers=auth_headers(seller))
    assert r.status_code == 422
```

Test thứ hai gửi header `image/png` với nội dung là file thực thi — nó chứng minh việc kiểm tra
magic bytes thật sự chạy, không chỉ tồn tại trong code.

---

## B.9 Tự kiểm

1. Vì sao file lớn không nên đi qua FastAPI?
2. `payload.size` ở bước xin URL có tin được không? Bù bằng cách nào?
3. `file.content_type` do ai quyết định? Kiểm tra thật bằng gì?
4. Vì sao không dùng `file.filename` làm khoá lưu trữ?
5. Vì sao background task không dùng được session của request?
6. Bucket public làm hỏng điều gì?
