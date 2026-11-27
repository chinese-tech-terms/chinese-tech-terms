#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 terms/*.md 生成可检索的单文件术语表。

用法:
    python tools/build_ebook.py

输入:
    terms/<序号>-<名称>.md      本社区提出的术语卡
    collected/<序号>-<名称>.md  既有译名的收集与对照

输出:
    dist/推荐术语表.html / .mhtml
    dist/既有译名对照表.html / .mhtml

仅使用 Python 标准库。
"""

# Copyright (C) 2026 中文技术术语工坊 contributors
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

import base64
import datetime
import html
import os
import re
import sys
from email.utils import formatdate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TERMS_DIR = os.path.join(ROOT, "terms")
COLLECTED_DIR = os.path.join(ROOT, "collected")
DIST_DIR = os.path.join(ROOT, "dist")

STATUS_CLASS = {"提议": "draft", "试用": "trial", "推荐": "rec", "稳定": "stable"}
STATUS_RANK = {"提议": 0, "试用": 1, "推荐": 2, "稳定": 3}
READABILITY_LABEL = {
    "A": "A · 望文知义",
    "B": "B · 需一次解释",
    "C": "C · 专名 / 豁免",
}


# ---------- 源文件解析 ----------

def read_front_matter(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    block = text[3:end].strip("\n")
    body = text[end + 4:].lstrip("\n")
    meta = {}
    key = None
    for raw in block.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("#"):
            continue
        stripped = line.lstrip()
        if stripped.startswith("- ") and key:
            if not isinstance(meta.get(key), list):
                meta[key] = [meta[key]] if meta.get(key) else []
            meta[key].append(stripped[2:].strip())
            continue
        m = re.match(r"^([^:：]+)[:：]\s*(.*)$", line)
        if m:
            key = m.group(1).strip()
            meta[key] = m.group(2).strip()
        elif key and isinstance(meta.get(key), str):
            meta[key] = (meta[key] + " " + stripped).strip()
    return meta, body


def to_text(value):
    if isinstance(value, list):
        return " / ".join(str(v) for v in value)
    return str(value or "")


# ---------- Markdown 渲染（受支持子集） ----------

def render_inline(text):
    text = html.escape(text, quote=False)
    stash = []

    def keep_code(m):
        stash.append(m.group(1))
        return "\x00%d\x00" % (len(stash) - 1)

    text = re.sub(r"`([^`]+)`", keep_code, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*\n]+)\*", r"<em>\1</em>", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', text)
    return re.sub(r"\x00(\d+)\x00", lambda m: "<code>%s</code>" % stash[int(m.group(1))], text)


def split_row(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def render_table(header, rows):
    th = "".join("<th>%s</th>" % render_inline(c) for c in header)
    body = []
    for row in rows:
        cells = row + [""] * (len(header) - len(row))
        body.append("<tr>%s</tr>" % "".join("<td>%s</td>" % render_inline(c) for c in cells[: len(header)]))
    return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (th, "".join(body))


def is_block_start(line):
    s = line.strip()
    if s.startswith(("#", "```", ">", "|")):
        return True
    if re.match(r"^(-{3,}|_{3,}|={3,})$", s):
        return True
    return bool(re.match(r"^[-*+]\s+", s) or re.match(r"^\d+[.)]\s+", s))


def collect_list(lines, i, pattern):
    items = []
    while i < len(lines):
        m = pattern.match(lines[i])
        if not m:
            break
        items.append(lines[i][m.end():].strip())
        i += 1
    return items, i


def render_markdown(body):
    lines = body.splitlines()
    out = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        if line.strip().startswith("```"):
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>%s</code></pre>" % html.escape("\n".join(buf)))
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            level = min(max(len(m.group(1)) + 2, 3), 6)
            out.append("<h%d>%s</h%d>" % (level, render_inline(m.group(2)), level))
            i += 1
            continue

        if re.match(r"^\s*(-{3,}|_{3,}|={3,})\s*$", line):
            out.append("<hr>")
            i += 1
            continue

        if "|" in line and i + 1 < n and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            header = split_row(line)
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(split_row(lines[i]))
                i += 1
            out.append(render_table(header, rows))
            continue

        if line.lstrip().startswith(">"):
            buf = []
            while i < n and lines[i].lstrip().startswith(">"):
                buf.append(lines[i].lstrip()[1:].lstrip())
                i += 1
            out.append("<blockquote>%s</blockquote>" % render_markdown("\n".join(buf)))
            continue

        if re.match(r"^\s*[-*+]\s+", line):
            items, i = collect_list(lines, i, re.compile(r"^\s*[-*+]\s+"))
            out.append("<ul>%s</ul>" % "".join("<li>%s</li>" % render_inline(x) for x in items))
            continue

        if re.match(r"^\s*\d+[.)]\s+", line):
            items, i = collect_list(lines, i, re.compile(r"^\s*\d+[.)]\s+"))
            out.append("<ol>%s</ol>" % "".join("<li>%s</li>" % render_inline(x) for x in items))
            continue

        buf = [line.strip()]
        i += 1
        while i < n and lines[i].strip() and not is_block_start(lines[i]):
            buf.append(lines[i].strip())
            i += 1
        out.append("<p>%s</p>" % render_inline(" ".join(buf)))

    return "\n".join(out)


# ---------- 词条装载 ----------

def load_terms(directory, default_kind="新拟"):
    terms = []
    if not os.path.isdir(directory):
        return terms
    for name in sorted(os.listdir(directory)):
        if not name.lower().endswith(".md"):
            continue
        meta, body = read_front_matter(os.path.join(directory, name))
        if not meta:
            print("跳过（缺少元数据）: %s" % name, file=sys.stderr)
            continue
        terms.append({
            "id": to_text(meta.get("序号")) or os.path.splitext(name)[0],
            "en": to_text(meta.get("英文原词")),
            "zh": to_text(meta.get("建议术语")),
            "status": to_text(meta.get("状态")) or "提议",
            "kind": to_text(meta.get("类型")) or default_kind,
            "provenance": to_text(meta.get("权威出处")),
            "domain": to_text(meta.get("领域")) or "未分类",
            "readability": to_text(meta.get("可读性")).upper()[:1],
            "definition": to_text(meta.get("术语定义")),
            "first_use": to_text(meta.get("首次使用")),
            "reason": to_text(meta.get("推荐原因")),
            "existing": to_text(meta.get("现有译法")),
            "updated": to_text(meta.get("更新日期")),
            "proposer": to_text(meta.get("提案人")),
            "maintainers": to_text(meta.get("维护者")),
            "issue": to_text(meta.get("评审议题")),
            "body_html": render_markdown(body),
        })
    terms.sort(key=lambda t: (t["domain"], STATUS_RANK.get(t["status"], 9), t["id"]))
    return terms


# ---------- 页面 ----------

CSS = """
:root{--ink:#1f2328;--muted:#5b6573;--line:#d8dee6;--bg:#fbfaf7;--accent:#8b3a2e}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);
 font-family:"Source Han Serif SC","Noto Serif CJK SC","Songti SC",Georgia,serif;
 line-height:1.75;font-size:16px}
