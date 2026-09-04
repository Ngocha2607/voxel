# Chương 23 — Tìm kiếm ngữ nghĩa với pgvector

> **Mục tiêu:** để người dùng gõ "xe hơi cổ điển" và tìm ra model đặt tên "Vintage Sedan" —
> mà **không** thêm một hệ cơ sở dữ liệu nào mới vào Voxel.

---

## 23.1 Vì sao `ILIKE` không đủ

Chương 5 tìm kiếm thế này:

```python
stmt = stmt.where(Asset.title.ilike(f"%{search}%"))
```

Nó khớp **chuỗi ký tự**, nên hỏng ở mọi trường hợp thú vị:

| Người dùng gõ | Model tên | `ILIKE` | Người thật |
|---|---|---|---|
| `xe hơi` | Vintage Sedan | ❌ | ✅ |
| `ô tô` | Xe hơi cổ điển | ❌ | ✅ |
| `nhà` | Biệt thự hiện đại | ❌ | ✅ |
| `cay thong` (không dấu) | Cây thông | ❌ | ✅ |
| `charater` (gõ sai) | Character | ❌ | ✅ |

**Embedding** giải quyết bằng cách so **ý nghĩa** thay vì mặt chữ: mỗi đoạn văn bản được ánh xạ
thành một vector vài trăm chiều, và hai đoạn cùng ý nghĩa nằm gần nhau trong không gian đó.
"Khoảng cách" đo bằng cosine giữa hai vector.

Điều hay: **không cần thêm Elasticsearch hay vector database riêng.** Postgres 17 đã có sẵn
`pgvector`, và Voxel đã có Postgres.

---

## 23.2 Bật pgvector

```yaml
# docker-compose.yml — đổi image
  pg_db:
    image: pgvector/pgvector:pg17        # thay cho postgres:17-alpine
```

```bash
docker compose up -d pg_db        # nhớ up -d, sửa file không tác động container đang chạy
```

```bash
uv add pgvector fastembed
```

Extension phải bật bằng **migration**, không phải gõ tay — nếu không, môi trường mới sẽ thiếu:

```python
# alembic/versions/xxxx_them_pgvector.py
def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column("assets", sa.Column("embedding", Vector(768), nullable=True))
    op.add_column("assets", sa.Column("embedding_model", sa.String(80), nullable=True))
    op.add_column("assets", sa.Column("embedding_hash", sa.String(64), nullable=True))
    op.execute(
        "CREATE INDEX ix_assets_embedding_hnsw ON assets "
        "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )


def downgrade() -> None:
    op.drop_index("ix_assets_embedding_hnsw", table_name="assets")
    op.drop_column("assets", "embedding_hash")
    op.drop_column("assets", "embedding_model")
    op.drop_column("assets", "embedding")
```

File migration cần `from pgvector.sqlalchemy import Vector` ở đầu — Alembic autogenerate **không
tự thêm** import này (cùng loại bẫy với SQLModel ở chương 18).

### Ba cột, không phải một

`embedding` một mình là không đủ:

| Cột | Vì sao cần |
|---|---|
| `embedding` | Chính vector |
| `embedding_model` | Đổi model nhúng thì **mọi vector cũ thành rác** — xem Bẫy 23.1 |
| `embedding_hash` | Băm của văn bản nguồn; giống nhau thì bỏ qua, khỏi tính lại |

---

## 23.3 Model

```python
# src/assets/models.py
from pgvector.sqlalchemy import Vector

EMBEDDING_DIM = 768


class Asset(Base):
    # ... các cột chương 5 ...
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), default=None)
    embedding_model: Mapped[str | None] = mapped_column(String(80), default=None)
    embedding_hash: Mapped[str | None] = mapped_column(String(64), default=None)
```

`Vector(768)` — số 768 phải khớp **chính xác** số chiều của model nhúng. Sai số chiều thì
Postgres từ chối ghi:

```
DataException: expected 768 dimensions, not 384
```

Đây là một trong số ít lỗi trong sách này báo rất rõ — hãy biết ơn nó.

---

## 23.4 Sinh embedding

Hai hướng, chọn theo ràng buộc thật:

| | Model chạy tại chỗ (`fastembed`) | Dịch vụ API |
|---|---|---|
| Chi phí | 0 | Tính theo token |
| Dữ liệu ra ngoài | Không | Có |
| Độ trễ | ~20–50ms/văn bản (CPU) | Round-trip mạng |
| Chất lượng tiếng Việt | Tốt với model đa ngữ | Thường tốt hơn |
| Vận hành | Thêm ~300MB RAM cho worker | Không |

