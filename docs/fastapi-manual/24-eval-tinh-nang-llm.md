# Chương 24 — Eval cho tính năng LLM

> **Mục tiêu:** trả lời được câu "sửa prompt xong thì tốt lên hay tệ đi?" bằng **số đo**, không
> bằng cảm giác sau khi thử ba ví dụ.

---

## 24.1 Vì sao pytest không đủ

Chương 13 dựng bộ test trên một giả định: **cùng input cho ra cùng output**. LLM phá vỡ giả
định đó.

```python
def test_sinh_mo_ta(client):
    r = suggest_metadata(client, asset=asset, thumbnail=thumb)
    assert r.title == "Cây thông low-poly"      # ❌ đỏ ngẫu nhiên
```

Test này hôm nay xanh, mai đỏ, và không có lỗi nào cả — model chỉ viết "Model cây thông tối
giản" thay vì "Cây thông low-poly". Cả hai đều đúng.

Phản xạ đầu tiên của người viết backend là ép model xác định:

```python
response = client.messages.create(..., temperature=0)     # ❌ LỖI 400
```

> **Tham số `temperature`, `top_p`, `top_k` đã bị gỡ bỏ** trên Claude Opus 5 (và Sonnet 5, Opus
> 4.7/4.8, Fable 5) — gửi lên là `400`. Mọi hướng dẫn eval viết trước 2026 đều mở đầu bằng "đặt
> temperature = 0"; lời khuyên đó **không còn áp dụng được**.

Nên không có đường tắt. Phải đổi cách nghĩ: **không kiểm tra output bằng nhau, mà kiểm tra
output có tính chất gì, và cho điểm chất lượng trên một bộ mẫu.**

---

## 24.2 Ba tầng, ba nhịp chạy

| Tầng | Có gọi LLM? | Kiểm tra gì | Chạy khi nào | Chi phí |
|---|---|---|---|---|
| **1. Đường ống** | Không (mock) | Schema, lỗi, retry, ghi chi phí, phân quyền | Mỗi commit | 0 |
| **2. Tính chất** | Có | Output *luôn* thoả ràng buộc, không phụ thuộc nội dung | Hằng đêm | Thấp |
| **3. Chất lượng** | Có | Điểm trên bộ mẫu vàng, so với mốc | Khi đổi prompt/model | Cao |

Sai lầm phổ biến nhất là gộp cả ba làm một rồi nhét vào CI: bộ test thành chậm, đắt, và **đỏ
ngẫu nhiên** — sau vài tuần cả nhóm bỏ qua kết quả CI.

### Tầng 1 — test đường ống, không gọi LLM

Phần lớn thứ có thể hỏng trong tính năng LLM **không nằm ở model**: quên xử lý `refusal`, quên
ghi `ai_calls`, cho phép user chưa xác minh email gọi, retry sai loại lỗi.

```python
# tests/test_ai_plumbing.py
class FakeClaude:
    """Đóng giả client — trả về đúng hình dạng response thật."""

    def __init__(self, parsed=None, exc=None, stop_reason="end_turn"):
        self._parsed, self._exc, self._stop = parsed, exc, stop_reason
        self.calls: list[dict] = []

    class _Messages:
        def __init__(self, outer): self._o = outer

        def parse(self, **kwargs):
            self._o.calls.append(kwargs)
            if self._o._exc:
                raise self._o._exc
            return SimpleNamespace(
                parsed_output=self._o._parsed,
                stop_reason=self._o._stop,
                stop_details=None,
                model="claude-opus-5",
                usage=SimpleNamespace(input_tokens=100, output_tokens=50,
                                      cache_read_input_tokens=0),
            )

    @property
    def messages(self): return self._Messages(self)


def test_ghi_nhat_ky_chi_phi(db, seller):
    fake = FakeClaude(parsed=SUGGESTION_MAU)
    asset = make_asset(db, owner=seller)

    suggest_and_log(db, fake, asset=asset, thumbnail=b"x")

    row = db.scalars(select(AiCall)).one()
    assert row.purpose == "suggest_metadata"
    assert row.input_tokens == 100


def test_khong_ghi_de_title_cua_nguoi_ban(db, seller):
    asset = make_asset(db, owner=seller, title="Tiêu đề người bán tự đặt")
    suggest_and_log(db, FakeClaude(parsed=SUGGESTION_MAU), asset=asset, thumbnail=b"x")

    db.refresh(asset)
    assert asset.title == "Tiêu đề người bán tự đặt"      # gợi ý nằm ở ai_suggestion
    assert asset.ai_suggestion is not None


def test_lo_i_tam_thoi_duoc_retry_loi_vinh_vien_thi_khong():
    assert anthropic.RateLimitError in suggest_metadata_task.autoretry_for
    assert anthropic.BadRequestError not in suggest_metadata_task.autoretry_for
```

