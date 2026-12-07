#!/usr/bin/env python3
"""Static blog builder.

Reads posts/*.md (YAML frontmatter + markdown) and writes:

    blog/<slug>.html   one page per post, same CSS and layout as the site
    blog/index.html    reverse-chronological list
    feed.xml           RSS 2.0

It also rewrites the "Writing" list in index.html, between the
<!-- RECENT-POSTS:START --> and <!-- RECENT-POSTS:END --> markers.

Usage:  python3 build.py [--drafts]

Dependencies: markdown, pyyaml, pygments  (see requirements.txt)
Math is pre-rendered with KaTeX via node if `npm install katex` has been run;
otherwise the KaTeX auto-render bundle is loaded on math pages only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import math
import re
import shutil
import subprocess
import sys
from email.utils import format_datetime
from pathlib import Path

import markdown
import yaml

# --------------------------------------------------------------------------
# Base URL for canonical links, social metadata, and RSS.
SITE_URL = "https://ishnbl.github.io/ishnbl"
SITE_TITLE = "Ishaan Bansal"
SITE_DESCRIPTION = "Notes on large language models — alignment, evaluation, post-training, and interpretability."
AUTHOR = "Ishaan Bansal"
LANG = "en"

# KaTeX stylesheet. The pre-rendered math still needs this for fonts and
# spacing. It's vendored at vendor/katex.min.css (plus vendor/fonts/*.woff2) so
# the site makes no external requests; delete that directory and the build
# falls back to the CDN automatically.
KATEX_VERSION = "0.16.22"
KATEX_CSS_CDN = f"https://cdn.jsdelivr.net/npm/katex@{KATEX_VERSION}/dist/katex.min.css"
KATEX_JS_CDN = f"https://cdn.jsdelivr.net/npm/katex@{KATEX_VERSION}/dist/katex.min.js"
KATEX_AUTORENDER_CDN = (
    f"https://cdn.jsdelivr.net/npm/katex@{KATEX_VERSION}/dist/contrib/auto-render.min.js"
)

WORDS_PER_MINUTE = 220

ROOT = Path(__file__).resolve().parent
POSTS_DIR = ROOT / "posts"
BLOG_DIR = ROOT / "blog"
INDEX_HTML = ROOT / "index.html"
FEED_XML = ROOT / "feed.xml"
VENDOR_KATEX_CSS = ROOT / "vendor" / "katex.min.css"

RECENT_ON_INDEX = 3


# --------------------------------------------------------------------------
# Math extraction
#
# python-markdown would happily mangle TeX (underscores become <em>, etc), so
# math is pulled out first and swapped back in after rendering. Code spans and
# fenced blocks are skipped, which keeps a literal `$5` in code untouched.
# --------------------------------------------------------------------------

MATH_TOKEN = "ZQMATHZQ{}ZQ"
MATH_TOKEN_RE = re.compile(r"ZQMATHZQ(\d+)ZQ")
FENCE_RE = re.compile(r"(?:```+|~~~+)")


def extract_math(text: str) -> tuple[str, list[dict]]:
    """Replace $...$ / $$...$$ with inert tokens. Returns (text, math items)."""
    out: list[str] = []
    math: list[dict] = []
    i, n = 0, len(text)

    while i < n:
        ch = text[i]

        # Fenced code block, at the start of a line.
        if ch in "`~" and (i == 0 or text[i - 1] == "\n"):
            fence = FENCE_RE.match(text, i)
            if fence:
                marker = fence.group(0)
                close = text.find("\n" + marker, fence.end())
                if close == -1:
                    stop = n
                else:
                    line_end = text.find("\n", close + 1)
                    stop = n if line_end == -1 else line_end
                out.append(text[i:stop])
                i = stop
                continue

        # Inline code span: copy verbatim, backtick run and all.
        if ch == "`":
            run = len(text) - len(text[i:].lstrip("`"))
            ticks = "`" * run
            close = text.find(ticks, i + run)
            if close != -1:
                out.append(text[i : close + run])
                i = close + run
                continue

        # Escaped dollar: \$ becomes a literal $. python-markdown doesn't count
        # $ among its escapable characters, so the backslash is dropped here.
        if ch == "\\" and i + 1 < n and text[i + 1] == "$":
            out.append("$")
            i += 2
            continue

        # Display math.
        if text.startswith("$$", i):
            close = text.find("$$", i + 2)
            if close != -1:
                math.append({"tex": text[i + 2 : close].strip(), "display": True})
                out.append(MATH_TOKEN.format(len(math) - 1))
                i = close + 2
                continue

        # Inline math: opening $ must be followed by non-space, closing $ must
        # be preceded by non-space and not be an escaped or doubled dollar.
        if ch == "$" and i + 1 < n and not text[i + 1].isspace():
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "\n" and text[j : j + 2] == "\n\n":
                    break  # never span a blank line
                if text[j] == "$" and not text[j - 1].isspace():
                    break
                j += 1
            if j < n and text[j] == "$":
                math.append({"tex": text[i + 1 : j].strip(), "display": False})
                out.append(MATH_TOKEN.format(len(math) - 1))
                i = j + 1
                continue

        out.append(ch)
        i += 1

    return "".join(out), math


def render_math(items: list[dict], source: str) -> tuple[list[str], bool]:
    """Pre-render math with node + KaTeX.

    Returns (html fragments, server_side). When node or the katex package is
    missing, returns escaped `$...$` text and False, so the caller can load the
    auto-render bundle on that page instead.
    """
    if not items:
        return [], True

    helper = ROOT / "katex-render.js"
    node = shutil.which("node")

    if node and helper.exists():
        try:
            proc = subprocess.run(
                [node, str(helper)],
                input=json.dumps(items),
                capture_output=True,
                text=True,
                cwd=ROOT,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as err:
            print(f"  ! katex: {err}", file=sys.stderr)
        else:
            if proc.returncode == 0:
                results = json.loads(proc.stdout)
                fragments = []
                for item, result in zip(items, results):
                    if result.get("ok"):
                        fragments.append(result["html"])
                    else:
                        print(
                            f"  ! {source}: KaTeX error in {item['tex']!r}: "
                            f"{result.get('error')}",
                            file=sys.stderr,
                        )
                        fragments.append(
                            f'<code class="math-error">{html.escape(item["tex"])}</code>'
                        )
                return fragments, True
            print(
                "  ! katex not pre-rendered (run `npm install katex` for zero-JS math)",
                file=sys.stderr,
            )

    # Fallback: hand the raw TeX to the browser bundle.
    fragments = []
    for item in items:
        delim = "$$" if item["display"] else "$"
        fragments.append(html.escape(f"{delim}{item['tex']}{delim}"))
    return fragments, False


# --------------------------------------------------------------------------
# Posts
# --------------------------------------------------------------------------

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
WORD_STRIP_RE = re.compile(r"```.*?```|`[^`]*`|ZQMATHZQ\d+ZQ|<[^>]+>", re.DOTALL)


def parse_post(path: Path) -> dict | None:
    raw = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(raw)
    if not match:
        print(f"  ! {path.name}: no YAML frontmatter, skipping", file=sys.stderr)
        return None

    meta = yaml.safe_load(match.group(1)) or {}
    body = raw[match.end() :]

    title = meta.get("title")
    date = meta.get("date")
    if not title or date is None:
        print(f"  ! {path.name}: needs both `title` and `date`, skipping", file=sys.stderr)
        return None

    if isinstance(date, dt.datetime):
        date = date.date()
    elif isinstance(date, str):
        date = dt.date.fromisoformat(date.strip())
    elif not isinstance(date, dt.date):
        print(f"  ! {path.name}: unreadable date {date!r}, skipping", file=sys.stderr)
        return None

    words = len(WORD_STRIP_RE.sub(" ", body).split())

    return {
        "path": path,
        "slug": re.sub(r"[^a-z0-9._-]+", "-", path.stem.lower()).strip("-"),
        "title": str(title),
        "date": date,
        "description": str(meta.get("description", "")).strip(),
        "draft": bool(meta.get("draft", False)),
        "body": body,
        "minutes": max(1, math.ceil(words / WORDS_PER_MINUTE)),
    }


def render_body(post: dict) -> tuple[str, bool, bool]:
    """Markdown -> HTML. Returns (html, has_math, math_needs_js)."""
    text, math_items = extract_math(post["body"])

    md = markdown.Markdown(
        extensions=["fenced_code", "codehilite", "footnotes", "tables", "attr_list",
                    "sane_lists", "smarty"],
        extension_configs={
            "codehilite": {"css_class": "highlight", "guess_lang": False, "linenums": False},
            "footnotes": {"BACKLINK_TEXT": "&#8617;"},
            "smarty": {"smart_dashes": True, "smart_quotes": True, "smart_ellipses": True},
        },
        output_format="html5",
    )
    body = md.convert(text)

    fragments, server_side = render_math(math_items, post["path"].name)
    if fragments:
        body = MATH_TOKEN_RE.sub(lambda m: fragments[int(m.group(1))], body)

    # Wide things scroll inside themselves and stay keyboard-reachable.
    body = body.replace("<table>", '<div class="table-wrap" tabindex="0" role="region" '
                                   'aria-label="Table"><table>')
    body = body.replace("</table>", "</table></div>")
    body = body.replace("<pre>", '<pre tabindex="0">')

    return body, bool(math_items), bool(math_items) and not server_side


# --------------------------------------------------------------------------
# Templates
# --------------------------------------------------------------------------

def katex_head(needs_js: bool) -> str:
    css = "../vendor/katex.min.css" if VENDOR_KATEX_CSS.exists() else KATEX_CSS_CDN
    tags = [f'<link rel="stylesheet" href="{css}">']
    if needs_js:
        tags += [
            f'<script defer src="{KATEX_JS_CDN}" crossorigin="anonymous"></script>',
            f'<script defer src="{KATEX_AUTORENDER_CDN}" crossorigin="anonymous"'
            ' onload="renderMathInElement(document.body,{delimiters:['
            '{left:\'$$\',right:\'$$\',display:true},'
            '{left:\'$\',right:\'$\',display:false}]})"></script>',
        ]
    return "\n".join(tags)


def meta_tags(*, title: str, description: str, url: str, kind: str,
              published: dt.date | None = None) -> str:
    t, d = html.escape(title, quote=True), html.escape(description, quote=True)
    tags = [
        f'<title>{html.escape(title)}</title>',
        f'<meta name="description" content="{d}">',
        f'<meta name="author" content="{html.escape(AUTHOR, quote=True)}">',
        f'<link rel="canonical" href="{url}">',
        "",
        f'<meta property="og:type" content="{kind}">',
        f'<meta property="og:title" content="{t}">',
        f'<meta property="og:description" content="{d}">',
        f'<meta property="og:url" content="{url}">',
        f'<meta property="og:site_name" content="{html.escape(SITE_TITLE, quote=True)}">',
        '<meta property="og:locale" content="en_US">',
    ]
    if published:
        tags.append(f'<meta property="article:published_time" content="{published.isoformat()}">')
        tags.append(f'<meta property="article:author" content="{html.escape(AUTHOR, quote=True)}">')
    tags += [
        "",
        '<meta name="twitter:card" content="summary">',
        f'<meta name="twitter:title" content="{t}">',
        f'<meta name="twitter:description" content="{d}">',
    ]
    return "\n".join(tags)


# The theme toggle, kept byte-for-byte in step with the copy in index.html.

THEME_HEAD = """
<script>
  /* Apply a saved theme before the first paint, so there's no flash of the
     wrong one. Without a saved choice the CSS follows the OS setting. */
  try {
    var saved = localStorage.getItem("theme");
    if (saved === "dark" || saved === "light") {
      document.documentElement.dataset.theme = saved;
    }
  } catch (e) {}
