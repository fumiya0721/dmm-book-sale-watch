"""DMMブックス 漫画セール検出・自動投稿（comic フロア限定版）"""
import os,csv,gzip,html,json,math,time,random,hashlib,urllib.parse,urllib.request
from pathlib import Path
from datetime import date,timedelta
ROOT=Path(__file__).resolve().parent
DATA,OUT=ROOT/"data",ROOT/"out"
API_ID=os.environ.get("DMM_API_ID","")
AFFILIATE_ID=os.environ.get("DMM_AFFILIATE_ID","")
MOCK=os.environ.get("MOCK")=="1"
_repo=os.environ.get("GITHUB_REPOSITORY","")
SITE_ORIGIN=f"https://{_repo.split('/')[0]}.github.io/{_repo.split('/')[1]}"if _repo and"/"in _repo else"http://localhost"
ENDPOINT="https://api.dmm.com/affiliate/v3/ItemList"
SITE,SERVICE="DMM.com","ebook"
FLOORS=[("comic","コミック")]
HITS,MAX_OFFSET,SLEEP=100,3000,1.0
MIN_DISCOUNT,TOP_N,HISTORY_DAYS=0.10,80,60
CREDIT='<a href="https://affiliate.dmm.com/api/"rel="nofollow noopener"target="_blank">Powered by DMM Web API</a>'
def to_int(v):
 s="".join(ch for ch in str(v or"")if ch.isdigit())
 return int(s)if s else None
def info(item,key):
 vals=(item.get("iteminfo")or{}).get(key)or[]
 if isinstance(vals,dict):vals=[vals]
 names=[v["name"]for v in vals if isinstance(v,dict)and v.get("name")]
 return" / ".join(names)
def mock_page(floor,offset,shift):
 titles=["僕のヒーローアカデミア","進撃の巨人","呪術廻戦","鬼滅の刃","ワンピース","推しの子","怪獣8号","チェンソーマン","スパイファミリー","ダンジョン飯"]
 authors=["堀越耕平","諫山創","芥見下々","吾峠呼世晴","尾田栄一郎"]
 out=[]
 for i in range(HITS):
  idx,seed=offset+i,int(hashlib.md5(f"{floor}{offset+i}".encode()).hexdigest()[:8],16)
  r=random.Random(seed)
  base=r.choice([550,660,715,770,880,1100])
  price=int(base*r.choice([.4,.5,.6,.7]))if(shift==0and seed%5==0)else base
  out.append({"content_id":f"{floor}_{idx:05d}","title":f"{r.choice(titles)} {r.randint(1,50)}","affiliateURL":"https://al.dmm.com/?lurl=book&af_id=MOCK-990","imageURL":{"large":""},"prices":{"price":str(price),"list_price":str(base)},"iteminfo":{"author":[{"name":r.choice(authors)}]}})
 return out
def api_page(floor,offset):
 q=urllib.parse.urlencode({"api_id":API_ID,"affiliate_id":AFFILIATE_ID,"site":SITE,"service":SERVICE,"floor":floor,"sort":"rank","hits":HITS,"offset":offset,"output":"json"})
 for attempt in range(3):
  try:
   with urllib.request.urlopen(f"{ENDPOINT}?{q}",timeout=25)as r:
    return json.loads(r.read()).get("result",{}).get("items")or[]
  except Exception:
   if attempt==2:raise
   time.sleep(2**attempt)
 return[]
def harvest(shift=0):
 if not MOCK and not(API_ID and AFFILIATE_ID):raise SystemExit("未設定")
 day=(date.today()-timedelta(days=shift)).isoformat()
 DATA.mkdir(exist_ok=True)
 prices,items=[],{}
 for floor,fname in FLOORS:
  offset=1
  while offset<=MAX_OFFSET:
   page=mock_page(floor,offset,shift)if MOCK else api_page(floor,offset)
   if not page:break
   for i,it in enumerate(page):
    cid,p=it.get("content_id")or it.get("product_id"),to_int((it.get("prices")or{}).get("price"))
    if not cid or p is None:continue
    prices.append([cid,p,to_int((it.get("prices")or{}).get("list_price"))or"",offset+i])
    items[cid]=[cid,floor,fname,(it.get("title")or"").strip(),it.get("affiliateURL")or it.get("URL")or"",(it.get("imageURL")or{}).get("large")or"",info(it,"author")]
   offset+=HITS
   if not MOCK:time.sleep(SLEEP)
 _write(DATA/f"{day}.csv.gz",["content_id","price","list_price","rank"],prices)
 merged={r[0]:r for r in _read(DATA/"items.csv.gz")}
 merged.update(items)
 _write(DATA/"items.csv.gz",["content_id","floor","floor_name","title","url","image","author"],list(merged.values()))
 print(f"[harvest]{day}:{len(prices)}件")
def _write(path,header,rows):
 with gzip.open(path,"wt",encoding="utf-8",newline="")as f:
  csv.writer(f).writerow(header)
  csv.writer(f).writerows(rows)
def _read(path):
 if not path.exists():return[]
 with gzip.open(path,"rt",encoding="utf-8")as f:
  rd=csv.reader(f)
  next(rd,None)
  return list(rd)
