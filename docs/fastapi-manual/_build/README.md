# Dựng lại bản web / PDF

Sửa file `.md` ở thư mục cha xong thì chạy lại hai lệnh dưới đây.

## 1. Markdown → HTML

```bash
uv run --no-project --with markdown-it-py --with pygments python docs/fastapi-manual/_build/build_book.py
```

Sinh ra hai file trong `_build/`:

| File | Dùng để |
|---|---|
| `book.html` | tài liệu HTML đầy đủ — mở bằng trình duyệt, hoặc in ra PDF |
| `book-body.html` | phần thân không có `<html>/<head>/<body>` — dùng khi publish Artifact |

## 2. HTML → PDF

Không cần cài LaTeX hay pandoc; dùng luôn Chrome/Edge có sẵn:

```bash
"/c/Program Files/Google/Chrome/Application/chrome.exe" \
  --headless=new --disable-gpu --no-pdf-header-footer \
  --virtual-time-budget=90000 \
  --print-to-pdf="docs/fastapi-manual/So-tay-FastAPI-Voxel.pdf" \
  "file:///C:/duong/dan/tuyet/doi/docs/fastapi-manual/_build/book.html"
```

`--print-to-pdf` áp khối `@media print` trong `book.css`: ẩn thanh mục lục, mỗi chương sang
trang mới, đổi sang bảng màu in.

## Ba file nguồn

| File | Nội dung |
|---|---|
| `build_book.py` | Ghép 21 file `.md` theo thứ tự trong `ORDER`, sinh mục lục, đánh id heading, tô màu code bằng Pygments |
| `book.css` | Toàn bộ giao diện: token màu sáng/tối, kiểu chữ, bố cục hai cột, khối `@media print` |
| `book.js` | Mục lục cuộn theo nội dung đang đọc, ô lọc chương, nút chép mã |

Thêm chương mới: tạo file `.md`, thêm tên file vào `ORDER` trong `build_book.py`. Muốn chèn
tiêu đề nhóm phía trên chương đó thì thêm vào `PART_BEFORE`.