</script>
"""

THEME_SCRIPT = """<script>
  (function () {
    var root = document.documentElement;
    var button = document.getElementById("theme-toggle");
    var media = window.matchMedia("(prefers-color-scheme: dark)");

    function isDark() {
      return root.dataset.theme ? root.dataset.theme === "dark" : media.matches;
    }

    function sync() {
      var dark = isDark();
      button.textContent = dark ? "Light" : "Dark";
      button.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
    }

    button.hidden = false;
    sync();

    button.addEventListener("click", function () {
      root.dataset.theme = isDark() ? "light" : "dark";
      try { localStorage.setItem("theme", root.dataset.theme); } catch (e) {}
      sync();
    });

    /* Keep following the OS as long as the reader hasn't chosen for themselves. */
    media.addEventListener("change", function () {
      if (!root.dataset.theme) sync();
    });
  })();
</script>"""

TOC_SCRIPT = """<script>
  (function () {
    var links = Array.prototype.slice.call(
      document.querySelectorAll('.toc-list a[href^="#"]')
    );
    if (!links.length) return;

    var items = links
      .map(function (link) {
        var target = document.getElementById(link.getAttribute("href").slice(1));
        return target ? { link: link, target: target } : null;
      })
      .filter(Boolean);
    if (!items.length) return;

    function update() {
      var threshold = 110;
      var active = items[0];
      var bestTop = -Infinity;
      for (var i = 0; i < items.length; i++) {
        var top = items[i].target.getBoundingClientRect().top;
        if (top <= threshold && top > bestTop) {
          bestTop = top;
          active = items[i];
        }
      }
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) {
        var lastDocItem = items[0];
        var maxDocTop = -Infinity;
        for (var j = 0; j < items.length; j++) {
          var docTop = items[j].target.getBoundingClientRect().top;
          if (docTop > maxDocTop) {
            maxDocTop = docTop;
            lastDocItem = items[j];
          }
        }
        active = lastDocItem;
      }
      items.forEach(function (item) {
        item.link.classList.toggle("active", item === active);
      });
    }

    var ticking = false;
    window.addEventListener("scroll", function () {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(function () {
          update();
          ticking = false;
        });
      }
    }, { passive: true });
    window.addEventListener("hashchange", update);
    update();
  })();
