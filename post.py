"""毎朝のセール本を Bluesky と X に自動投稿する。

- feed.json(main.pyが生成)から今日の値下げトップを拾う
- 1回だけ投稿する文面を組み立て、両プラットフォームに送る
- 認証情報が無いプラットフォームは黙ってスキップ(片方だけでも動く)
- 標準ライブラリのみ。追加インストール不要。

環境変数:
  BSKY_HANDLE, BSKY_APP_PASSWORD          … Bluesky(両方あれば投稿)
    X_API_KEY, X_API_SECRET,
      X_ACCESS_TOKEN, X_ACCESS_SECRET         … X(4つ揃えば投稿)
        SITE_URL                                … サイトURL(任意。末尾スラッシュなし)
        """
import os
import json
import base64
import hashlib
import hmac
import time
import secrets
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FEED = ROOT / "out" / "feed.json"

_repo = os.environ.get("GITHUB_REPOSITORY", "")
if _repo and "/" in _repo:
      u, n = _repo.split("/", 1)
      DEFAULT_SITE = f"https://{u}.github.io/{n}"
else:
      DEFAULT_SITE = "https://example.github.io"
  SITE_URL = os.environ.get("SITE_URL", DEFAULT_SITE).rstrip("/")


def build_text():
      if not FEED.exists():
                return None
            data = json.loads(FEED.read_text(encoding="utf-8"))
    deals = data.get("deals", [])
    if not deals:
              return None
          top = deals[:3]
    lines = ["📉 本日値下がりした電子書籍"]
    for d in top:
              low = "🔥過去最安" if d.get("low") else ""
              lines.append(f"・{d['title'][:24]} {d['off']}%OFF {d['price']:,}円{low}")
          more = len(deals) - len(top)
    if more > 0:
              lines.append(f"…ほか{more}件")
          lines.append(SITE_URL)
    lines.append("#電子書籍 #セール #DMMブックス")
    text = "\n".join(lines)
    while len(text) > 290 and len(lines) > 4:
              lines.pop(-4)
              text = "\n".join(lines)
          return text[:290]


def post_bluesky(text):
      handle = os.environ.get("BSKY_HANDLE", "").strip()
    pw = os.environ.get("BSKY_APP_PASSWORD", "").strip()
    if not (handle and pw):
              print("[bluesky] 認証情報なし → スキップ")
              return False

    def api(path, payload, token=None):
              req = urllib.request.Request(
                            f"https://bsky.social/xrpc/{path}",
                            data=json.dumps(payload).encode(),
                            headers={"Content-Type": "application/json",
                                                          **({"Authorization": f"Bearer {token}"} if token else {})},
              )
              with urllib.request.urlopen(req, timeout=25) as r:
                            return json.loads(r.read())

          try:
                    sess = api("com.atproto.server.createSession",
                                                  {"identifier": handle, "password": pw})
                    jwt = sess["accessJwt"]
                    did = sess["did"]
                    facets = _bsky_facets(text)
                    record = {
                        "$type": "app.bsky.feed.post",
                        "text": text,
                        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                        "langs": ["ja"],
                    }
                    if facets:
                                  record["facets"] = facets
                              api("com.atproto.repo.createRecord",
                                              {"repo": did, "collection": "app.bsky.feed.post", "record": record}, jwt)
        print("[bluesky] 投稿成功")
        return True
except Exception as e:
        print(f"[bluesky] 失敗: {e}")
        return False


def _bsky_facets(text):
      facets = []
    idx = text.find(SITE_URL)
    if idx >= 0:
              start = len(text[:idx].encode("utf-8"))
        end = start + len(SITE_URL.encode("utf-8"))
        facets.append({
                      "index": {"byteStart": start, "byteEnd": end},
                      "features": [{"$type": "app.bsky.richtext.facet#link", "uri": SITE_URL}],
        })
    for tag in ["電子書籍", "セール", "DMMブックス"]:
              h = "#" + tag
        i = text.find(h)
        if i >= 0:
                      s = len(text[:i].encode("utf-8"))
                      e = s + len(h.encode("utf-8"))
                      facets.append({
                          "index": {"byteStart": s, "byteEnd": e},
                          "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": tag}],
                      })
              return facets


def post_x(text):
      ck = os.environ.get("X_API_KEY", "").strip()
    cs = os.environ.get("X_API_SECRET", "").strip()
    at = os.environ.get("X_ACCESS_TOKEN", "").strip()
    ats = os.environ.get("X_ACCESS_SECRET", "").strip()
    if not all([ck, cs, at, ats]):
              print("[x] 認証情報が揃っていない → スキップ")
        return False
    url = "https://api.twitter.com/2/tweets"
    oauth = {
              "oauth_consumer_key": ck,
              "oauth_nonce": secrets.token_hex(16),
              "oauth_signature_method": "HMAC-SHA1",
              "oauth_timestamp": str(int(time.time())),
              "oauth_token": at,
              "oauth_version": "1.0",
    }
    params = "&".join(f"{urllib.parse.quote(k, '~')}={urllib.parse.quote(v, '~')}"
                                            for k, v in sorted(oauth.items()))
    base = "&".join(["POST", urllib.parse.quote(url, ""), urllib.parse.quote(params, "")])
    key = f"{urllib.parse.quote(cs, '~')}&{urllib.parse.quote(ats, '~')}"
    sig = base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    oauth["oauth_signature"] = sig
    header = "OAuth " + ", ".join(
              f'{urllib.parse.quote(k, "~")}="{urllib.parse.quote(v, "~")}"'
              for k, v in sorted(oauth.items()))
    try:
              req = urllib.request.Request(
                            url, data=json.dumps({"text": text}).encode(),
                            headers={"Authorization": header, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=25) as r:
                      json.loads(r.read())
                  print("[x] 投稿成功")
        return True
except urllib.error.HTTPError as e:
        print(f"[x] 失敗: {e.code} {e.read().decode()[:200]}")
        return False
except Exception as e:
        print(f"[x] 失敗: {e}")
        return False


if __name__ == "__main__":
      text = build_text()
    if not text:
              print("[post] 投稿する値下げがない。スキップ。")
        raise SystemExit(0)
    print("---- 投稿内容 ----")
    print(text)
    print(f"（{len(text)}文字）")
    print("------------------")
    ok_b = post_bluesky(text)
    ok_x = post_x(text)
    if not (ok_b or ok_x):
              print("[post] どこにも投稿できなかった（認証情報を確認）")
