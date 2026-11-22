"""Convert a book-chapter reading PDF (Word → PDF, KoPub Batang) into an SPD Lab HTML lecture page.

Usage:  python3 tools/chapter2lecture.py <source.pdf> <slug> --title … --deck … --lecture "제13강" --ver 1
Output: lectures/<slug>.html (text only, no original PDF; noindex; protect.js)

Typography the parser keys on (공공디자인 거버넌스 교재 장 원고):
  10 part label · 22B chapter title + 9 English subtitle · 16 section · 13 sub-section · 11.5 minor heading
  10.5 body (x≈71) · 10.5 quote (x≈113) + 9 "—" cite · 10 list (x≈99, "•" or "1.")
  grey filled rect (x≈85) = note box (9 title + 9.5 body) · grid tables (find_tables) · 14 참고문헌 + 9 refs
"""
import argparse, html, re
import pymupdf

PAGE_H_FOOT = 650           # page numbers sit below this


def esc(s):
    return html.escape(s, quote=False)


def tidy(s):
    s = re.sub(r"\s+", " ", s).strip()
    s = s.replace(" ,", ",")
    return s


def cell_text(c):
    if not c:
        return ""
    return tidy(c.replace("\n", " ").replace("- ", "-") if False else c.replace("\n", " "))


def page_items(p):
    tables = p.find_tables().tables
    tbboxes = [pymupdf.Rect(t.bbox) for t in tables]
    raw = sorted((pymupdf.Rect(d["rect"]) for d in p.get_drawings()
                  if d.get("fill") and d["rect"].x0 > 80 and d["rect"].width > 300), key=lambda r: r.y0)
    boxes = []
    for r in raw:                      # a title strip and its body are two touching rects: merge them
        if boxes and r.y0 - boxes[-1].y1 <= 3:
            boxes[-1] |= r
        else:
            boxes.append(r)
    items = []      # (y, kind, payload)
    for t in tables:
        rows = [[cell_text(c) for c in r] for r in t.extract()]
        items.append((t.bbox[1], "table", rows))
    for b in p.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            text = "".join(s["text"] for s in l["spans"])
            if not text.strip():
                continue
            x0, y0, x1, y1 = l["bbox"]
            mid = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
            if any(r.contains(mid) for r in tbboxes):
                continue
            s = l["spans"][0]
            size = round(s["size"], 1)
            if y0 > PAGE_H_FOOT or text.strip().startswith("━"):
                continue
            box = next((i for i, r in enumerate(boxes) if r.contains(mid)), None)
            items.append((y0, "line", dict(text=text, size=size, x=x0, y=y0, bold="Bold" in s["font"],
                                            box=None if box is None else (p.number, box),
                                            spans=[(s2["text"], round(s2["size"], 1)) for s2 in l["spans"]])))
    items.sort(key=lambda it: it[0])
    return items