Ba test này chạy trong mili-giây, không tốn tiền, và bắt được đúng những lỗi hay xảy ra nhất.
**Đây là tầng đáng đầu tư nhất**, dù nó không hề "đánh giá AI".

### Tầng 2 — tính chất bất biến

Kiểm tra thứ **luôn đúng** bất kể model viết gì:

```python
# tests/test_ai_properties.py
pytestmark = pytest.mark.llm          # đánh dấu để tách khỏi CI thường


@pytest.mark.parametrize("asset_slug", ["cay-thong", "xe-sedan", "nhan-vat-toon"])
def test_goi_y_luon_hop_le(db, asset_slug):
    asset = db.scalar(select(Asset).where(Asset.slug == asset_slug))
    s = suggest_metadata(get_claude(), asset=asset, thumbnail=load_thumb(asset))

    assert 3 <= len(s.title) <= 120
    assert s.description.strip()
    assert 1 <= len(s.tags) <= 8
    assert all(c in AssetCategory for c in s.categories)
    assert 0 <= s.confidence <= 1
    assert not any(tu in s.description.lower() for tu in TU_CAM)
```

Những assert này **không bao giờ đỏ ngẫu nhiên** — chúng chỉ đỏ khi có gì đó thật sự hỏng (đổi
schema, model bắt đầu trả lời tiếng Anh, prompt bị sửa hỏng).

```toml
# pyproject.toml
[tool.pytest.ini_options]
testpaths = ["tests"]
markers = ["llm: test gọi API thật, tốn tiền và chậm"]
addopts = "-m 'not llm'"          # mặc định BỎ QUA
```

```bash
uv run pytest                 # test thường, không gọi LLM
uv run pytest -m llm          # chạy có chủ đích
```

---

## 24.3 Bộ mẫu vàng

Tầng 3 cần một tập ví dụ có "đáp án". Ba nguyên tắc:

**1. Lấy từ dữ liệu thật, không tự bịa.** Tự nghĩ ví dụ thì bạn nghĩ ra đúng những ca mình đã
hình dung — mà lỗi nằm ở ca không hình dung được. Lấy 50 asset thật, ưu tiên những cái **kỳ
quặc**: mô tả rỗng, tên file tiếng Nhật, model 4 triệu polygon, ảnh thumbnail tối om.

**2. Phân tầng, đừng lấy ngẫu nhiên đều.** Bộ 50 mẫu toàn ca dễ cho điểm 95% và không nói gì.
Chia: 60% điển hình, 30% khó, 10% ca biên hỏng.

**3. Lưu trong repo, có phiên bản.** Nó là mã nguồn.