.cover{max-width:920px;margin:0 auto;padding:56px 24px 24px;border-bottom:1px solid var(--line)}
.cover h1{margin:0 0 6px;font-size:30px;letter-spacing:.02em}
.cover .sub{margin:0;color:var(--muted);font-family:Georgia,serif;font-size:13px}
.cover .meta{margin:14px 0 20px;color:var(--muted);font-size:13px}
.search{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.search input{flex:1;min-width:240px;padding:10px 14px;border:1px solid var(--line);
 border-radius:6px;background:#fff;font-size:15px;font-family:inherit}
.search input:focus{outline:2px solid rgba(139,58,46,.25);border-color:var(--accent)}
#hits{color:var(--muted);font-size:13px;white-space:nowrap}
main{max-width:920px;margin:0 auto;padding:8px 24px 72px}
h2{font-size:21px;margin:36px 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
table{width:100%;border-collapse:collapse;font-size:14px;font-family:inherit}
th,td{padding:9px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
thead th{background:#f3f0ea;font-weight:600;color:var(--muted);white-space:nowrap}
tbody tr:hover{background:#f6f3ec}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;white-space:nowrap}
.badge.draft{background:#eceff3;color:#5b6573}
.badge.trial{background:#fdf1d8;color:#8a5b00}
.badge.rec{background:#e3f0e6;color:#1f6b3a}
.badge.stable{background:#e6ecf7;color:#274b8a}
.chip{display:inline-block;padding:1px 8px;border:1px solid var(--line);border-radius:10px;
 font-size:12px;color:var(--muted);white-space:nowrap}
.hint{color:var(--muted);font-size:13px}
section.term{margin:44px 0 0;padding-top:26px;border-top:2px solid #2f3542}
.term-head h2{border:0;margin:0 0 8px;font-size:24px}
.term-head .en{font-family:Georgia,serif;font-size:15px;color:var(--muted);font-weight:400;margin-left:8px}
.badges{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}
.definition{font-size:17px;background:#f6f3ec;border-left:4px solid var(--accent);
 padding:12px 16px;margin:0 0 16px}
dl.meta{display:grid;grid-template-columns:110px 1fr;gap:4px 16px;margin:0 0 18px;font-size:14px}
dl.meta dt{color:var(--muted)}
dl.meta dd{margin:0}
.body h3{font-size:17px;margin:20px 0 8px}
.body ul,.body ol{margin:8px 0 12px;padding-left:24px}
.body blockquote{margin:12px 0;padding:8px 16px;border-left:3px solid var(--line);color:var(--muted)}
.body pre{background:#2f3542;color:#f5f5f5;padding:14px;border-radius:6px;overflow:auto;font-size:13px}
.body code{background:#f0ece4;padding:1px 5px;border-radius:4px;font-size:13px}
.body pre code{background:none;padding:0}
.back{margin:18px 0 0;font-size:13px}
footer{max-width:920px;margin:0 auto;padding:24px;color:var(--muted);font-size:12px;
 border-top:1px solid var(--line)}
@media print{
 body{background:#fff}
 .cover .search{display:none}
 section.term{page-break-before:always;border-top:0}
 a{color:inherit;text-decoration:none}
}
"""

JS = """
(function () {
  var q = document.getElementById('q');
  var hits = document.getElementById('hits');
  var rows = Array.prototype.slice.call(document.querySelectorAll('#index-table tbody tr'));
  var secs = Array.prototype.slice.call(document.querySelectorAll('section.term'));
  function apply() {
    var v = q.value.trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (tr) {
      var hit = !v || tr.textContent.toLowerCase().indexOf(v) >= 0;
      tr.style.display = hit ? '' : 'none';
      if (hit) shown++;
    });
    secs.forEach(function (s) {
      var hit = !v || s.textContent.toLowerCase().indexOf(v) >= 0;
      s.style.display = hit ? '' : 'none';
    });
    hits.textContent = v ? ('匹配 ' + shown + ' / ' + rows.length + ' 条') : ('共 ' + rows.length + ' 条');
  }
  q.addEventListener('input', apply);
  apply();
})();
"""

PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>__CSS__</style>
</head>
<body>
<header class="cover">
  <h1>__TITLE__</h1>
  <p class="sub">__SUB__</p>
  <p class="meta">生成时间：__DATE__ · 共 __COUNT__ 条</p>
  <div class="search">
    <input id="q" type="search" placeholder="输入术语、英文原词或领域进行检索…" autocomplete="off">
    <span id="hits"></span>
  </div>
</header>
<main>
<section id="index">
  <h2>__INDEX_TITLE__</h2>
  <table id="index-table">
    <thead><tr>__INDEX_HEAD__</tr></thead>
    <tbody>
__ROWS__
    </tbody>
  </table>
  <p class="hint">提示：Ctrl+F 可全文检索；点击术语名跳转到详情。</p>
</section>
__SECTIONS__
</main>
<footer><p>__FOOTER__</p></footer>
<script>__JS__</script>
</body>
</html>
"""


def escape(value):
    return html.escape(str(value), quote=True)


def build_index_rows(terms, show_id):
    rows = []
    for t in terms:
        cls = STATUS_CLASS.get(t["status"], "draft")
        readability = READABILITY_LABEL.get(t["readability"], t["readability"])
        cells = ['<td><a href="#%s">%s</a></td>' % (escape(t["id"]), escape(t["zh"]))]
        if show_id:
            cells.insert(0, '<td><a href="#%s">%s</a></td>' % (escape(t["id"]), escape(t["id"])))
        cells.extend([
            '<td>%s</td>' % escape(t["en"]),
            '<td>%s</td>' % escape(t["kind"]),
            '<td><span class="badge %s">%s</span></td>' % (cls, escape(t["status"])),
            '<td>%s</td>' % escape(readability),
            '<td>%s</td>' % escape(t["domain"]),
        ])
        rows.append('<tr data-id="%s">%s</tr>' % (escape(t["id"]), "".join(cells)))
    return "\n".join("    " + r for r in rows)


def meta_row(label, value):
    if not value:
        return ""
    return "<dt>%s</dt><dd>%s</dd>" % (escape(label), escape(value))


def build_section(t):
    cls = STATUS_CLASS.get(t["status"], "draft")
    chips = ['<span class="badge %s">%s</span>' % (cls, escape(t["status"]))]
    if t["kind"] and t["kind"] != "新拟":
        chips.append('<span class="chip">%s</span>' % escape(t["kind"]))
    if t["readability"]:
        chips.append('<span class="chip">%s</span>' % escape(READABILITY_LABEL.get(t["readability"], t["readability"])))
    if t["domain"]:
        chips.append('<span class="chip">%s</span>' % escape(t["domain"]))
    meta = "".join([
        meta_row("英文原词", t["en"]),
        meta_row("现有译法", t["existing"]),
        meta_row("权威出处", t["provenance"]),
        meta_row("首次使用", t["first_use"]),
        meta_row("推荐原因", t["reason"]),
        meta_row("更新日期", t["updated"]),
        meta_row("提案人", t["proposer"]),
        meta_row("维护者", t["maintainers"]),
        meta_row("评审议题", t["issue"]),
    ])
    definition = '<p class="definition">%s</p>' % render_inline(t["definition"]) if t["definition"] else ""
    return (
        '<section class="term" id="%s">\n'
        '  <div class="term-head"><h2>%s<span class="en">%s</span></h2></div>\n'
        '  <div class="badges">%s</div>\n'
        "  %s\n"
        '  <dl class="meta">%s</dl>\n'
        '  <div class="body">%s</div>\n'
        '  <p class="back"><a href="#index">↑ 返回索引</a></p>\n'
        "</section>"
        % (escape(t["id"]), escape(t["zh"]), escape(t["en"]),
           "".join(chips), definition, meta, t["body_html"])
    )


def build_html(terms, generated_at, title, subtitle, index_title, footer, show_id):
    head = ""
    if show_id:
        head += "<th>序号</th>"
    head += "<th>术语</th><th>英文原词</th><th>类型</th><th>状态</th><th>可读性</th><th>领域</th>"
    page = PAGE
    page = page.replace("__INDEX_HEAD__", head)
    page = page.replace("__TITLE__", escape(title))
    page = page.replace("__SUB__", escape(subtitle))
    page = page.replace("__INDEX_TITLE__", escape(index_title))
    page = page.replace("__FOOTER__", escape(footer))
    page = page.replace("__CSS__", CSS)
    page = page.replace("__JS__", JS)
    page = page.replace("__DATE__", escape(generated_at))
    page = page.replace("__COUNT__", str(len(terms)))
    page = page.replace("__ROWS__", build_index_rows(terms, show_id))
    page = page.replace("__SECTIONS__", "\n".join(build_section(t) for t in terms))
    return page


# ---------- MHTML 封装 ----------

LANDING = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>中文技术术语工坊</title>
<style>
:root{--ink:#1f2328;--muted:#5b6573;--line:#d8dee6;--bg:#fbfaf7;--accent:#8b3a2e}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);line-height:1.75;
 font-family:"Source Han Serif SC","Noto Serif CJK SC","Songti SC",Georgia,serif}
.wrap{max-width:760px;margin:0 auto;padding:72px 24px}
h1{font-size:30px;margin:0 0 8px}
.sub{color:var(--muted);font-family:Georgia,serif;font-size:13px;margin:0 0 40px}
ul{list-style:none;padding:0;margin:0}
li{border-top:1px solid var(--line);padding:20px 0}
li a{text-decoration:none;color:var(--accent);font-size:20px}
li p{color:var(--muted);margin:6px 0 0;font-size:14px}
.count{color:var(--muted);font-size:13px;margin-left:8px}
footer{margin-top:40px;border-top:1px solid var(--line);padding-top:16px;color:var(--muted);font-size:12px}
</style>
</head>
<body>
<div class="wrap">
<h1>中文技术术语工坊</h1>
<p class="sub">Chinese Technical Terminology Workshop</p>
<ul>
__ITEMS__
</ul>
<footer><p>文档与发布物 CC0 1.0；构建脚本 GPLv3。</p></footer>
</div>
</body>
</html>
"""


def build_landing(items):
    lis = []
    for it in items:
        lis.append(
            '<li><a href="%s.html">%s</a><span class="count">%d 条</span><p>%s</p></li>'
            % (escape(it["slug"]), escape(it["title"]), it["count"], escape(it["desc"]))
        )
    return LANDING.replace("__ITEMS__", "\n".join(lis))


def write_mhtml(html_text, path, subject):
    boundary = "----=_NextPart_CTTW_000000"
    encoded = base64.b64encode(html_text.encode("utf-8")).decode("ascii")
    wrapped = "\r\n".join(encoded[i:i + 76] for i in range(0, len(encoded), 76))
    subject_encoded = "=?utf-8?B?%s?=" % base64.b64encode(subject.encode("utf-8")).decode("ascii")
    parts = [
        "From: <Saved by CTTW build tool>",
        "Subject: " + subject_encoded,
        "Date: " + formatdate(localtime=True),
        "MIME-Version: 1.0",
        'Content-Type: multipart/related; type="text/html"; boundary="%s"' % boundary,
        "",
        "--" + boundary,
        'Content-Type: text/html; charset="utf-8"',
        "Content-Transfer-Encoding: base64",
        "Content-Location: file:///index.html",
        "",
        wrapped,
        "",
        "--" + boundary + "--",
        "",
    ]
    with open(path, "w", encoding="ascii", newline="") as f:
        f.write("\r\n".join(parts))


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    generated_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    os.makedirs(DIST_DIR, exist_ok=True)

    jobs = [
        dict(
            directory=TERMS_DIR,
            default_kind="新拟",
            title="中文技术术语工坊 · 推荐术语表",
            subtitle="Chinese Technical Terminology Workshop · Recommended Terminology",
            out="推荐术语表",
            slug="recommended",
            index="术语索引",
            show_id=True,
            desc="本社区提出的新拟译名，按状态标注提议、试用、推荐与稳定。",
            footer="本表为推荐 / 试用术语，不替代国家标准。数据许可 CC0 1.0。",
        ),
        dict(
            directory=COLLECTED_DIR,
            default_kind="既有",
            title="中文技术术语工坊 · 既有译名对照表",
            subtitle="Collected Established Translations · Reference Table",
            out="既有译名对照表",
            slug="collected",
            index="对照索引",
            show_id=False,
            desc="已由权威来源确立、却常被误用的规范译名，用于对照与纠偏。",
            footer="本表为既有译名的收集与对照；稳定性来自权威来源，不表示本项目独立审定。数据许可 CC0 1.0。",
        ),
    ]

    built = 0
    total = 0
    landing_items = []
    for job in jobs:
        terms = load_terms(job["directory"], job["default_kind"])
        if not terms:
            print("跳过（没有词条）: %s" % job["directory"], file=sys.stderr)
            continue

        doc = build_html(terms, generated_at, job["title"], job["subtitle"], job["index"], job["footer"], job["show_id"])
        html_path = os.path.join(DIST_DIR, job["out"] + ".html")
        mhtml_path = os.path.join(DIST_DIR, job["out"] + ".mhtml")
        slug_path = os.path.join(DIST_DIR, job["slug"] + ".html")

        with open(html_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(doc)
        with open(slug_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(doc)
        write_mhtml(doc, mhtml_path, job["title"])

        landing_items.append(dict(
            slug=job["slug"],
            title=job["title"],
            desc=job["desc"],
            count=len(terms),
        ))

        print("已生成 %s：%d 个词条" % (job["out"], len(terms)))
        print("  " + html_path)
        print("  " + mhtml_path)
        built += 1
        total += len(terms)

    if built == 0:
        print("terms/ 与 collected/ 下都没有可用的词条源文件。", file=sys.stderr)
        return 2

    index_path = os.path.join(DIST_DIR, "index.html")
    with open(index_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(build_landing(landing_items))
    print("  " + index_path)
    print("合计 %d 个词条。" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