def build(pdf):
    doc = pymupdf.open(pdf)
    out, toc = [], []
    st = dict(para=None, list=None, quote=None, cite=None, refs=None, box=None, boxk=None, chap=0, sec=0, part=None)
    pending_head = []        # consecutive 16pt lines (wrapped section titles)

    def flush_para():
        if st["para"] is not None:
            out.append(f"<p>{esc(tidy(st['para']))}</p>")
            st["para"] = None

    def flush_list():
        if st["list"]:
            out.append('<ul class="lx-list">' + "".join(f"<li>{esc(tidy(i))}</li>" for i in st["list"]) + "</ul>")
        st["list"] = None

    def flush_quote():
        if st["quote"] is not None:
            q = tidy(st["quote"]).strip('"“”')
            c = tidy(st["cite"] or "").lstrip("—").strip()
            out.append(f'<blockquote class="lx-quote"><p>{esc(q)}</p>' + (f"<cite>{esc(c)}</cite>" if c else "") + "</blockquote>")
        st["quote"] = st["cite"] = None

    def flush_refs():
        if st["refs"]:
            out.append('<ul class="lx-refs">' + "".join(f"<li>{esc(tidy(r))}</li>" for r in st["refs"]) + "</ul>")
        st["refs"] = None

    def flush_box():
        if st["box"] is not None:
            k, body = st["boxk"] or "", st["box"]
            out.append('<div class="lx-box lx-note">' + (f'<span class="lx-box-k">{esc(tidy(k))}</span>' if k else "")
                       + "".join(f"<p>{esc(tidy(b))}</p>" for b in body for b in re.split(r"\s*\|\s*", b) if tidy(b)) + "</div>")
        st["box"] = st["boxk"] = None

    def flush_head():
        if pending_head:
            t = tidy("".join(pending_head))
            st["sec"] += 1
            aid = f"sec-{st['chap']}-{st['sec']}"
            out.append(f'<h3 id="{aid}">{esc(t)}</h3>')
            toc.append(("sec", aid, "", re.sub(r"^\d+\.\d+\s*", "", t)))
            pending_head.clear()

    def flush_all(keep_para=False):
        flush_head()
        if not keep_para:
            flush_para()
        flush_list(); flush_quote(); flush_refs(); flush_box()

    prev_y = None
    cur_box = None
    chap_sub = None
    for p in doc:
        for y, kind, it in page_items(p):
            if kind == "table":
                flush_all()
                rows = [r for r in it if any(r)]
                head, body = rows[0], rows[1:]
                tbl = "<thead><tr>" + "".join(f"<th>{esc(c)}</th>" for c in head) + "</tr></thead><tbody>"
                tbl += "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in body) + "</tbody>"
                out.append(f'<div class="lx-table"><table>{tbl}</table></div>')
                prev_y = None
                continue
            t, size, x = it["text"], it["size"], it["x"]
            # note box
            if it["box"] is not None:
                if cur_box != it["box"]:
                    flush_all(); cur_box = it["box"]
                    st["box"], st["boxk"], last = [""], None, None
                    if size <= 9.0:
                        st["boxk"] = t; prev_y = y; continue
                if prev_y is not None and y - prev_y > 20 and st["box"][-1]:
                    st["box"].append("")
                for stext, ssize in it["spans"]:
                    if ssize <= 9.0 and st["box"][-1].strip():   # inline 9pt label starts a new paragraph
                        st["box"].append("")
                    st["box"][-1] += stext
                prev_y = y
                continue
            if cur_box is not None:
                flush_box(); cur_box = None
            if size == 16.0:
                if not pending_head:
                    flush_all()
                pending_head.append(t); prev_y = y; continue
            flush_head()
            if size == 22.0 and it["bold"]:
                flush_all()
                st["chap"] += 1; st["sec"] = 0
                title = tidy(re.sub(r"^(제\d+장)\s*", r"\1 ", t))
                chap_sub = [f"part-{st['chap']}", title]
                continue
            if chap_sub and size == 9.0 and x < 80:
                aid, title = chap_sub
                num, _, name = title.partition(" ")
                kick = f"{num.replace('제', 'Chapter ').replace('장', '')} / {tidy(t)}"
                out.append(f'<header class="lx-part" id="{aid}"><p class="lx-kicker">{esc(kick)}</p><h2>{esc(name)}</h2></header>')
                toc.append(("part", aid, num, name))
                chap_sub = None
                continue
            if size == 10.0 and x < 80 and re.search(r"부\s", t):
                continue                                  # running part label ("2부 거버넌스 모델의 실증")
            if size == 14.0:
                flush_all()
                aid = f"refs-{st['chap']}"
                out.append(f'<h3 id="{aid}">{esc(tidy(t))}</h3>')
                toc.append(("sec", aid, "", tidy(t)))
                st["refs"] = []
                continue
            if st["refs"] is not None and size == 9.0:
                if x < 80:
                    st["refs"].append(t)
                else:
                    st["refs"][-1] += t
                continue
            if size == 13.0:
                flush_all(); out.append(f"<h4>{esc(tidy(t))}</h4>"); prev_y = y; continue
            if size == 11.5 and x < 80:
                flush_all(); out.append(f"<p><strong>{esc(tidy(t))}</strong></p>"); prev_y = y; continue
            if x > 105 and size == 10.5:                   # quote
                if st["quote"] is None:
                    flush_all(); st["quote"] = ""
                st["quote"] += t; prev_y = y; continue
            if x > 105 and size == 9.0 and (t.lstrip().startswith("—") or st["cite"] is not None):
                st["cite"] = (st["cite"] or "") + t; prev_y = y; continue
            flush_quote()
            if size == 10.0 and 90 < x < 105:              # list
                if re.match(r"^(•|\d+\.)\s", t):
                    flush_head(); flush_para()
                    if st["list"] is None:
                        st["list"] = []
                    st["list"].append(re.sub(r"^(•|\d+\.)\s*", "", t))   # square bullets, no numbers (site rule)
                elif st["list"]:
                    st["list"][-1] += t
                prev_y = y
                continue
            flush_list()
            if size == 9.0:                                # small note under a table
                flush_para(); out.append(f'<p class="lx-src">{esc(tidy(t))}</p>'); prev_y = y; continue
            # body paragraph
            new = st["para"] is None or (prev_y is not None and y - prev_y > 20)
            if prev_y is None and st["para"] is not None:  # first line on a new page: continue if sentence unfinished
                new = tidy(st["para"])[-1:] in '.?!:"”」)'
            if new:
                flush_para(); st["para"] = ""
            st["para"] += t
            prev_y = y
        prev_y = None
    flush_all()
    return "\n".join(out), toc