**Voxel chọn chạy tại chỗ**, trong Celery worker. Lý do: mỗi asset chỉ nhúng một lần, khối
lượng nhỏ, và không phải gửi mô tả sản phẩm của người bán ra dịch vụ thứ ba.

Model phải là **đa ngữ** — model chỉ huấn luyện tiếng Anh sẽ coi "cây thông" và "pine tree" là
hai thứ xa nhau. `intfloat/multilingual-e5-base` (768 chiều) là lựa chọn phổ biến có tiếng
Việt; kiểm tra danh sách model mà `fastembed` hỗ trợ trước khi chốt, và **ghim đúng tên** vào
`Settings`.

```python
# src/ai/embedding.py
import hashlib
from functools import lru_cache

from fastembed import TextEmbedding

MODEL_NAME = "intfloat/multilingual-e5-base"


@lru_cache
def get_embedder() -> TextEmbedding:
    """Nạp model MỘT LẦN cho cả tiến trình — nạp lại mỗi lần là vài giây."""
    return TextEmbedding(model_name=MODEL_NAME)


def van_ban_nguon(asset: Asset) -> str:
    """Gộp các trường đáng để tìm kiếm. Thứ tự cố định để hash ổn định."""
    phan = [
        asset.title,
        asset.description or "",
        " ".join(c.name for c in sorted(asset.categories, key=lambda c: c.id)),
        asset.format,
    ]
    return "\n".join(p.strip() for p in phan if p.strip())


def hash_van_ban(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def nhung(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in get_embedder().embed(texts)]
```

`sorted(...)` trong `van_ban_nguon` không phải làm màu: thứ tự category do SQLAlchemy trả về
không đảm bảo cố định, và thứ tự đổi thì hash đổi thì **mọi asset bị nhúng lại vô ích**. Cùng
loại lỗi với "dict không sắp xếp phá prompt cache" ở chương 22.

### Task cập nhật

```python
# src/ai/tasks.py
@celery_app.task(name="ai.embed_asset", max_retries=3, retry_backoff=True)
def embed_asset_task(asset_id: int) -> dict:
    with SessionLocal() as db:
        asset = db.get(Asset, asset_id)
        if asset is None:
            return {"status": "skipped"}

        text = van_ban_nguon(asset)
        h = hash_van_ban(text)

        if asset.embedding_hash == h and asset.embedding_model == MODEL_NAME:
            return {"status": "unchanged"}          # bất biến + tiết kiệm

        asset.embedding = nhung([text])[0]
        asset.embedding_hash = h
        asset.embedding_model = MODEL_NAME
        db.commit()
        return {"status": "embedded"}
```

Gọi nó ở ba chỗ: sau khi tạo asset, sau khi sửa title/description/categories, và trong một task
Beat quét những asset có `embedding IS NULL`.

Nhúng hàng loạt thì gom lô — model nhúng nhanh hơn nhiều khi nhận cả mẻ:

```python
@celery_app.task(name="ai.embed_backlog")
def embed_backlog(batch: int = 64) -> int:
    with SessionLocal() as db:
        assets = db.scalars(
            select(Asset).where(Asset.embedding.is_(None)).limit(batch)
        ).all()
        if not assets:
            return 0

        texts = [van_ban_nguon(a) for a in assets]
        for asset, vec, text in zip(assets, nhung(texts), texts, strict=True):
            asset.embedding = vec
            asset.embedding_hash = hash_van_ban(text)
            asset.embedding_model = MODEL_NAME
        db.commit()
        return len(assets)
```

`strict=True` trong `zip` là thói quen tốt: nếu ba danh sách lệch độ dài, nó **nổ** thay vì
âm thầm gán nhầm vector cho asset khác.

---

## 23.5 Truy vấn

```python
# src/assets/service.py
def tim_theo_ngu_nghia(
    db: Session, *, query: str, limit: int = 20, category_slug: str | None = None
) -> list[tuple[Asset, float]]:
    q_vec = nhung([query])[0]

    khoang_cach = Asset.embedding.cosine_distance(q_vec).label("distance")

    stmt = (
        select(Asset, khoang_cach)
        .where(Asset.is_published.is_(True), Asset.embedding.is_not(None))
        .order_by(khoang_cach)
        .limit(limit)
        .options(selectinload(Asset.categories))     # chương 6: tránh N+1
    )
    if category_slug:
        stmt = stmt.join(Asset.categories).where(Category.slug == category_slug)

    return [(asset, float(d)) for asset, d in db.execute(stmt).all()]
```

`cosine_distance` chạy từ 0 (giống hệt) tới 2 (ngược nhau). Muốn trả về "độ tương đồng" cho
client thì đổi dấu: `similarity = 1 - distance`.