```jsonl
// tests/eval/golden_metadata.jsonl
{"id":"g001","tier":"dien-hinh","asset_slug":"cay-thong-low-poly","expect_categories":["kien-truc"],"expect_keywords":["cây","thông","low-poly"],"note":""}
{"id":"g014","tier":"kho","asset_slug":"untitled-final-v3","expect_categories":["nhan-vat"],"expect_keywords":["nhân vật"],"note":"tên file vô nghĩa, phải dựa hoàn toàn vào ảnh"}
{"id":"g031","tier":"bien","asset_slug":"empty-desc","expect_categories":[],"expect_keywords":[],"note":"không đủ dữ liệu — confidence PHẢI thấp"}
```

Mẫu `g031` là loại quan trọng nhất: nó kiểm tra model có **biết mình không biết** hay không.

---

## 24.4 Chấm điểm

Ba cách, dùng theo thứ tự — chỉ leo lên cách sau khi cách trước không diễn đạt được:

### Cách 1 — Kiểm tra xác định (rẻ, chắc chắn)

```python
def cham_xac_dinh(s: AssetSuggestion, mau: dict) -> dict[str, float]:
    mong_doi = set(mau["expect_categories"])
    thuc_te = {c.value for c in s.categories}
    diem_cat = len(mong_doi & thuc_te) / len(mong_doi) if mong_doi else float(not thuc_te)

    text = f"{s.title} {s.description}".lower()
    kw = mau["expect_keywords"]
    diem_kw = sum(k.lower() in text for k in kw) / len(kw) if kw else 1.0

    return {"category": diem_cat, "keyword": diem_kw}
```

**Luôn bắt đầu ở đây.** Một phần lớn thứ bạn quan tâm đo được bằng code thường, và code thường
thì rẻ, nhanh, không tự mâu thuẫn.

### Cách 2 — LLM chấm LLM

Dùng khi tiêu chí thật sự mờ: "mô tả có tự nhiên không", "có bịa thông tin không có trong ảnh
không".

```python
# src/ai/judge.py
class DiemCham(BaseModel):
    trung_thuc: int = Field(ge=1, le=5, description="1 = bịa nhiều, 5 = chỉ nói điều thấy được")
    tu_nhien: int = Field(ge=1, le=5, description="1 = như máy dịch, 5 = như người Việt viết")
    huu_ich: int = Field(ge=1, le=5, description="1 = chung chung, 5 = giúp người mua quyết định")
    ly_do: str = Field(max_length=400)


RUBRIC = """Bạn chấm chất lượng mô tả sản phẩm cho sàn model 3D.

Chấm ba tiêu chí, mỗi tiêu chí 1-5 theo đúng thang trong schema.
Chấm khắt khe: 5 là hiếm, 3 là chấp nhận được.
Chỉ dựa vào ẢNH và DỮ LIỆU KỸ THUẬT được cung cấp.
Nếu mô tả nêu chi tiết không kiểm chứng được từ ảnh, đó là bịa — hạ điểm trung thực."""


def cham_bang_llm(client, *, thumbnail: bytes, ky_thuat: str, mo_ta: str) -> DiemCham:
    return client.messages.parse(
        model="claude-opus-5",
        max_tokens=1024,
        system=RUBRIC,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/webp",
                                         "data": base64.standard_b64encode(thumbnail).decode()}},
            {"type": "text", "text": f"DỮ LIỆU KỸ THUẬT:\n{ky_thuat}\n\nMÔ TẢ CẦN CHẤM:\n{mo_ta}"},
        ]}],
        output_format=DiemCham,
    ).parsed_output
```

Bốn quy tắc để chấm bằng LLM không thành trò đùa:

| Quy tắc | Vì sao |
|---|---|
| **Rubric cụ thể, thang rõ** | "Chấm 1-5" mà không định nghĩa thì mọi thứ đều 4 |
| **Bắt giải thích (`ly_do`)** | Đọc vài chục lý do là cách duy nhất biết judge có hiểu việc không |
| **Buộc phân biệt** | "Chấm khắt khe, 5 là hiếm" — nếu không, phân bố dồn hết vào 4 |
| **Hiệu chỉnh với người** | Tự chấm tay 20 mẫu, so với judge. Lệch nhiều → sửa **rubric**, không sửa dữ liệu |

