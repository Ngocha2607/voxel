"""Dựng book.html (in PDF) + book-body.html (Artifact) từ docs/fastapi-manual/*.md."""

from __future__ import annotations

import html
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

from markdown_it import MarkdownIt
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

SRC = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent

ORDER = [
    "README.md",
    "01-bat-dau-voi-fastapi.md",
    "02-xay-rest-api.md",
    "03-middleware-exception-validation.md",
    "04-dependency-injection.md",
    "05-sqlalchemy-postgres.md",
    "06-quan-he-relations.md",
    "07-authentication.md",
    "08-migrations-seeding.md",
    "09-configuration.md",
    "10-openapi-swagger.md",
    "11-mongodb-beanie.md",
    "12-deploy.md",
    "13-testing.md",
    "14-websocket.md",
    "15-graphql-strawberry.md",
    "16-graphql-authentication.md",
    "17-graphql-nang-cao.md",
    "18-sqlmodel.md",
    "19-chay-nen-celery.md",
    "20-email-khoi-phuc-tai-khoan.md",
    "21-kiem-tra-kieu-va-ci.md",
    "22-tich-hop-llm.md",
    "23-tim-kiem-ngu-nghia-pgvector.md",
    "24-eval-tinh-nang-llm.md",
    "25-oauth2-scopes.md",
    "26-webhook-thanh-toan.md",
    "A-nestjs-sang-fastapi.md",
    "B-upload-file-minio.md",
    "C-tra-loi-theo-thong-bao.md",
    "D-tinh-nang-fastapi-con-lai.md",
]

PART_BEFORE = {
    "01-bat-dau-voi-fastapi.md": "Phần I · Nền tảng",
    "05-sqlalchemy-postgres.md": "Phần II · Cơ sở dữ liệu",
    "11-mongodb-beanie.md": "Phần III · Ngoài Postgres",
    "15-graphql-strawberry.md": "Phần IV · GraphQL & ORM khác",
    "19-chay-nen-celery.md": "Phần V · Hạ tầng & chất lượng",
    "22-tich-hop-llm.md": "Phần VI · AI",
    "25-oauth2-scopes.md": "Phần VII · Phân quyền & tích hợp ngoài",
    "A-nestjs-sang-fastapi.md": "Phụ lục",
}

FILE_ID = {name: "f-" + name[:-3].lower() for name in ORDER}

TITLE_OVERRIDE = {"README.md": ("Mở đầu", "Sổ tay FastAPI · bản Voxel")}

# anchor kiểu GitHub (#tiêu-đề-có-dấu) → id thật trong HTML
ANCHOR_MAP: dict[str, str] = {}


def github_anchor(text: str) -> str:
    t = text.strip().lower()
    t = re.sub(r"[^\w\s-]", "", t, flags=re.UNICODE)
    return re.sub(r"\s", "-", t)      # từng khoảng trắng → một gạch, đúng như GitHub


def strip_marks(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text.lower())
    nfd = nfd.replace("đ", "d")
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def render_code(code: str, lang: str) -> str:
    lang = (lang or "").strip().lower()
    alias = {"": "text", "sh": "bash", "shell": "bash", "console": "bash", "js": "javascript"}
    lang = alias.get(lang, lang)
    try:
        lexer = get_lexer_by_name(lang, stripnl=False)
    except ClassNotFound:
        lexer = get_lexer_by_name("text", stripnl=False)
    body = highlight(code, lexer, HtmlFormatter(nowrap=True))
    label = "" if lang == "text" else f'<span class="code-lang">{html.escape(lang)}</span>'
    return (
        f'<div class="code-block" data-lang="{html.escape(lang)}">{label}'
        f'<button class="copy" type="button" aria-label="Chép đoạn mã">chép</button>'
        f'<pre class="hl"><code>{body}</code></pre></div>'
    )


def build_md() -> MarkdownIt:
    md = MarkdownIt("js-default", {"typographer": False})
    md.enable(["table", "strikethrough"])

    def fence(self, tokens, idx, options, env):
        tok = tokens[idx]
        return render_code(tok.content, tok.info)

    md.add_render_rule("fence", fence)
    return md