def detect():
 days=sorted(p.stem.replace(".csv","")for p in DATA.glob("*.csv.gz")if p.name!="items.csv.gz")[-HISTORY_DAYS:]
 if not days:return[]
 today=days[-1]
 now={r[0]:(int(r[1]),int(r[2])if r[2]else None,int(r[3]))for r in _read(DATA/f"{today}.csv.gz")}
 prev_diff,lowest={},{}
 for d in reversed(days[:-1]):
  for cid,p,_lp,_rk in((r[0],int(r[1]),r[2],r[3])for r in _read(DATA/f"{d}.csv.gz")):
   if cid not in now:continue
   lowest[cid]=min(lowest.get(cid,p),p)
   if cid not in prev_diff and p!=now[cid][0]:prev_diff[cid]=p
 meta={r[0]:r for r in _read(DATA/"items.csv.gz")}
 deals=[]
 for cid,(price,listp,rank)in now.items():
  prev=prev_diff.get(cid)
  base=prev if(prev and prev>price)else(listp if listp and listp>price else None)
  if not base or cid not in meta:continue
  drop=(base-price)/base
  if drop<MIN_DISCOUNT:continue
  m=meta[cid]
  is_low=price<=min(lowest.get(cid,price),price)
  deals.append({"title":m[3],"floor":m[1],"floor_name":m[2],"url":m[4],"image":m[5],"author":m[6],"price":price,"base":base,"kind":"履歴"if(prev and prev>price)else"定価","off":round(drop*100),"saved":base-price,"low":is_low,"day":today,"score":drop*(1/math.log(rank+3))*(1.25if is_low else 1.0)})
 deals.sort(key=lambda d:d["score"],reverse=True)
 return deals
def build(deals):
 OUT.mkdir(exist_ok=True)
 today=date.today().isoformat()
 css=":root{--bg:#0f1115;--card:#181b22;--line:#262b36;--fg:#e8eaf0;--mut:#8b93a7;--hot:#ff5470;--ok:#3ddc97}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,sans-serif}header{padding:28px 20px;border-bottom:1px solid var(--line)}h1{margin:0;font-size:22px}.sub{color:var(--mut);font-size:13px;margin-top:6px}nav{display:flex;gap:8px;flex-wrap:wrap;padding:14px 20px;border-bottom:1px solid var(--line)}nav a{color:var(--mut);text-decoration:none;font-size:13px;padding:5px 12px;border:1px solid var(--line);border-radius:999px}nav a.on,nav a:hover{color:var(--fg);border-color:var(--fg)}main{max-width:1080px;margin:0 auto;padding:20px}.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(280px,1fr))}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:6px}.card img{width:100%;border-radius:8px;aspect-ratio:3/4;object-fit:cover}.card a.t{color:var(--fg);text-decoration:none;font-weight:600;font-size:15px}.meta{color:var(--mut);font-size:12px}.row{display:flex;align-items:baseline;gap:8px;margin-top:auto;padding-top:8px}.now{font-size:20px;font-weight:700}.was{color:var(--mut);text-decoration:line-through;font-size:13px}.badge{background:var(--hot);color:#fff;font-size:12px;font-weight:700;padding:2px 8px;border-radius:6px}.low{color:var(--ok);font-size:11px;border:1px solid var(--ok);padding:1px 6px;border-radius:5px}footer{color:var(--mut);font-size:12px;padding:32px 20px;border-top:1px solid var(--line);margin-top:40px}footer a{color:var(--mut)}.empty{color:var(--mut);padding:40px 0}"
 def esc(s):return html.escape(str(s or""),quote=True)
 def card(d):return f'<article class="card">{"" if not d["image"]else f\'<img src="{esc(d["image"])}" alt="" loading="lazy">\'}<a class="t" href="{esc(d["url"])}"rel="nofollow sponsored noopener"target="_blank">{esc(d["title"])}</a><div class="meta">{esc(d["author"])}</div><div class="row"><span class="badge">{d["off"]}%OFF</span><span class="now">{d["price"]:,}円</span><span class="was">{d["base"]:,}円</span>{"" if not d["low"]else\'<span class="low">過去最安</span>\'}</div><div class="meta"style="font-size:11px">{esc(d["kind"])}比 −{d["saved"]:,}円 ・ {esc(d["day"])}検出</div></article>'
 body=('<div class="grid">'"".join(card(d)for d in deals[:TOP_N])+"</div>"if deals else'<p class="empty">現在、条件を満たす値下げは検出されていません。履歴が2日分たまると精度が上がります。</p>')
 (OUT/"index.html").write_text(f'<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport"content="width=device-width,initial-scale=1"><title>DMMブックス 漫画セール検出</title><meta name="description"content="DMMブックスの漫画の毎日の値下げを自動検出。"><style>{css}</style></head><body><header><h1>本日値下がりした漫画</h1><div class="sub">{today} 更新</div></header><main>{body}</main><footer><p>価格はAPI取得時点。</p><p>アフィリエイトプログラムにより収益。/ {CREDIT}</p></footer></body></html>',encoding="utf-8")
 (OUT/"feed.json").write_text(json.dumps({"updated":today,"count":len(deals),"deals":deals[:TOP_N]},ensure_ascii=False,indent=1),encoding="utf-8")
 (OUT/"sitemap.xml").write_text(f'<?xmlversion="1.0"encoding="UTF-8"?><urlsetxmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{SITE_ORIGIN}/</loc><lastmod>{today}</lastmod></url></urlset>',encoding="utf-8")
 (OUT/"robots.txt").write_text(f"User-agent:*\nAllow:/\nSitemap:{SITE_ORIGIN}/sitemap.xml\n",encoding="utf-8")
 (OUT/".nojekyll").write_text("",encoding="utf-8")
 print(f"[build]{len(deals[:TOP_N])}件を出力")
if __name__=="__main__":
 import sys
 if"--seed"in sys.argv:harvest(shift=1)
 harvest(shift=0)
 d=detect()
 print(f"[detect]{len(d)}件の値下げ")
 build(d)