</script>"""

PAGE = """<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">

{meta}

<link rel="alternate" type="application/rss+xml" title="{feed_title}" href="{feed_href}">
<link rel="stylesheet" href="{css}">
{extra_head}{theme_head}</head>

<body{body_attr}>
<a class="skip" href="#main">Skip to content</a>
<button id="theme-toggle" class="theme-toggle" type="button" hidden>Dark</button>

{content}

{theme_script}{extra_script}
</body>
</html>
"""


def long_date(date: dt.date) -> str:
    return f"{date.day} {date:%B %Y}"


def asset_href(rel: str, prefix: str = "") -> str:
    """Return an asset path with a short content hash to bust CDN/browser caches."""
    target = ROOT / rel
    if target.is_file():
        digest = hashlib.sha256(target.read_bytes()).hexdigest()[:8]
        return f"{prefix}{rel}?v={digest}"
    return f"{prefix}{rel}"


def write_page(
    path: Path,
    *,
    meta: str,
    extra_head: str,
    content: str,
    body_class: str = "",
    extra_script: str = "",
) -> None:
    path.write_text(
        PAGE.format(
            lang=LANG,
            meta=meta,
            feed_title=html.escape(f"{SITE_TITLE} — Writing", quote=True),
            feed_href="../feed.xml",
            css=asset_href("style.css", "../"),
            extra_head=(extra_head + "\n") if extra_head else "",
            theme_head=THEME_HEAD,
            body_attr=f' class="{body_class}"' if body_class else "",
            theme_script=THEME_SCRIPT,
            extra_script=("\n" + extra_script) if extra_script else "",
            content=content,
        ),
        encoding="utf-8",
    )


# Evidence is authored as sibling <section> elements, one per finding.
EVIDENCE_SECTION_RE = re.compile(
    r'^<section\b(?=[^>]*\sdata-finding=["\'](search|cache|usage|awareness)["\'])'
    r'[^>]*>.*?^</section>[ \t]*$',
    re.MULTILINE | re.DOTALL,
)
POSTTRAINBENCH_EVIDENCE = {
    "finding-search": ("search",),
    "finding-cache": ("cache",),
    "finding-awareness": ("usage", "awareness"),
}


def insert_posttrainbench_evidence(post: dict, body: str) -> str:
    evidence_path = post["path"].with_name("posttrainbench-evidence.html")
    if evidence_path.exists():
        evidence = evidence_path.read_text(encoding="utf-8")
        panels = {}
        for match in EVIDENCE_SECTION_RE.finditer(evidence):
            panels.setdefault(match[1], []).append(match[0])

        # Insert before the next article heading, preserving all HTML inside
        # each panel for the viewer and the native disclosures.
        sections = re.split(r'(?=^<h2\b)', body, flags=re.MULTILINE)
        for i, section in enumerate(sections):
            heading = re.match(r'<h2 id="([^"]+)"', section)
            if heading:
                findings = POSTTRAINBENCH_EVIDENCE.get(heading[1], ())
                fragments = [panel for finding in findings for panel in panels.get(finding, ())]
                if fragments:
                    sections[i] = section.rstrip() + "\n" + "\n".join(fragments) + "\n"
        body = "".join(sections)

    return body


ARTICLE_NAV_RE = re.compile(
    r'<nav\b[^>]*aria-label=["\']Article sections["\'][^>]*>\s*(<ul\b[^>]*>.*?</ul>)\s*</nav>\s*',
    re.DOTALL,
)
H2_HEADING_RE = re.compile(r'<h2\b[^>]*\bid="([^"]+)"[^>]*>(.*?)</h2>', re.DOTALL)


def extract_article_toc(body: str) -> tuple[str, str]:
    """Pull an explicit article-sections <nav> (or auto-build from <h2>s) for the left sidebar."""
    match = ARTICLE_NAV_RE.search(body)
    if match:
        ul_html = re.sub(r'^<ul\b[^>]*>', '<ul class="toc-list">', match.group(1), count=1)
        cleaned = body[: match.start()] + body[match.end() :]
        return cleaned.strip(), ul_html

    headings = H2_HEADING_RE.findall(body)
    if len(headings) >= 2:
        items = []
        for hid, raw_text in headings:
            label = html.escape(re.sub(r'<[^>]+>', '', raw_text).strip())
            items.append(f'    <li><a href="#{hid}">{label}</a></li>')
        return body, '<ul class="toc-list">\n' + "\n".join(items) + "\n  </ul>"

    return body, ""


def build_post(post: dict) -> None:
    body, has_math, needs_js = render_body(post)
    head = [katex_head(needs_js)] if has_math else []
    if post["slug"] == "posttrainbench":
        body = insert_posttrainbench_evidence(post, body)
        head.append(f'<script src="{asset_href("posttrainbench-viewer.js", "../")}" defer></script>')

    body, toc_list = extract_article_toc(body)

    url = f"{SITE_URL}/blog/{post['slug']}.html"
    description = post["description"] or SITE_DESCRIPTION

    header_html = f"""<header class="post-header">
  <h1>{html.escape(post['title'])}</h1>
  <p class="post-meta"><time datetime="{post['date'].isoformat()}">{long_date(post['date'])}</time> · {post['minutes']} min read</p>