**Thiên vị cần biết:** model có xu hướng chấm cao cho văn bản do chính họ sinh ra
(*self-preference*), và bị ảnh hưởng bởi thứ tự khi so sánh hai đáp án (*position bias*). Khi so
A/B thì chạy cả hai chiều rồi lấy trung bình.

### Cách 3 — Người chấm

Đắt nhất, và vẫn là chuẩn cuối. Dùng để **hiệu chỉnh judge**, không dùng để chấm hàng nghìn mẫu.

---

## 24.5 Trình chạy eval

```python
# src/ai/eval/run.py
"""Chạy: uv run python -m src.ai.eval.run --limit 50"""


def chay_eval(mau: list[dict]) -> dict:
    ket_qua = []
    for m in mau:
        with SessionLocal() as db:
            asset = db.scalar(select(Asset).where(Asset.slug == m["asset_slug"]))
            thumb = get_storage().get_bytes(asset.thumbnail_key)

            t0 = time.perf_counter()
            s = suggest_metadata(get_claude(), asset=asset, thumbnail=thumb)
            latency = (time.perf_counter() - t0) * 1000

            diem = cham_xac_dinh(s, m)
            judge = cham_bang_llm(get_claude(), thumbnail=thumb,
                                  ky_thuat=van_ban_ky_thuat(asset), mo_ta=s.description)

            ket_qua.append({
                "id": m["id"], "tier": m["tier"], **diem,
                "trung_thuc": judge.trung_thuc, "tu_nhien": judge.tu_nhien,
                "huu_ich": judge.huu_ich, "latency_ms": round(latency),
                "confidence": s.confidence, "ly_do": judge.ly_do,
            })

    return tong_hop(ket_qua)
```

```
$ uv run python -m src.ai.eval.run

BỘ MẪU: 50 (30 điển hình / 15 khó / 5 biên)     MODEL: claude-opus-5  EFFORT: medium
prompt_hash: 7f3a2b91          chạy lúc: 2026-09-04 15:02

tiêu chí        điển hình    khó      biên     tổng     mốc      thay đổi
category            0.94    0.71     1.00     0.88     0.85       +0.03
keyword             0.81    0.58     1.00     0.75     0.79       -0.04  ⚠
trung thực (1-5)    4.4     3.9      4.8      4.3      4.2        +0.1
tự nhiên (1-5)      4.1     3.8      4.0      4.0      4.0         0.0
hữu ích (1-5)       3.9     3.1      3.4      3.7      3.5        +0.2

độ trễ p50/p95      2.1s / 4.8s          chi phí: $0.42       lỗi: 0/50
```

Ba thứ khiến bảng này dùng được:

**Tách theo tầng.** Cột "điển hình" 0,94 mà "khó" 0,71 — con số tổng 0,88 giấu mất điều đó. Cải
thiện phải nhắm vào cột "khó".

**So với mốc.** Lưu `tests/eval/baseline.json` trong repo và cập nhật có chủ ý. Không có mốc thì
không biết mình đang tiến hay lùi.

**Ghi `prompt_hash`, model, effort.** Băm của system prompt. Không có nó thì ba tháng sau bạn
nhìn số cũ mà không biết nó sinh ra từ prompt nào.

---

## 24.6 Đưa vào CI đúng cách

Eval **không** chạy mỗi commit: đắt, chậm, không xác định. Chạy khi có lý do:

