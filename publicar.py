"""Publica en Instagram los contenedores de schedule.json cuya hora llegó. Solo biblioteca estándar."""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

GRAPH = os.getenv("IG_GRAPH_HOST", "https://graph.instagram.com")
GH = os.getenv("GITHUB_API_URL", "https://api.github.com")
VER = os.getenv("IG_API_VERSION", "v25.0")
TOKEN = os.getenv("IG_ACCESS_TOKEN", "")
USER = os.getenv("IG_USER_ID", "")
REPO = os.getenv("GITHUB_REPOSITORY", "")
GH_TOKEN = os.getenv("GITHUB_TOKEN", "")
LOOKAHEAD = int(os.getenv("LOOKAHEAD_MINUTES", "0") or 0)


def now():
    return datetime.now(timezone.utc)


def parse(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http(method, url, params=None, body=None, headers=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw.decode(errors="replace")[:300]}


def ig(method, path, params):
    p = dict(params, access_token=TOKEN)
    url = f"{GRAPH}/{VER}/{path}"
    if method == "GET":
        code, d = http("GET", url, p)
    else:
        code, d = http("POST", url, body=urllib.parse.urlencode(p).encode(),
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
    if code >= 400:
        err = d.get("error", {}) if isinstance(d, dict) else {}
        raise RuntimeError(err.get("error_user_msg") or err.get("message") or str(d)[:300])
    return d


def gh(method, path, body=None):
    headers = {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    return http(method, f"{GH}/repos/{REPO}/{path}", body=data, headers=headers)


def load():
    code, d = gh("GET", "contents/schedule.json")
    if code == 404:
        return {"items": []}, None
    if code >= 400:
        raise RuntimeError(f"No pude leer schedule.json: {d}")
    return json.loads(base64.b64decode(d["content"])), d["sha"]


def save_changes(changes):
    """Aplica los cambios por id sobre la versión más nueva (la app puede escribir al mismo tiempo)."""
    for _ in range(5):
        data, sha = load()
        for it in data.get("items", []):
            if it.get("id") in changes:
                it.update(changes[it["id"]])
        body = {"message": "Estado de publicaciones",
                "content": base64.b64encode(json.dumps(data, indent=2, ensure_ascii=False).encode()).decode()}
        if sha:
            body["sha"] = sha
        code, d = gh("PUT", "contents/schedule.json", body)
        if code < 300:
            return
        if code not in (409, 422):
            raise RuntimeError(f"No pude guardar schedule.json: {d}")
        time.sleep(2)
    raise RuntimeError("No pude guardar schedule.json (conflictos repetidos)")


def publish_one(it):
    st = ig("GET", it["container_id"], {"fields": "status_code,status"})
    code = st.get("status_code")
    if code == "PUBLISHED":
        return {"status": "published", "published_at": iso(now())}
    if code == "IN_PROGRESS":
        return None                                    # Instagram todavía procesa: próxima vuelta
    if code == "EXPIRED":
        return {"status": "error", "error": "El contenedor venció (pasaron más de 24 h desde la subida)."}
    if code == "ERROR":
        return {"status": "error", "error": f"Instagram no pudo procesar el video: {st.get('status')}"}
    media = ig("POST", f"{USER}/media_publish", {"creation_id": it["container_id"]})["id"]
    link = ""
    try:
        link = ig("GET", media, {"fields": "permalink"}).get("permalink", "")
    except Exception:
        pass
    return {"status": "published", "media_id": media, "permalink": link, "published_at": iso(now())}


def main():
    if not (TOKEN and USER and REPO and GH_TOKEN):
        print("Faltan IG_ACCESS_TOKEN / IG_USER_ID (secrets del repo).")
        return 1
    data, _ = load()
    limit = now() + timedelta(minutes=LOOKAHEAD)
    due = sorted((it for it in data.get("items", []) if it.get("status") == "ready"
                  and parse(it["publish_at"]) <= limit), key=lambda it: it["publish_at"])
    print(f"{len(due)} publicación(es) para ahora.")
    failures = 0
    for it in due:
        wait = (parse(it["publish_at"]) - now()).total_seconds()
        if wait > 0:
            time.sleep(wait)
        # volver a leer: la app pudo cancelarla o cambiarle la hora mientras tanto
        fresh, _ = load()
        cur = next((x for x in fresh.get("items", []) if x.get("id") == it["id"]), None)
        if not cur or cur.get("status") != "ready" or parse(cur["publish_at"]) > now() + timedelta(seconds=30):
            print(f"{it['id']}: cambió en la app, se saltea.")
            continue
        try:
            change = publish_one(cur)
        except Exception as e:
            failures += 1
            change = {"status": "error", "error": str(e)[:300]}
        if change:
            change["updated_at"] = iso(now())
            save_changes({it["id"]: change})
            print(f"{it['id']}: {change['status']}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