</header>"""

    main_html = f"""<main id="main" class="post-body">
{body}
</main>"""

    nav_html = """<nav class="post-nav" aria-label="Post">
  <a href="index.html">&#8592; Back to writing</a>
</nav>"""

    if toc_list:
        content = f"""<div class="page-layout">
{header_html}

<aside class="toc-sidebar">
  <nav aria-label="Article sections">
    <div class="toc-header">Contents</div>
    {toc_list}
  </nav>
</aside>

{main_html}

{nav_html}
</div>"""
        body_class = "has-toc"
        extra_script = TOC_SCRIPT
    else:
        content = f"{header_html}\n\n{main_html}\n\n{nav_html}"
        body_class = ""
        extra_script = ""

    write_page(
        BLOG_DIR / f"{post['slug']}.html",
        meta=meta_tags(
            title=f"{post['title']} — {SITE_TITLE}",
            description=description,
            url=url,
            kind="article",
            published=post["date"],
        ),
        extra_head="\n".join(head),
        content=content,
        body_class=body_class,
        extra_script=extra_script,
    )


def post_list_items(posts: list[dict], href_prefix: str, level: int = 3) -> str:
    """One <li> per post. `level` keeps the heading order sane on each page."""
    items = []
    for post in posts:
        desc = f" — {html.escape(post['description'])}" if post["description"] else ""
        items.append(f"""      <li>
        <article class="post-item">
          <h{level}><a href="{href_prefix}{post['slug']}.html">{html.escape(post['title'])}</a></h{level}>
          <p><time class="date" datetime="{post['date'].isoformat()}">{long_date(post['date'])}</time>{desc}</p>
        </article>
      </li>""")
    return "\n".join(items)


def build_blog_index(posts: list[dict]) -> None:
    if posts:
        listing = f'  <ul class="list">\n{post_list_items(posts, "", level=2)}\n  </ul>'
    else:
        listing = "  <p>Nothing here yet.</p>"

    content = f"""<header class="site-header">
  <h1>Writing</h1>
  <p class="role">Notes and posts. <a href="../index.html">Back to Ishaan Bansal</a> · <a href="../feed.xml">RSS</a></p>