HEAD_RE = re.compile(r"<(h[1-6])>(.*?)</\1>", re.S)
TRAP_RE = re.compile(r"^(Bẫy|Bẩy)\s")
CALLOUT_WORDS = {
    "cơ chế": "mech",
    "kiểm chứng": "check",
    "bẫy": "trap",
    "so với nestjs": "nest",
    "mục tiêu": "goal",
}


def slugify(text: str, used: set[str], prefix: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", strip_marks(re.sub(r"<[^>]+>", "", text))).strip("-")
    base = f"{prefix}-{base or 'muc'}"[:70]
    slug, n = base, 2
    while slug in used:
        slug, n = f"{base}-{n}", n + 1
    used.add(slug)
    return slug


def transform_chapter(body: str, prefix: str, used: set[str]) -> tuple[str, list[dict]]:
    """Thêm id cho heading, thu mục lục con, gắn class cho heading Bẫy."""
    toc: list[dict] = []

    def repl(m: re.Match) -> str:
        tag, inner = m.group(1), m.group(2)
        plain = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        hid = slugify(plain, used, prefix)
        cls = ""
        if tag in ("h3", "h4") and TRAP_RE.match(plain):
            cls = ' class="h-trap"'
        ANCHOR_MAP[github_anchor(plain)] = hid
        if tag == "h2":
            toc.append({"id": hid, "text": plain})
        return f'<{tag} id="{hid}"{cls}><a class="anchor" href="#{hid}">#</a>{inner}</{tag}>'

    body = HEAD_RE.sub(repl, body)
    return body, toc


PARA_STRONG_RE = re.compile(r"<p><strong>([^<]{1,40}?)\s*[:—–-]?\s*</strong>", re.S)


def mark_callouts(body: str) -> str:
    """Đoạn mở đầu bằng **Cơ chế** / **Kiểm chứng** / **Bẫy** → khối chú thích có sọc màu."""

    def repl(m: re.Match) -> str:
        label = m.group(1).strip().lower().rstrip(":")
        kind = CALLOUT_WORDS.get(label)
        if kind is None:
            for word, k in CALLOUT_WORDS.items():
                if label.startswith(word):
                    kind = k
                    break
        if not kind:
            return m.group(0)
        return f'<p class="callout c-{kind}"><strong>{html.escape(m.group(1).strip())}</strong>'

    return PARA_STRONG_RE.sub(repl, body)


def rewrite_links(body: str) -> str:
    for name, fid in FILE_ID.items():
        body = body.replace(f'href="{name}"', f'href="#{fid}"')
    body = body.replace('href="../../CLAUDE.md"', 'href="#f-readme"')
    body = body.replace('href="LEARNING.md"', 'href="#f-readme"')

    def fix_anchor(m: re.Match) -> str:
        target = ANCHOR_MAP.get(unquote(m.group(1)))
        return f'href="#{target}"' if target else m.group(0)

    return re.sub(r'href="#([^"]+)"', fix_anchor, body)


def split_title(h1: str) -> tuple[str, str]:
    plain = html.unescape(re.sub(r"<[^>]+>", "", h1)).strip()
    for sep in ("—", "–", " - "):
        if sep in plain:
            left, right = plain.split(sep, 1)
            return left.strip(), right.strip()
    return "", plain


def main() -> None:
    md = build_md()
    used_ids: set[str] = set()
    chapters: list[dict] = []

    for idx, name in enumerate(ORDER):
        raw = (SRC / name).read_text(encoding="utf-8")
        rendered = md.render(raw)

        h1 = re.search(r"<h1>(.*?)</h1>", rendered, re.S)
        eyebrow, title = split_title(h1.group(1) if h1 else name)
        if h1:
            rendered = rendered.replace(h1.group(0), "", 1)
        if name in TITLE_OVERRIDE:
            eyebrow, title = TITLE_OVERRIDE[name]

        prefix = FILE_ID[name]
        body, sub = transform_chapter(rendered, prefix, used_ids)
        body = mark_callouts(rewrite_links(body))

        chapters.append(
            {
                "id": prefix,
                "file": name,
                "eyebrow": eyebrow,
                "title": title,
                "num": "" if idx == 0 else (name[0] if name[0].isalpha() else name[:2]),
                "body": body,
                "sub": sub,
                "part": PART_BEFORE.get(name),
            }
        )

    nav = []
    for ch in chapters:
        if ch["part"]:
            nav.append(f'<li class="nav-part">{html.escape(ch["part"])}</li>')
        subs = "".join(
            f'<li><a href="#{s["id"]}">{html.escape(s["text"])}</a></li>' for s in ch["sub"]
        )
        nav.append(
            f'<li class="nav-item" data-search="{html.escape(strip_marks(ch["title"] + " " + " ".join(s["text"] for s in ch["sub"])))}">'
            f'<a class="nav-link" href="#{ch["id"]}">'
            f'<span class="nav-num">{html.escape(ch["num"])}</span>'
            f'<span class="nav-title">{html.escape(ch["title"])}</span></a>'
            f'<ul class="nav-sub">{subs}</ul></li>'
        )
    nav_html = "\n".join(nav)

    arts = []
    for ch in chapters:
        eyebrow = (
            f'<p class="ch-eyebrow">{html.escape(ch["eyebrow"])}</p>' if ch["eyebrow"] else ""
        )
        arts.append(
            f'<article class="chapter" id="{ch["id"]}">'
            f'<header class="ch-head">{eyebrow}'
            f'<h1 class="ch-title">{html.escape(ch["title"])}</h1></header>'
            f'{ch["body"]}</article>'
        )
    articles_html = "\n".join(arts)

    css = (OUT / "book.css").read_text(encoding="utf-8")
    js = (OUT / "book.js").read_text(encoding="utf-8")

    fonts = (
        '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
        "family=Be+Vietnam+Pro:wght@400;500;600;700&"
        "family=Source+Serif+4:opsz,wght@8..60,400;8..60,600;8..60,700&"
        'family=JetBrains+Mono:wght@400;500;700&display=swap">'
    )

    shell = f"""<title>Sổ tay FastAPI Voxel</title>
{fonts}
<style>
{css}
</style>
<div class="app">
  <aside class="rail" id="rail">
    <div class="rail-head">
      <svg class="mark" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M12 2 22 7.5v9L12 22 2 16.5v-9L12 2Z"/>
        <path d="M2 7.5 12 13l10-5.5M12 13v9"/>
      </svg>
      <div>
        <p class="rail-kicker">Sổ tay</p>
        <p class="rail-name">FastAPI · Voxel</p>
      </div>
    </div>
    <input class="filter" id="filter" type="search" placeholder="Lọc chương…" aria-label="Lọc chương">
    <nav class="nav"><ul>{nav_html}</ul></nav>
    <p class="rail-foot">26 chương · 4 phụ lục · biên soạn 04/09/2026</p>
  </aside>
  <main class="main">
    <button class="rail-toggle" id="railToggle" type="button" aria-label="Mở mục lục">Mục lục</button>
    {articles_html}
    <footer class="book-foot">
      <p>Sổ tay FastAPI · bản Voxel — dựng theo cấu trúc <em>Nest.js Course Manual</em>, viết lại toàn bộ cho Python/FastAPI.</p>
      <p class="muted">Phiên bản thư viện tra từ PyPI ngày 04/09/2026.</p>
    </footer>
  </main>
</div>
<script>
{js}
</script>"""

    (OUT / "book-body.html").write_text(shell, encoding="utf-8")

    full = (
        "<!doctype html>\n<html lang='vi'>\n<head>\n<meta charset='utf-8'>\n"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>\n"
        + shell.replace("<title>", "<title>", 1)
        + "\n</body>\n</html>"
    )
    full = full.replace("</style>\n<div class=\"app\">", "</style>\n</head>\n<body>\n<div class=\"app\">", 1)
    (OUT / "book.html").write_text(full, encoding="utf-8")

    words = sum(len(re.sub(r"<[^>]+>", " ", ch["body"]).split()) for ch in chapters)
    print(f"chương: {len(chapters)}  từ: {words}  body: {len(shell)//1024}KB")


if __name__ == "__main__":
    main()