pgvector còn có `l2_distance` (Euclid) và `max_inner_product`. **Phải dùng đúng loại khoảng
cách mà index được xây** — index ở mục 23.2 tạo với `vector_cosine_ops`, nên truy vấn phải dùng
`cosine_distance`. Dùng lệch thì Postgres **bỏ qua index** và quét toàn bảng: kết quả vẫn đúng,
tốc độ thì thảm hoạ, và không có cảnh báo nào.

### Bẫy 23.2 — Lọc + HNSW làm giảm số kết quả

HNSW là index **gần đúng**: nó duyệt một phần đồ thị rồi dừng. Khi có `WHERE` chặt (ví dụ chỉ
một category nhỏ), Postgres lấy top-N theo vector **rồi mới lọc** — và có thể còn lại rất ít
hoặc không còn gì, dù trong bảng vẫn có kết quả phù hợp.

Hai cách xử lý:

```sql
-- 1. Nới số ứng viên mà HNSW xét (mặc định 40)
SET hnsw.ef_search = 200;

-- 2. Với bộ lọc rất chặt, ép quét tuần tự còn nhanh hơn
SET LOCAL enable_indexscan = off;
```

```python
db.execute(text("SET LOCAL hnsw.ef_search = 200"))     # trong cùng transaction
```

Ranh giới: tập dữ liệu dưới vài chục nghìn dòng thì quét tuần tự đủ nhanh, đừng vội tối ưu.

---

## 23.6 Kết hợp hai kiểu tìm kiếm

Tìm ngữ nghĩa **kém hơn** tìm từ khoá ở đúng một việc quan trọng: khớp chính xác. Gõ "GLB
8k polygon" thì embedding cho ra thứ "na ná", còn `ILIKE` cho ra đúng cái cần.

Cách dùng trong thực tế là **gộp cả hai** rồi trộn thứ hạng bằng RRF (Reciprocal Rank Fusion):

```python
def tim_kiem_ket_hop(db: Session, *, query: str, limit: int = 20, k: int = 60) -> list[Asset]:
    ngu_nghia = [a.id for a, _ in tim_theo_ngu_nghia(db, query=query, limit=50)]

    tu_khoa = db.scalars(
        select(Asset.id)
        .where(Asset.is_published.is_(True))
        .where(
            func.unaccent(Asset.title).ilike(func.unaccent(f"%{query}%"))
            | func.unaccent(Asset.description).ilike(func.unaccent(f"%{query}%"))
        )
        .limit(50)
    ).all()

    diem: dict[int, float] = defaultdict(float)
    for hang, aid in enumerate(ngu_nghia, start=1):
        diem[aid] += 1 / (k + hang)
    for hang, aid in enumerate(tu_khoa, start=1):
        diem[aid] += 1 / (k + hang)

    top = sorted(diem, key=diem.get, reverse=True)[:limit]
    assets = db.scalars(
        select(Asset).where(Asset.id.in_(top)).options(selectinload(Asset.categories))
    ).all()
    return sorted(assets, key=lambda a: top.index(a.id))
```

RRF hay ở chỗ nó **không cần chuẩn hoá điểm** giữa hai hệ (khoảng cách cosine và điểm khớp chuỗi
không so sánh được với nhau) — nó chỉ dùng **thứ hạng**. Hằng số `k = 60` là giá trị mặc định
thông dụng, giảm ảnh hưởng của vài kết quả đầu.

**`unaccent`** là extension của Postgres, xử lý đúng vấn đề "gõ không dấu": `CREATE EXTENSION IF
NOT EXISTS unaccent` (thêm vào migration). Postgres **không có** cấu hình full-text search cho
tiếng Việt sẵn — `to_tsvector('vietnamese', ...)` sẽ lỗi. Dùng `simple` kèm `unaccent`, hoặc
dừng ở `ILIKE` như trên.

---

## 23.7 Đo chất lượng tìm kiếm

Tìm kiếm ngữ nghĩa **không có đúng/sai tuyệt đối**, nên phải đo bằng bộ mẫu:

```python
# tests/search_golden.py
GOLDEN = [
    ("xe hơi cổ điển", {"vintage-sedan", "classic-car-pack"}),
    ("nhà ở hiện đại",  {"modern-villa", "minimal-house"}),
    ("nhân vật hoạt hình", {"toon-boy", "cartoon-girl-rig"}),
]


def test_recall_at_5(db, seeded_assets):
    trung = 0
    for query, mong_doi in GOLDEN:
        top5 = {a.slug for a, _ in tim_theo_ngu_nghia(db, query=query, limit=5)}
        trung += len(top5 & mong_doi) / len(mong_doi)

    recall = trung / len(GOLDEN)
    assert recall >= 0.6, f"recall@5 = {recall:.2f}, tụt dưới ngưỡng"
```