</header>

<main id="main">
{listing}
</main>"""

    write_page(
        BLOG_DIR / "index.html",
        meta=meta_tags(
            title=f"Writing — {SITE_TITLE}",
            description=SITE_DESCRIPTION,
            url=f"{SITE_URL}/blog/",
            kind="website",
        ),
        extra_head="",
        content=content,
    )


def build_feed(posts: list[dict]) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    items = []
    for post in posts:
        url = f"{SITE_URL}/blog/{post['slug']}.html"
        published = dt.datetime.combine(post["date"], dt.time(12, 0), dt.timezone.utc)
        items.append(f"""    <item>
      <title>{html.escape(post['title'])}</title>
      <link>{url}</link>
      <guid isPermaLink="true">{url}</guid>
      <pubDate>{format_datetime(published)}</pubDate>
      <description>{html.escape(post['description'] or post['title'])}</description>
    </item>""")

    FEED_XML.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{html.escape(SITE_TITLE)} — Writing</title>
    <link>{SITE_URL}/</link>
    <atom:link href="{SITE_URL}/feed.xml" rel="self" type="application/rss+xml"/>
    <description>{html.escape(SITE_DESCRIPTION)}</description>
    <language>{LANG}</language>
    <lastBuildDate>{format_datetime(now)}</lastBuildDate>
{chr(10).join(items)}
  </channel>
</rss>
""",
        encoding="utf-8",
    )


