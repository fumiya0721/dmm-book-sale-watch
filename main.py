"""DMMブックス 値下げ検出 — 1ファイル版

価格履歴は data/YYYY-MM-DD.csv.gz として毎日1本ずつ増える。
Gitにコミットされるので、絶対に消えない。これがこのプロジェクト唯一の資産。

  MOCK=1 python main.py --seed    # キー不要。動作確認用
  python main.py                  # 本番(環境変数にキーが必要)
"""
import os
import csv
import gzip
import html
import json
import math
import time
import random
import hashlib
import urllib.parse
import urllib.request
from pathlib import Path
from datetime import date, timedelta

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = ROOT / "out"

API_ID = os.environ.get("DMM_API_ID", "")
AFFILIATE_ID = os.environ.get("DMM_AFFILIATE_ID", "")   # 末尾990〜999のみ有効
MOCK = os.environ.get("MOCK") == "1"

# GitHub Actions上では自動で https://<user>.github.io/<repo> になる
_repo = os.environ.get("GITHUB_REPOSITORY", "")
if _repo and "/" in _repo:
    _user, _name = _repo.split("/", 1)
    SITE_ORIGIN = f"https://{_user}.github.io/{_name}"
    BASE = f"/{_name}"
else:
    SITE_ORIGIN, BASE = "http://localhost", ""

ENDPOINT = "https://api.dmm.com/affiliate/v3/ItemList"
SITE, SERVICE = "DMM.com", "ebook"
FLOORS = [("comic", "コミック"), ("novel", "文芸・ラノベ"),
          ("otherbooks", "ビジネス・実用"), ("photo", "写真集")]
HITS, MAX_OFFSET, SLEEP = 100, 3000, 1.0
MIN_DISCOUNT, TOP_N, HISTORY_DAYS = 0.10, 120, 60

CREDIT = ('<a href="https://affiliate.dmm.com/api/" rel="nofollow noopener" '
          'target="_blank">Powered by DMM Web API</a>')


# ---------------------------------------------------------------- 取得
def to_int(v):
    """'550' も '100~' も空も受ける。落とさないのが仕事。"""
    s = "".join(ch for ch in str(v or "") if ch.isdigit())
    return int(s) if s else None


def info(item, key):
    vals = (item.get("iteminfo") or {}).get(key) or []
    if isinstance(vals, dict):
        vals = [vals]
    names = [v["name"] for v in vals if isinstance(v, dict) and v.get("name")]
    return " / ".join(names)


def mock_page(floor, offset, shift):
    out = []
    for i in range(HITS):
        idx = offset + i
        seed = int(hashlib.md5(f"{floor}{idx}".encode()).hexdigest()[:8], 16)
        r = random.Random(seed)
        base = r.choice([550, 660, 715, 770, 880, 1100, 1320])
        sale = (shift == 0) and (seed % 7 == 0)
        price = int(base * (0.3 if seed % 21 == 0 else r.choice([.5, .6, .7]))) if sale else base
        out.append({
            "content_id": f"{floor}_{idx:05d}",
            "title": f"{r.choice(['転生したら書店員だった件','深夜のデータベース','静かな海の統計学','夜明けのSQL','傘をなくした日'])} {r.randint(1,24)}",
            "affiliateURL": "https://al.dmm.com/?lurl=book&af_id=MOCK-990",
            "imageURL": {"large": ""},
            "prices": {"price": str(price), "list_price": str(base)},
            "iteminfo": {"author": [{"name": r.choice(["赤羽 蓮", "白石 みなも", "黒川 累"])}]},
        })
    return out