PAGE = """<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{lecture} {title} — {course} 리딩 자료 | SPD Lab</title>
  <meta name="description" content="{course} {lecture} 리딩 자료. {deck}">
  <link rel="canonical" href="https://www.armula.com/lectures/{slug}.html">
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="SPD Lab">
  <meta property="og:title" content="{lecture} {title} — {course} 리딩 자료">
  <meta property="og:description" content="{deck}">
  <meta property="og:image" content="https://www.armula.com/assets/img/hero-01.jpg">
  <meta name="robots" content="noindex, nofollow, noarchive">
  <meta name="theme-color" content="#0a0a0b">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@100;200;300;400;500;600;700;800;900&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="../assets/css/style.css?v={ver}">
  <link rel="stylesheet" href="lecture.css?v={ver}">
</head>
<body class="lecture-page lx-protected">

<header class="site-header scrolled" id="top">
  <div class="wrap">
    <a href="../index.html" class="brand notranslate" translate="no" aria-label="SPD Lab 홈"><b>SPD Lab</b><span>Socio-Public Design Lab</span></a>
    <nav class="nav" aria-label="주 메뉴">
      <a href="../index.html#board">Courses</a>
      <a href="../index.html#professor">Professor</a>
      <a href="../gallery.html">Gallery</a>
      <span class="lang notranslate" translate="no" role="group" aria-label="사이트 번역"><button type="button" data-lang="ko" title="한국어">KO</button><button type="button" data-lang="en" title="English">EN</button><button type="button" data-lang="ja" title="日本語">JP</button><button type="button" data-lang="zh-CN" title="中文">CN</button></span>
      <a href="../hipd.html" class="nav-hipd"><i></i>HIPD</a>
    </nav>
  </div>
</header>
<div id="google_translate_element" class="gt-host" aria-hidden="true"></div>
<div class="lx-progress" aria-hidden="true"><i id="lxProgress"></i></div>

<main>
  <section class="lx-cover">
    <div class="wrap lx-cover-grid lx-cover-text">
      <div>
        <p class="eyebrow">{course_en} · Reading</p>
        <p class="lx-course">{course} 리딩 자료</p>
        <h1>{lecture} {title}</h1>
        <p class="lx-deck">{deck}</p>
        <p class="lx-author">홍익대학교 공공디자인전공 / 이현성</p>
        <div class="lx-actions">
          <a class="lx-back" href="../index.html#board">강의 목록으로</a>
        </div>
      </div>
    </div>
  </section>

  <div class="wrap lx-layout">
    <nav class="lx-toc" aria-label="목차">
      <p class="lx-toc-k">Contents</p>
      {toc}
    </nav>
    <article class="lx-body">
{body}
      <footer class="lx-end">
        <p>{course} · {lecture} {title}</p>
        <a class="lx-back" href="../index.html#board">강의 목록으로</a>
      </footer>
    </article>
  </div>
</main>

<footer class="site-footer">
  <div class="wrap">
    <div class="footer-bottom">
      <span>© 2026 SPD Lab, Hongik University. 강의 자료의 저작권은 이현성 교수에게 있습니다.</span>
      <a href="#top">Back to top ↑</a>
    </div>
  </div>
</footer>

<script src="../assets/js/main.js?v={ver}"></script>
<script src="lecture.js?v={ver}"></script>
<script src="../assets/js/protect.js?v={ver}"></script>
</body>
</html>
"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("slug")
    ap.add_argument("--title", required=True); ap.add_argument("--deck", default="")
    ap.add_argument("--lecture", default="")
    ap.add_argument("--course", default="공공거버넌스와 리더십"); ap.add_argument("--course-en", default="Public Governance &amp; Leadership")
    ap.add_argument("--ver", default="20261018b")
    a = ap.parse_args()
    body, toc = build(a.pdf)
    toc_html = []
    for kind, aid, kick, head in toc:
        if kind == "part":
            toc_html.append(f'<a class="lx-toc-part" href="#{aid}"><small>{esc(kick)}</small>{esc(head)}</a>')
        else:
            toc_html.append(f'<a href="#{aid}">{esc(head)}</a>')
    page = PAGE.format(title=esc(a.title), deck=esc(a.deck), lecture=esc(a.lecture), slug=a.slug, course=esc(a.course),
                       course_en=a.course_en, ver=a.ver, toc="\n      ".join(toc_html), body=body)
    with open(f"lectures/{a.slug}.html", "w", encoding="utf-8") as f:
        f.write(page)
    print(f"lectures/{a.slug}.html · {len(toc)} toc entries · {body.count('<table>')} tables · {body.count('lx-box')} boxes")