MARKER_RE = re.compile(
    r"(<!-- RECENT-POSTS:START -->\n).*?(\s*<!-- RECENT-POSTS:END -->)", re.DOTALL
)


def update_index(posts: list[dict]) -> None:
    """Refresh the Writing list on the front page, between the markers."""
    original = INDEX_HTML.read_text(encoding="utf-8")
    recent = posts[:RECENT_ON_INDEX]

    if recent:
        block = f'    <ul class="list">\n{post_list_items(recent, "blog/")}\n    </ul>'
    else:
        block = "    <p>Nothing here yet.</p>"

    updated, count = MARKER_RE.subn(lambda m: m.group(1) + block + m.group(2), original)
    if not count:
        print("  ! index.html: RECENT-POSTS markers not found, left alone", file=sys.stderr)
        return
    css_href = asset_href("style.css")
    updated = re.sub(
        r'(<link rel="stylesheet" href=")style\.css(?:\?v=[0-9a-f]+)?(">)',
        lambda m: f"{m.group(1)}{css_href}{m.group(2)}",
        updated,
        count=1,
    )
    if updated != original:
        INDEX_HTML.write_text(updated, encoding="utf-8")
        print("  index.html (Writing section & stylesheet version)")


# --------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Build the blog.")
    parser.add_argument("--drafts", action="store_true", help="include posts marked draft: true")
    args = parser.parse_args()

    if not POSTS_DIR.is_dir():
        print(f"No posts directory at {POSTS_DIR}", file=sys.stderr)
        return 1

    posts = []
    for path in sorted(POSTS_DIR.glob("*.md")):
        post = parse_post(path)
        if post is None:
            continue
        if post["draft"] and not args.drafts:
            print(f"  skipping draft: {path.name}")
            continue
        posts.append(post)

    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)

    slugs = {}
    for post in posts:
        if post["slug"] in slugs:
            print(f"  ! duplicate slug {post['slug']!r} from {post['path'].name} "
                  f"and {slugs[post['slug']]}", file=sys.stderr)
            return 1
        slugs[post["slug"]] = post["path"].name

    BLOG_DIR.mkdir(exist_ok=True)

    # Drop pages whose source post is gone or newly drafted.
    keep = {f"{p['slug']}.html" for p in posts} | {"index.html"}
    for stale in BLOG_DIR.glob("*.html"):
        if stale.name not in keep:
            stale.unlink()
            print(f"  removed stale blog/{stale.name}")

    for post in posts:
        build_post(post)
        print(f"  blog/{post['slug']}.html")

    build_blog_index(posts)
    print("  blog/index.html")

    build_feed(posts)
    print("  feed.xml")

    update_index(posts)

    print(f"Built {len(posts)} post{'' if len(posts) == 1 else 's'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