Bộ 3 câu này là quá ít cho kết luận thật, nhưng nó làm được một việc quan trọng ngay: **bắt
được lúc chất lượng tụt** khi bạn đổi model nhúng hay sửa `van_ban_nguon`. Chương 24 mở rộng ý
này thành quy trình eval đầy đủ.

---

## 23.8 Kiểm chứng

```bash
# 1. Extension đã bật
docker compose exec pg_db psql -U voxel -d voxel -c "\dx"        # phải thấy vector, unaccent

# 2. Index HNSW tồn tại
docker compose exec pg_db psql -U voxel -d voxel -c "\d assets" | grep hnsw

# 3. Bao nhiêu asset đã có vector
docker compose exec pg_db psql -U voxel -d voxel -c \
  "select embedding_model, count(*) from assets group by embedding_model;"

# 4. Truy vấn CÓ dùng index không — dòng đầu phải là 'Index Scan using ix_assets_embedding_hnsw'
docker compose exec pg_db psql -U voxel -d voxel -c "
explain analyze select id, title from assets
where is_published order by embedding <=> (select embedding from assets where id = 1) limit 5;"

# 5. Thử tìm bằng từ đồng nghĩa — phép thử thật sự của cả chương
curl -s "http://127.0.0.1:8000/api/v1/assets/search?q=xe+h%C6%A1i+c%E1%BB%95+%C4%91i%E1%BB%83n" \
  | python -m json.tool

# 6. Gõ không dấu vẫn ra kết quả
curl -s "http://127.0.0.1:8000/api/v1/assets/search?q=cay+thong" | python -m json.tool
```

Bước 4 là bước duy nhất phân biệt "chạy đúng" với "chạy đúng và nhanh". `Seq Scan` xuất hiện ở
đó nghĩa là index không được dùng — thường vì dùng sai toán tử khoảng cách.

---

## 23.9 Bẫy còn lại

### Bẫy 23.1 — Đổi model nhúng làm hỏng toàn bộ dữ liệu cũ

Vector sinh từ model A **không so sánh được** với vector sinh từ model B. Không có lỗi nào báo:
truy vấn vẫn chạy, chỉ là kết quả thành vô nghĩa.

Cột `embedding_model` tồn tại để phát hiện chuyện đó. Quy trình đổi model:

1. Thêm cột `embedding_v2` với số chiều mới (nếu khác).
2. Nhúng lại toàn bộ bằng task nền, ghi vào cột mới.
3. Chuyển truy vấn sang cột mới khi đã phủ 100%.
4. Xoá cột cũ bằng một migration riêng.

Đừng ghi đè tại chỗ — trong lúc chạy dở, một nửa bảng dùng model này, nửa kia dùng model khác.

### Bẫy 23.3 — Nhúng văn bản rỗng

Asset chưa có mô tả cho ra vector của chuỗi rỗng, và **mọi asset rỗng đều giống hệt nhau** — nên
chúng luôn xuất hiện cùng nhau ở top kết quả cho những truy vấn lạ. Bỏ qua asset không đủ nội
dung:

```python
if len(text) < 20:
    return {"status": "qua-ngan"}
```

### Bẫy 23.4 — Nhúng trong request

Nạp model lần đầu mất vài giây và ngốn vài trăm MB. Làm việc đó trong endpoint nghĩa là request
đầu tiên sau khi khởi động chờ rất lâu. Nhúng **truy vấn** thì nhanh (một câu ngắn) nhưng vẫn
nên nạp sẵn model trong `lifespan` của tiến trình phục vụ tìm kiếm, hoặc để hẳn ở worker.

### Bẫy 23.5 — Index xây trước khi có dữ liệu

HNSW xây được trên bảng rỗng, nhưng chất lượng đồ thị tốt hơn khi xây sau khi đã nạp dữ liệu.
Với lần nhập liệu lớn đầu tiên: nhúng hết rồi mới `CREATE INDEX`. Với vận hành thường ngày thì
không cần bận tâm.

---

## 23.10 Tự kiểm

1. Vì sao `ILIKE` không tìm được "xe hơi" khi model tên "Vintage Sedan"?
2. Ba cột `embedding`, `embedding_model`, `embedding_hash` — mỗi cột giải quyết chuyện gì?
3. Điều gì xảy ra nếu index xây bằng `vector_cosine_ops` mà truy vấn dùng `l2_distance`?
4. Vì sao RRF không cần chuẩn hoá điểm giữa hai hệ tìm kiếm?
5. Đổi model nhúng mà không đổi cột thì hỏng thế nào, và vì sao không có lỗi nào báo?

→ [Chương 24: Eval cho tính năng LLM](24-eval-tinh-nang-llm.md)
