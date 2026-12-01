"""Sync the latest Facebook Page posts into the site (assets/js/fb-data.js + assets/img/fb/).

Runs in GitHub Actions (.github/workflows/facebook-sync.yml) every few hours.
Needs two repository secrets: FB_PAGE_ID, FB_PAGE_TOKEN (a Page access token).
Usage (local test):  FB_PAGE_ID=… FB_PAGE_TOKEN=… python3 tools/fb_sync.py
"""
import io, json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from PIL import Image, ImageOps

COUNT = 6          # 첫 화면 "연구실 소식" 격자 (About 위)
NEWS = 12          # 아래쪽 News 「소식」 칸: 사진 6개 + 목록 6개
API = "https://graph.facebook.com/v21.0"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG_DIR = os.path.join(ROOT, "assets/img/fb")
DATA = os.path.join(ROOT, "assets/js/fb-data.js")
KST = timezone(timedelta(hours=9))
PAGE_NAME = ""
GENERIC = re.compile(r"님이 게시한 사진|님의 사진|게시물|Photos from|Timeline photos|Mobile uploads|님이 .*공유", re.I)
COVER = re.compile(r"커버 사진|프로필 사진|cover photo|profile picture", re.I)


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            msg = json.loads(body)["error"]["message"]
        except Exception:
            msg = body[:300]
        sys.exit(f"Facebook API error ({e.code}): {msg}\n"
                 "→ 페이지 토큰이 만료되었거나 권한이 바뀌었을 수 있습니다. 관리 노트의 'Facebook 토큰 갱신' 순서대로 새 토큰을 FB_PAGE_TOKEN에 등록하세요.")


def title_of(p):
    msg = (p.get("message") or "").strip()
    if msg:
        line = next((l for l in msg.splitlines() if re.sub(r"[#\s]", "", l)), "")
        line = re.sub(r"https?://\S+", "", line)
        line = re.sub(r"#\S+", "", line).strip(" -–—·:|\"'“”")
        if line:
            return line if len(line) <= 34 else line[:33].rstrip() + "…"
    for a in (p.get("attachments") or {}).get("data", []):
        t = (a.get("title") or "").strip()
        if t and not GENERIC.search(t) and t != PAGE_NAME:
            return t if len(t) <= 34 else t[:33].rstrip() + "…"
    d = datetime.fromisoformat(p["created_time"].replace("+0000", "+00:00")).astimezone(KST)
    return "사진 소식"


PREFIX = re.compile(r"^\s*(SPD\s*Lab\.?|SPD\s*LAB\.?)\s*[-_:·.]*\s*", re.I)
CATS = [("Award", r"수상|디자인대상|장관상|표창|어워드|award"), ("Book", r"아카이브|발간|저서|전자책|책자"),
        ("Forum", r"포럼|forum"), ("Seminar", r"세미나|seminar|심포지엄"), ("Workshop", r"워크샵|워크숍|workshop"),
        ("Degree", r"학위|졸업|입학|박사과정|석사과정|논문 공개심사|공개심사"), ("Talk", r"발제|특강|강연|강의|발표"), ("MOU", r"협약|MOU"),
        ("Field Trip", r"답사"), ("Project", r"프로젝트|실험실|공모|용역")]


def headline_of(p, limit=80):
    """News 칸에 쓰는 긴 제목: 첫 줄(너무 짧으면 다음 줄까지), 'SPD Lab.' 머리말과 해시태그·링크 제거."""
    msg = (p.get("message") or "").strip()
    lines = [re.sub(r"https?://\S+|#\S+", "", l).strip() for l in msg.splitlines()]
    lines = [l for l in lines if l]
    if not lines:
        return title_of(p)
    t = PREFIX.sub("", lines[0]).strip(" -–—·:|\"'“”_")
    if len(t) < 16 and len(lines) > 1:
        t = (t + " " + lines[1]).strip()
    t = re.sub(r"\s+", " ", t) or title_of(p)
    return t if len(t) <= limit else t[:limit - 1].rstrip() + "…"


def category_of(p):
    """분류는 제목(첫 줄)으로만 정한다. 본문 전체로 찾으면 덧붙인 말 때문에 엉뚱하게 잡힌다."""
    head = headline_of(p, limit=200)
    for name, pat in CATS:
        if re.search(pat, head, re.I):
            return name
    return "News"


def is_profile_change(p):
    """Cover/profile picture updates are not news — skip them."""
    return any(COVER.search(a.get("title") or "") for a in (p.get("attachments") or {}).get("data", []))


def square_gray(raw, size=640):
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("L")
    im = ImageOps.autocontrast(im, cutoff=0.5)
    return ImageOps.fit(im, (size, size), Image.LANCZOS, centering=(0.5, 0.45))


def main():
    page, token = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
    if not page or not token:
        sys.exit("FB_PAGE_ID / FB_PAGE_TOKEN secrets are missing.")
    q = urllib.parse.urlencode({
        "fields": "id,created_time,message,permalink_url,full_picture,attachments{title,type}",
        "limit": 25, "access_token": token})
    global PAGE_NAME
    PAGE_NAME = json.loads(get(f"{API}/{page}?" + urllib.parse.urlencode({"fields": "name", "access_token": token}))).get("name", "")
    data = json.loads(get(f"{API}/{page}/posts?{q}")).get("data", [])
    posts = [p for p in data if p.get("permalink_url") and not is_profile_change(p)][:max(COUNT, NEWS)]

    os.makedirs(IMG_DIR, exist_ok=True)
    keep, items, news = set(), [], []
    for p in posts:
        pid = p["id"].replace("_", "-")
        img = None
        if p.get("full_picture"):
            name = f"fb-{pid}.jpg"
            path = os.path.join(IMG_DIR, name)
            if not os.path.exists(path):
                square_gray(get(p["full_picture"])).save(path, quality=80, optimize=True, progressive=True)
            keep.add(name)
            img = name
        d = datetime.fromisoformat(p["created_time"].replace("+0000", "+00:00")).astimezone(KST)
        if len(items) < COUNT:
            items.append({"t": title_of(p), "d": f"{d:%Y.%m.%d}", "u": p["permalink_url"], "i": img})
        if len(news) < NEWS:
            news.append({"t": headline_of(p), "c": category_of(p), "d": f"{d:%Y.%m.%d}", "u": p["permalink_url"], "i": img})
    for f in os.listdir(IMG_DIR):                      # drop images of posts no longer in the latest twelve
        if f not in keep:
            os.remove(os.path.join(IMG_DIR, f))

    payload = {"page": f"https://www.facebook.com/{page}", "posts": items, "news": news}
    new = "/* 자동 생성 — tools/fb_sync.py (Facebook 페이지 최근 게시물). 직접 고치지 마세요. */\nwindow.SPD_FB = " + \
          json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    old = open(DATA, encoding="utf-8").read() if os.path.exists(DATA) else ""
    if new != old:
        open(DATA, "w", encoding="utf-8").write(new)
        print(f"updated: {len(items)} posts, {len(news)} news")
    else:
        print("no change")


if __name__ == "__main__":
    main()
