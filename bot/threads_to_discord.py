#!/usr/bin/env python3
"""把自己 Threads 帳號的新貼文轉貼到 Discord 頻道（webhook）。

由 GitHub Actions 定時執行。只用 Python 標準函式庫，加上 cryptography（加密存放權杖）。

需要的環境變數（放在 GitHub Secrets）：
  THREADS_ACCESS_TOKEN   Threads 使用者存取權杖（短期或長期都可以，程式會自己換成長期並續期）
  THREADS_APP_SECRET     Threads 應用程式密鑰（換長期權杖用，也用來加密存放權杖）
  DISCORD_WEBHOOK_URL    Discord 頻道的 webhook 網址

可選的環境變數（放在 GitHub Variables）：
  DISCORD_MESSAGE        每則轉貼上方的文字，例如「<@&角色ID> 米凱發新串文了！」。預設不加。
  DISCORD_EMBED_TITLE    卡片標題，預設「Threads 新貼文」。
  INCLUDE_REPOSTS        轉發別人的貼文要不要也貼，預設 false。
  INCLUDE_QUOTES         引用別人的貼文要不要貼，預設 true。

執行時用的：
  STATE_FILE             狀態檔路徑（記住貼過哪些、加密後的權杖）。
  POST_LATEST            "true" 時，把最新一篇貼到 Discord，用來測試（就算已經貼過）。
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.fernet import Fernet, InvalidToken

API_HOST = os.environ.get("THREADS_API_HOST", "https://graph.threads.com")
API_VERSION = "v1.0"
FETCH_LIMIT = 10           # 每次看最新幾篇
SEEN_KEEP = 200            # 記住最近幾篇的 id
REFRESH_AFTER_DAYS = 7     # 權杖多久續期一次（官方：滿 24 小時後、60 天到期前都可以續）
WARN_IF_EXPIRES_IN_DAYS = 10
MAX_IMAGES = 4             # Discord 一則訊息最多同時顯示 4 張圖
USER_AGENT = "threads-dc-bot/1.0"


class FatalError(Exception):
    """要讓這次執行失敗、並在 GitHub 上顯示的錯誤。"""


# ---------- 小工具 ----------

def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_time(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    # Threads 的格式像 2026-12-23T08:00:00+0000
    v = value.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    if len(v) >= 5 and (v[-5] in "+-") and v[-3] != ":":
        v = v[:-2] + ":" + v[-2:]
    try:
        t = dt.datetime.fromisoformat(v)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return t


def env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "y", "on")


def log(msg: str) -> None:
    print(msg, flush=True)


def gh_warning(msg: str) -> None:
    # GitHub Actions 會把這種格式顯示成黃色警告
    print(f"::warning::{msg}", flush=True)


# ---------- HTTP ----------

def http_json(method: str, url: str, params: dict | None = None,
              body: dict | None = None, headers: dict | None = None,
              retries: int = 3) -> tuple[int, dict]:
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    data = None
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"

    last_exc: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as e:
            raw = e.read()
            status = e.code
        except (urllib.error.URLError, TimeoutError) as e:
            last_exc = e
            time.sleep(2 * (attempt + 1))
            continue

        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            payload = {"_raw": raw[:500].decode("utf-8", "replace")}

        # Discord 限流：照它說的秒數等
        if status == 429:
            wait = float(payload.get("retry_after", 2)) if isinstance(payload, dict) else 2
            time.sleep(min(wait, 30) + 0.5)
            continue
        if status >= 500 and attempt < retries - 1:
            time.sleep(2 * (attempt + 1))
            continue
        return status, payload

    raise FatalError(f"連不上 {urllib.parse.urlsplit(url).netloc}：{last_exc}")


def threads_get(path: str, token: str, params: dict | None = None) -> dict:
    p = dict(params or {})
    p["access_token"] = token
    url = f"{API_HOST}/{API_VERSION}/{path.lstrip('/')}"
    status, payload = http_json("GET", url, params=p)
    if status != 200:
        err = payload.get("error", {}) if isinstance(payload, dict) else {}
        code = err.get("code")
        message = err.get("message", payload)
        if code == 190 or status == 401:
            raise FatalError(
                "Threads 權杖失效或過期（錯誤 190）。請照設定說明「重新產生權杖」那一步，"
                "產生新權杖後更新 GitHub Secret THREADS_ACCESS_TOKEN。"
                f" 原始訊息：{message}")
        raise FatalError(f"Threads API 回傳錯誤 {status}：{message}")
    return payload


# ---------- 權杖 ----------

def fernet_for(app_secret: str) -> Fernet:
    key = hashlib.sha256(b"threads-dc-bot:" + app_secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def exchange_for_long_lived(short_token: str, app_secret: str) -> tuple[str, int] | None:
    """短期權杖換長期（約 60 天）。如果本來就是長期權杖，這一步會失敗，回傳 None。"""
    status, payload = http_json("GET", f"{API_HOST}/access_token", params={
        "grant_type": "th_exchange_token",
        "client_secret": app_secret,
        "access_token": short_token,
    })
    if status == 200 and payload.get("access_token"):
        return payload["access_token"], int(payload.get("expires_in", 0) or 0)
    return None


def refresh_long_lived(token: str) -> tuple[str, int] | None:
    status, payload = http_json("GET", f"{API_HOST}/refresh_access_token", params={
        "grant_type": "th_refresh_token",
        "access_token": token,
    })
    if status == 200 and payload.get("access_token"):
        return payload["access_token"], int(payload.get("expires_in", 0) or 0)
    err = payload.get("error", {}) if isinstance(payload, dict) else {}
    gh_warning(f"權杖續期失敗：{err.get('message', payload)}（下次執行會再試）")
    return None


def get_token(state: dict, secret_token: str, app_secret: str) -> str:
    f = fernet_for(app_secret)
    secret_hash = hashlib.sha256(secret_token.encode("utf-8")).hexdigest()
    token: str | None = None
    stored: str | None = None

    # 狀態裡有加密的權杖、而且 Secret 沒被換過 → 用狀態裡的（它會一直被續期）
    if state.get("token_enc") and state.get("secret_token_hash") == secret_hash:
        try:
            token = f.decrypt(state["token_enc"].encode("ascii")).decode("utf-8")
            stored = token
        except InvalidToken:
            gh_warning("解不開存放的權杖（可能換過應用程式密鑰），改用 Secret 裡的權杖。")
            token = None

    if token is None:
        log("使用 GitHub Secret 裡的權杖，嘗試換成長期權杖……")
        exchanged = exchange_for_long_lived(secret_token, app_secret)
        if exchanged:
            token, expires_in = exchanged
            log("已換成長期權杖。")
        else:
            token, expires_in = secret_token, 0
            log("沒有換（可能本來就是長期權杖），直接使用。")
        state["secret_token_hash"] = secret_hash
        state["token_refreshed_at"] = now_utc().isoformat()
        state["token_expires_at"] = (
            (now_utc() + dt.timedelta(seconds=expires_in)).isoformat() if expires_in else None)

    # 定期續期
    refreshed_at = parse_time(state.get("token_refreshed_at"))
    if refreshed_at is None or now_utc() - refreshed_at > dt.timedelta(days=REFRESH_AFTER_DAYS):
        result = refresh_long_lived(token)
        if result:
            token, expires_in = result
            state["token_refreshed_at"] = now_utc().isoformat()
            state["token_expires_at"] = (
                (now_utc() + dt.timedelta(seconds=expires_in)).isoformat() if expires_in else None)
            log("權杖已續期。")

    expires_at = parse_time(state.get("token_expires_at"))
    if expires_at and expires_at - now_utc() < dt.timedelta(days=WARN_IF_EXPIRES_IN_DAYS):
        gh_warning(f"Threads 權杖將在 {expires_at:%Y-%m-%d} 到期，而且續期一直沒成功，請重新產生權杖。")

    # 權杖有變才重新加密，紀錄檔沒變就不用每次存
    if token != stored:
        state["token_enc"] = f.encrypt(token.encode("utf-8")).decode("ascii")
    return token


# ---------- 讀 Threads ----------

POST_FIELDS = ",".join([
    "id", "media_type", "media_url", "thumbnail_url", "permalink", "text",
    "timestamp", "username", "is_quote_post", "children",
])


def fetch_recent_posts(token: str) -> list[dict]:
    payload = threads_get("me/threads", token, {"fields": POST_FIELDS, "limit": FETCH_LIMIT})
    return payload.get("data", []) or []


def child_images(post: dict, token: str) -> list[str]:
    urls: list[str] = []
    children = (post.get("children") or {}).get("data", []) or []
    for child in children[:MAX_IMAGES]:
        cid = child.get("id")
        if not cid:
            continue
        try:
            c = threads_get(cid, token, {"fields": "media_type,media_url,thumbnail_url"})
        except FatalError as e:
            gh_warning(f"讀不到輪播裡的一張圖：{e}")
            continue
        url = c.get("thumbnail_url") if c.get("media_type") == "VIDEO" else c.get("media_url")
        if url:
            urls.append(url)
    return urls


# ---------- 貼到 Discord ----------

def build_discord_payload(post: dict, token: str) -> dict:
    username = post.get("username") or ""
    permalink = post.get("permalink") or (
        f"https://www.threads.com/@{username}" if username else "https://www.threads.com/")
    text = (post.get("text") or "").strip()
    media_type = post.get("media_type") or "TEXT_POST"

    notes = []
    if media_type == "VIDEO":
        notes.append("▶ 影片，點標題到 Threads 觀看")
    if media_type == "AUDIO":
        notes.append("🔊 音訊，點標題到 Threads 收聽")
    if post.get("is_quote_post"):
        notes.append("💬 引用了另一則貼文")
    description = text
    if notes:
        description = (description + "\n\n" if description else "") + "\n".join(notes)
    if len(description) > 4000:
        description = description[:3990] + "…"

    images: list[str] = []
    if media_type == "IMAGE" and post.get("media_url"):
        images = [post["media_url"]]
    elif media_type == "VIDEO" and post.get("thumbnail_url"):
        images = [post["thumbnail_url"]]
    elif media_type == "CAROUSEL_ALBUM":
        images = child_images(post, token)

    embed: dict = {
        "title": os.environ.get("DISCORD_EMBED_TITLE") or "Threads 新貼文",
        "url": permalink,
        "color": 0x1A1A1A,
        "footer": {"text": "Threads"},
    }
    if description:
        embed["description"] = description
    if username:
        embed["author"] = {"name": f"@{username}", "url": f"https://www.threads.com/@{username}"}
    ts = parse_time(post.get("timestamp"))
    if ts:
        embed["timestamp"] = ts.astimezone(dt.timezone.utc).isoformat()

    embeds = [embed]
    if images:
        embed["image"] = {"url": images[0]}
        # 同一個 url 的多個 embed，Discord 會合併成一組多圖
        for extra in images[1:MAX_IMAGES]:
            embeds.append({"url": permalink, "image": {"url": extra}})

    payload: dict = {"embeds": embeds}
    message = (os.environ.get("DISCORD_MESSAGE") or "").strip()
    if message:
        payload["content"] = message
        # 只有你自己設定的這段文字可以提及角色或 @everyone；貼文內容不會提及任何人
        payload["allowed_mentions"] = {"parse": ["roles", "everyone", "users"]}
    else:
        payload["allowed_mentions"] = {"parse": []}
    return payload


def send_to_discord(webhook_url: str, payload: dict) -> None:
    status, resp = http_json("POST", webhook_url, params={"wait": "true"}, body=payload)
    if status not in (200, 204):
        if status in (401, 404):
            raise FatalError("Discord webhook 網址無效或被刪除了，請重建 webhook 並更新 DISCORD_WEBHOOK_URL。")
        raise FatalError(f"Discord 回傳錯誤 {status}：{resp}")


# ---------- 狀態 ----------

def load_state(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}
    except ValueError:
        gh_warning("狀態檔壞掉了，重新開始記錄。")
        return {}


def save_state(path: str, state: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def should_forward(post: dict) -> bool:
    mt = post.get("media_type")
    if mt == "REPOST_FACADE" and not env_bool("INCLUDE_REPOSTS", False):
        return False
    if post.get("is_quote_post") and not env_bool("INCLUDE_QUOTES", True):
        return False
    return True


# ---------- 主流程 ----------

def run() -> int:
    secret_token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    app_secret = os.environ.get("THREADS_APP_SECRET", "").strip()
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    state_file = os.environ.get("STATE_FILE", "state/state.json")
    post_latest = env_bool("POST_LATEST", False)

    missing = [n for n, v in (("THREADS_ACCESS_TOKEN", secret_token),
                              ("THREADS_APP_SECRET", app_secret),
                              ("DISCORD_WEBHOOK_URL", webhook_url)) if not v]
    if missing:
        if os.environ.get("GITHUB_EVENT_NAME") == "schedule":
            # 還沒設定完成時，定時執行先安靜跳過，不要每 30 分鐘寄失敗通知
            gh_warning("GitHub Secrets 還沒填完（" + "、".join(missing) + "），這次先跳過。")
            return 0
        raise FatalError("GitHub Secrets 還沒填：" + "、".join(missing))
    if not webhook_url.startswith("https://"):
        raise FatalError("DISCORD_WEBHOOK_URL 看起來不是 webhook 網址（應該以 https:// 開頭）。")

    state = load_state(state_file)
    state.setdefault("version", 1)
    seen: list[str] = list(state.get("seen_ids", []))
    seen_set = set(seen)
    first_run = not state.get("initialized_at")

    def mark_seen(pid: str) -> None:
        if pid and pid not in seen_set:
            seen.insert(0, pid)
            seen_set.add(pid)

    try:
        token = get_token(state, secret_token, app_secret)
        posts = fetch_recent_posts(token)
        log(f"讀到最新 {len(posts)} 篇貼文。")

        if post_latest:
            candidates = [p for p in posts if should_forward(p)]
            if not candidates:
                log("測試模式：找不到可以貼的貼文。")
            else:
                latest = candidates[0]
                send_to_discord(webhook_url, build_discord_payload(latest, token))
                mark_seen(latest.get("id", ""))  # 避免同一次又當成新貼文再貼一次
                log(f"測試模式：已把最新一篇（{latest.get('permalink', latest.get('id'))}）貼到 Discord。")

        if first_run:
            for p in posts:
                mark_seen(p.get("id", ""))
            state["initialized_at"] = now_utc().isoformat()
            log("第一次執行：已記住目前的貼文，之後發的新貼文才會轉貼。")
        else:
            initialized_at = parse_time(state.get("initialized_at"))
            new_posts = []
            for p in posts:
                pid = p.get("id", "")
                if not pid or pid in seen_set:
                    continue
                ts = parse_time(p.get("timestamp"))
                if initialized_at and ts and ts < initialized_at:
                    mark_seen(pid)  # 開始記錄之前的舊貼文，不貼
                    continue
                new_posts.append(p)

            # 由舊到新貼
            new_posts.sort(key=lambda p: parse_time(p.get("timestamp")) or now_utc())
            for p in new_posts:
                if should_forward(p):
                    send_to_discord(webhook_url, build_discord_payload(p, token))
                    log(f"已轉貼：{p.get('permalink', p.get('id'))}")
                    time.sleep(1)
                else:
                    log(f"略過（轉發或引用）：{p.get('id')}")
                mark_seen(p.get("id", ""))
            if not new_posts:
                log("沒有新貼文。")

    finally:
        # 就算中途出錯，已經貼過的也要記住，避免下次重複貼
        state["seen_ids"] = seen[:SEEN_KEEP]
        save_state(state_file, state)
    return 0


def main() -> int:
    try:
        return run()
    except FatalError as e:
        print(f"::error::{e}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