```yaml
# .github/workflows/eval.yml
name: Eval LLM

on:
  workflow_dispatch:            # bấm tay
  schedule:
    - cron: "0 18 * * 1"        # 01:00 thứ Ba giờ VN
  pull_request:
    paths:                      # chỉ khi thứ ảnh hưởng tới chất lượng bị sửa
      - "src/ai/**"
      - "tests/eval/**"

jobs:
  eval:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v10
        with: {enable-cache: true, cache-dependency-glob: uv.lock}
      - run: uv sync --frozen --dev
      - name: Chạy eval
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
        run: uv run python -m src.ai.eval.run --compare-baseline --fail-under 0.80
      - uses: actions/upload-artifact@v4
        with: {name: ket-qua-eval, path: eval-results.json}
```

`paths:` là chi tiết quyết định: sửa `src/assets/router.py` không cần chạy eval; sửa
`src/ai/prompts.py` thì bắt buộc.

Ngưỡng `--fail-under` nên **so tương đối với mốc** (tụt quá 0,05 thì đỏ), không phải một con số
tuyệt đối — chất lượng tuyệt đối phụ thuộc bộ mẫu, còn *tụt so với hôm qua* thì luôn đáng báo.

Nhớ: PR từ fork **không** nhận được `secrets` (Bẫy 21.4), nên eval sẽ bỏ qua ở đó — đúng như
mong muốn.

---

## 24.7 Tín hiệu từ production quý hơn mọi bộ mẫu

Voxel có sẵn một tín hiệu vàng mà hầu hết dự án phải bịa ra: **người bán có bấm "dùng gợi ý
này" không, và họ sửa lại bao nhiêu.**

```python
class SuggestionFeedback(Base):
    __tablename__ = "suggestion_feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"))
    ai_call_id: Mapped[int] = mapped_column(ForeignKey("ai_calls.id"))
    action: Mapped[str] = mapped_column(String(20))       # accepted | edited | rejected
    edit_distance: Mapped[int | None] = mapped_column(default=None)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
```

```sql
-- Tỉ lệ chấp nhận theo tuần: thước đo thật của tính năng
select date_trunc('week', created_at) tuan,
       count(*) filter (where action = 'accepted')::float / count(*) ty_le_nhan,
       percentile_cont(0.5) within group (order by edit_distance) sua_trung_vi
from suggestion_feedback group by 1 order by 1;
```

Bộ mẫu vàng đo *thứ bạn nghĩ là quan trọng*. Tỉ lệ chấp nhận đo *thứ người dùng thấy là hữu
ích*. Khi hai chỉ số lệch nhau, **bộ mẫu sai**, không phải người dùng sai — sửa bộ mẫu cho khớp
thực tế.

---

## 24.8 Mutation testing cho chính bộ eval

Nguyên tắc chương 13 áp nguyên vào đây: **một bộ eval không thể tụt điểm thì vô dụng.**

Làm hỏng có chủ ý rồi chạy lại:

| Làm hỏng | Điểm phải tụt ở đâu |
|---|---|
| Xoá câu "Trả lời bằng tiếng Việt" khỏi system prompt | `tu_nhien` sập |
| Xoá "Chỉ mô tả những gì THẤY ĐƯỢC trong ảnh" | `trung_thuc` sập |
| Bỏ ảnh, chỉ gửi metadata | `category`, `trung_thuc` tụt |
| Đổi `effort` từ `medium` xuống `low` | Cột "khó" tụt trước tiên |
| Cắt ngắn mô tả còn 20 ký tự | `huu_ich` sập |

**Hàng nào không làm điểm tụt thì bộ eval đang không đo tiêu chí đó.** Đây là cách duy nhất
biết mấy con số kia có nghĩa gì.

Riêng dòng cuối bảng đáng làm ngay: nếu cắt mô tả còn 20 ký tự mà `huu_ich` vẫn 3,7 thì judge
của bạn đang chấm bừa, và mọi kết luận rút ra từ nó đều vô giá trị.

---

## 24.9 Kiểm chứng