def api_page(floor, offset):
    q = urllib.parse.urlencode({
        "api_id": API_ID, "affiliate_id": AFFILIATE_ID,
        "site": SITE, "service": SERVICE, "floor": floor,
        "sort": "rank", "hits": HITS, "offset": offset, "output": "json",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(f"{ENDPOINT}?{q}", timeout=25) as r:
                return json.loads(r.read()).get("result", {}).get("items") or []
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    return []


def harvest(shift=0):
    if not MOCK and not (API_ID and AFFILIATE_ID):
        raise SystemExit("DMM_API_ID / DMM_AFFILIATE_ID が未設定。確認だけなら MOCK=1 を付けて実行。")

    day = (date.today() - timedelta(days=shift)).isoformat()
    DATA.mkdir(exist_ok=True)
    prices, items = [], {}

    for floor, fname in FLOORS:
        offset = 1
        while offset <= MAX_OFFSET:
            page = mock_page(floor, offset, shift) if MOCK else api_page(floor, offset)
            if not page:
                break
            for i, it in enumerate(page):
                cid = it.get("content_id") or it.get("product_id")
                p = to_int((it.get("prices") or {}).get("price"))
                if not cid or p is None:
                    continue
                prices.append([cid, p, to_int((it.get("prices") or {}).get("list_price")) or "",
                               offset + i])
                items[cid] = [cid, floor, fname, (it.get("title") or "").strip(),
                              it.get("affiliateURL") or it.get("URL") or "",
                              (it.get("imageURL") or {}).get("large") or "",
                              info(it, "author")]
            offset += HITS
            if not MOCK:
                time.sleep(SLEEP)

    _write(DATA / f"{day}.csv.gz", ["content_id", "price", "list_price", "rank"], prices)

    # 商品メタは上書き(最新のみでよい)。既存とマージして消えないようにする。
    merged = {r[0]: r for r in _read(DATA / "items.csv.gz")}
    merged.update(items)
    _write(DATA / "items.csv.gz",
           ["content_id", "floor", "floor_name", "title", "url", "image", "author"],
           list(merged.values()))
    print(f"[harvest] {day}: {len(prices)}件")


def _write(path, header, rows):
    with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _read(path):
    if not path.exists():
        return []
    with gzip.open(path, "rt", encoding="utf-8") as f:
        rd = csv.reader(f)
        next(rd, None)
        return list(rd)


# ---------------------------------------------------------------- 検出
def detect():
    days = sorted(p.stem.replace(".csv", "") for p in DATA.glob("*.csv.gz")
                  if p.name != "items.csv.gz")[-HISTORY_DAYS:]
    if not days:
        return []
    today = days[-1]

    now = {r[0]: (int(r[1]), int(r[2]) if r[2] else None, int(r[3]))
           for r in _read(DATA / f"{today}.csv.gz")}

    prev_diff, lowest = {}, {}
    for d in reversed(days[:-1]):                      # 新しい日から遡る
        for cid, p, _lp, _rk in ((r[0], int(r[1]), r[2], r[3]) for r in _read(DATA / f"{d}.csv.gz")):
            if cid not in now:
                continue
            lowest[cid] = min(lowest.get(cid, p), p)
            if cid not in prev_diff and p != now[cid][0]:
                prev_diff[cid] = p                     # 最後に観測した"違う"価格

    meta = {r[0]: r for r in _read(DATA / "items.csv.gz")}
    deals = []
    for cid, (price, listp, rank) in now.items():
        prev = prev_diff.get(cid)
        base = prev if (prev and prev > price) else (listp if listp and listp > price else None)
        if not base:
            continue
        drop = (base - price) / base
        if drop < MIN_DISCOUNT or cid not in meta:
            continue
        m = meta[cid]
        is_low = price <= min(lowest.get(cid, price), price)
        deals.append({
            "title": m[3], "floor": m[1], "floor_name": m[2], "url": m[4],
            "image": m[5], "author": m[6], "price": price, "base": base,
            "kind": "履歴" if (prev and prev > price) else "定価",
            "off": round(drop * 100), "saved": base - price, "low": is_low, "day": today,
            "score": drop * (1 / math.log(rank + 3)) * (1.25 if is_low else 1.0),
        })
    deals.sort(key=lambda d: d["score"], reverse=True)
    return deals


# ---------------------------------------------------------------- 出力
CSS = """:root{--bg:#0f1115;--card:#181b22;--line:#262b36;--fg:#e8eaf0;--mut:#8b93a7;--hot:#ff5470;--ok:#3ddc97}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,"Hiragino Sans","Noto Sans JP",sans-serif}
header{padding:28px 20px;border-bottom:1px solid var(--line)}h1{margin:0;font-size:22px}.sub{color:var(--mut);font-size:13px;margin-top:6px}
nav{display:flex;gap:8px;flex-wrap:wrap;padding:14px 20px;border-bottom:1px solid var(--line)}
nav a{color:var(--mut);text-decoration:none;font-size:13px;padding:5px 12px;border:1px solid var(--line);border-radius:999px}
nav a.on,nav a:hover{color:var(--fg);border-color:var(--fg)}
main{max-width:1080px;margin:0 auto;padding:20px}
.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:6px}
.card img{width:100%;border-radius:8px;aspect-ratio:3/4;object-fit:cover}
.card a.t{color:var(--fg);text-decoration:none;font-weight:600;font-size:15px}
.meta{color:var(--mut);font-size:12px}.row{display:flex;align-items:baseline;gap:8px;margin-top:auto;padding-top:8px}
.now{font-size:20px;font-weight:700}.was{color:var(--mut);text-decoration:line-through;font-size:13px}
.badge{background:var(--hot);color:#fff;font-size:12px;font-weight:700;padding:2px 8px;border-radius:6px}
.low{color:var(--ok);font-size:11px;border:1px solid var(--ok);padding:1px 6px;border-radius:5px}
.kind{color:var(--mut);font-size:11px}
footer{color:var(--mut);font-size:12px;padding:32px 20px;border-top:1px solid var(--line);margin-top:40px}
footer a{color:var(--mut)}.empty{color:var(--mut);padding:40px 0}"""


def esc(s):
    return html.escape(str(s or ""), quote=True)


def card(d):
    img = f'<img src="{esc(d["image"])}" alt="" loading="lazy">' if d["image"] else ""
    low = '<span class="low">過去最安</span>' if d["low"] else ""
    return (f'<article class="card">{img}'
            f'<a class="t" href="{esc(d["url"])}" rel="nofollow sponsored noopener" target="_blank">{esc(d["title"])}</a>'
            f'<div class="meta">{esc(d["author"])} ・ {esc(d["floor_name"])}</div>'
            f'<div class="row"><span class="badge">{d["off"]}%OFF</span>'
            f'<span class="now">{d["price"]:,}円</span>'
            f'<span class="was">{d["base"]:,}円</span>{low}</div>'
            f'<div class="kind">{esc(d["kind"])}比 −{d["saved"]:,}円 ・ {esc(d["day"])}検出</div></article>')


def page(fn, h1, sub, deals):
    nav = "".join(
        f'<a class="{"on" if f == fn else ""}" href="{BASE}/{f}">{esc(n)}</a>'
        for f, n in [("index.html", "すべて")] + [(f"{f}.html", n) for f, n in FLOORS])
    body = ('<div class="grid">' + "".join(card(d) for d in deals) + "</div>" if deals
            else '<p class="empty">値下げは検出されていません。履歴が2日分たまると動き出します。</p>')
    return f"""<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(h1)} | DMMブックス値下げ検出</title>
<meta name="description" content="{esc(sub)}"><link rel="canonical" href="{SITE_ORIGIN}/{fn}">
<style>{CSS}</style></head><body>
<header><h1>{esc(h1)}</h1><div class="sub">{esc(sub)}</div></header><nav>{nav}</nav><main>{body}</main>
<footer><p>価格はAPI取得時点のものです。購入前にDMMブックスの商品ページで最新価格をご確認ください。</p>
<p>当サイトはアフィリエイトプログラムにより収益を得ています。/ {CREDIT}</p></footer></body></html>"""


def build(deals):
    OUT.mkdir(exist_ok=True)
    today = date.today().isoformat()
    (OUT / "index.html").write_text(page("index.html", "本日値下がりした電子書籍",
                                         f"{today} 更新 ・ {len(deals)}件検出",
                                         deals[:TOP_N]), encoding="utf-8")
    for f, n in FLOORS:
        fd = [d for d in deals if d["floor"] == f][:TOP_N]
        (OUT / f"{f}.html").write_text(page(f"{f}.html", f"{n}の値下げ",
                                            f"{today} 更新 ・ {len(fd)}件", fd), encoding="utf-8")
    (OUT / "feed.json").write_text(json.dumps({"updated": today, "deals": deals[:TOP_N]},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"<url><loc>{SITE_ORIGIN}/{u}</loc><lastmod>{today}</lastmod></url>\n"
                  for u in ["index.html"] + [f"{f}.html" for f, _ in FLOORS])
        + "</urlset>\n", encoding="utf-8")
    (OUT / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_ORIGIN}/sitemap.xml\n", encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")   # GitHub Pages用
    print(f"[build] {len(deals[:TOP_N])}件を out/ に出力")


if __name__ == "__main__":
    import sys
    if "--seed" in sys.argv:          # モックで「昨日」を仕込む(初回確認用)
        harvest(shift=1)
    harvest(shift=0)
    d = detect()
    print(f"[detect] {len(d)}件の値下げ")
    build(d)