```bash
# 1. Test thường không gọi LLM — phải nhanh và không tốn tiền
time uv run pytest -q

# 2. Test tính chất (gọi API thật)
uv run pytest -m llm -q

# 3. Chạy eval trên bộ nhỏ trước
uv run python -m src.ai.eval.run --limit 10

# 4. Kiểm chứng chính judge: chấm một mô tả CỐ TÌNH tệ
uv run python -c "
from src.ai.judge import cham_bang_llm
from src.ai.client import get_claude
d = cham_bang_llm(get_claude(), thumbnail=open('tests/eval/thumb.webp','rb').read(),
                  ky_thuat='glb, 842 polygon', mo_ta='Model 3D rất đẹp, mua ngay!')
print(d.trung_thuc, d.tu_nhien, d.huu_ich)
print(d.ly_do)
"
#    Mong đợi: huu_ich <= 2. Nếu judge cho 4 → rubric hỏng, sửa rubric.

# 5. Đối chiếu với thực tế
docker compose exec pg_db psql -U voxel -d voxel -c "
select action, count(*) from suggestion_feedback group by action;"
```

Bước 4 quan trọng hơn cả bước 3: **chấm điểm cho chính bộ chấm điểm** trước khi tin nó.

---

## 24.10 Bẫy

### Bẫy 24.1 — Tối ưu prompt cho vừa bộ mẫu

Chạy eval, sửa prompt, chạy lại, lặp 20 lần — bạn đã **học thuộc bộ mẫu**, đúng như overfitting.
Điểm lên nhưng chất lượng thật không đổi.

Cách phòng: giữ một **tập giữ lại** (10–20 mẫu) không bao giờ nhìn tới trong lúc chỉnh prompt,
chỉ chạy khi chốt. Điểm trên tập chính tăng mà tập giữ lại không tăng nghĩa là bạn đang tự lừa
mình.

### Bẫy 24.2 — Chỉ nhìn điểm trung bình

Trung bình 4,2 có thể là "toàn 4" hoặc "một nửa 5, một nửa 3,4". Hai tình huống đó cần hành
động khác hẳn nhau. Luôn xem phân bố và **đọc 5 mẫu tệ nhất** — chúng chỉ ra vấn đề nhanh hơn
mọi con số tổng hợp.

### Bẫy 24.3 — Judge cùng model, cùng prompt với thứ nó chấm

Tự chấm bài mình. Giảm thiểu: rubric của judge viết **độc lập** với prompt sinh nội dung, và
định kỳ đối chiếu với người. Dùng model khác cho judge cũng giúp — nhưng vẫn không thay được
việc hiệu chỉnh với người thật.

### Bẫy 24.4 — Bộ mẫu vàng lọt vào prompt

Nếu ví dụ trong system prompt trùng với mẫu trong bộ eval, điểm sẽ cao giả tạo. Giữ hai thứ
tách biệt và kiểm tra bằng script khi thêm mẫu mới.

### Bẫy 24.5 — Không ghi lại điều kiện chạy

Số 4,3 không có nghĩa gì nếu không kèm: model nào, effort bao nhiêu, prompt băm ra sao, bộ mẫu
phiên bản nào. Ghi đủ bốn thứ đó vào mỗi lần chạy — nếu không, so sánh giữa hai lần chạy là so
hai thứ khác nhau.

---

## 24.11 Tự kiểm

1. Vì sao `assert output == "..."` sai với LLM, và vì sao `temperature=0` **không** cứu được?
2. Ba tầng kiểm thử — tầng nào chạy mỗi commit, và vì sao chỉ tầng đó?
3. Bộ mẫu vàng nên phân tầng thế nào, và vì sao không lấy ngẫu nhiên đều?
4. Bốn quy tắc để LLM-as-judge không thành trò đùa?
5. Nêu hai đột biến mà nếu điểm eval **không** tụt thì bộ eval của bạn đang vô dụng.
6. Vì sao tỉ lệ "dùng gợi ý này" quý hơn điểm eval?

→ [Chương 25: OAuth2 scopes](25-oauth2-scopes.md)
