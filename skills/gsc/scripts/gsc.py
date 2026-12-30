#!/usr/bin/env python3
"""Read-only Google Search Console client (standard library only).

  gsc.py login [--client client_secret.json]
  gsc.py sites
  gsc.py query SITE [--start D --end D | --days N] [--dimensions query,page]
                    [--type web] [--limit N] [--ai]
                    [--filter "page contains /blog/"]...
  gsc.py inspect SITE URL [URL ...]

Credentials live in ~/.config/gsc (mode 600), outside any repo.
"""
import argparse
import base64
import contextlib
import datetime as dt
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: no lock, do not run a login next to a query there
    fcntl = None

CONF = Path.home() / ".config" / "gsc"
TOKEN = CONF / "token.json"
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/webmasters/v3"
INSPECT = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
LOGIN_TIMEOUT = 540


def http(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code}: {e.read().decode(errors='replace')}")


@contextlib.contextmanager
def token_lock():
    """Let one process at a time change the token file."""
    CONF.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(CONF / "token.lock", "w") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def save(data):
    """Call with token_lock() held."""
    tmp = TOKEN.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    tmp.replace(TOKEN)


def load_client(path):
    try:
        return json.loads(Path(path).expanduser().read_text())["installed"]
    except FileNotFoundError:
        sys.exit(f"No OAuth client at {path}. Create one first: see the README.")
    except (KeyError, ValueError):
        sys.exit(f"{path} is not an OAuth client of type 'Desktop app'.")


def login(args):
    client = load_client(args.client)
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    result = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            ok = q.get("state") == state and ("code" in q or "error" in q)
            if ok:
                result.update(q)
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Done. You can close this tab." if ok else b"Ignored.")

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 5
    redirect = f"http://127.0.0.1:{server.server_port}"
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect,
        "response_type": "code", "scope": SCOPE, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent select_account"})
    print("Opening browser. If nothing opens, visit:\n" + url, flush=True)
    webbrowser.open(url)
    deadline = time.time() + LOGIN_TIMEOUT
    while not result and time.time() < deadline:
        server.handle_request()
    server.server_close()
    if "code" not in result:
        sys.exit("Login failed: " + result.get("error", "timed out"))
    tok = http(TOKEN_URL, urllib.parse.urlencode({
        "client_id": client["client_id"], "client_secret": client["client_secret"],
        "code": result["code"], "code_verifier": verifier,
        "grant_type": "authorization_code", "redirect_uri": redirect}).encode())
    if "refresh_token" not in tok:
        sys.exit("Google returned no refresh token.")
    with token_lock():
        save({"client_id": client["client_id"], "client_secret": client["client_secret"],
              "refresh_token": tok["refresh_token"], "access_token": tok["access_token"],
              "expires_at": time.time() + tok["expires_in"]})
    print("Login OK. Scope:", tok.get("scope"))
    if "refresh_token_expires_in" in tok:
        print("Refresh token expires in (s):", tok["refresh_token_expires_in"])


def api(path, body=None):
    if not TOKEN.exists():
        sys.exit("Not logged in. Run: gsc.py login")
    t = json.loads(TOKEN.read_text())
    if t["expires_at"] < time.time() + 60:
        with token_lock():
            # Another process may have refreshed or logged in while we waited.
            t = json.loads(TOKEN.read_text())
            if t["expires_at"] < time.time() + 60:
                new = http(TOKEN_URL, urllib.parse.urlencode({
                    "client_id": t["client_id"], "client_secret": t["client_secret"],
                    "refresh_token": t["refresh_token"],
                    "grant_type": "refresh_token"}).encode())
                t.update(access_token=new["access_token"],
                         expires_at=time.time() + new["expires_in"])
                save(t)
    headers = {"Authorization": "Bearer " + t["access_token"],
               "Content-Type": "application/json"}
    url = path if path.startswith("https://") else API + path
    return http(url, json.dumps(body).encode() if body is not None else None,
                headers)


def sites(args):
    for s in sorted(api("/sites").get("siteEntry", []), key=lambda s: s["siteUrl"]):
        print(f"{s['permissionLevel']}\t{s['siteUrl']}")


def hides_rare_queries(dims, filters):
    """True for breakdowns that routinely lose data, such as anonymised queries.

    Grouping by page alone can lose rows too, but rarely; coverage() detects that.
    """
    used = {d.lower() for d in dims} | {f.split(None, 1)[0].lower() for f in filters}
    return "query" in used or ("page" in used and bool(used & {"country", "device"}))


def last_complete_day(path):
    """Last day Google has finished processing, or None if it does not say."""
    today = dt.date.today()
    r = api(path, {"startDate": (today - dt.timedelta(days=10)).isoformat(),
                   "endDate": today.isoformat(), "dimensions": ["date"],
                   "dataState": "all"})
    first = r.get("metadata", {}).get("firstIncompleteDate")
    return first and (dt.date.fromisoformat(first) - dt.timedelta(days=1)).isoformat()


def coverage(path, base, rows):
    """Compare the rows with the total of the same request without dimensions."""
    total = (api(path, {**base, "dimensions": []}).get("rows") or [{}])[0]
    out = {}
    for m in ("clicks", "impressions"):
        shown, full = sum(r.get(m, 0) for r in rows), total.get(m, 0)
        out[m] = {"rows": shown, "total": full,
                  "share": round(shown / full, 3) if full else None}
    return out


def inspect(args):
    results = []
    for url in args.urls:
        try:
            r = api(INSPECT, {"siteUrl": args.site, "inspectionUrl": url})
        except SystemExit as e:
            results.append({"url": url, "error": str(e)})
            continue
        r = r["inspectionResult"]
        s = r.get("indexStatusResult", {})
        item = {"url": url}
        item.update({k: s.get(k) for k in (
            "verdict", "coverageState", "lastCrawlTime", "pageFetchState",
            "robotsTxtState", "indexingState", "googleCanonical", "userCanonical")})
        item["sitemaps"] = s.get("sitemap", [])
        item["referringUrls"] = s.get("referringUrls", [])
        rich = r.get("richResultsResult", {})
        item["richResults"] = {
            "verdict": rich.get("verdict"),
            "types": [d.get("richResultType") for d in rich.get("detectedItems", [])],
            "issues": sorted({f"{i.get('severity')}: {i.get('issueMessage')}"
                              for d in rich.get("detectedItems", [])
                              for x in d.get("items", []) for i in x.get("issues", [])})}
        results.append(item)
    print(json.dumps({"site": args.site, "results": results},
                     ensure_ascii=False, indent=1))
    if all("error" in x for x in results):
        sys.exit(1)


def query(args):
    today = dt.date.today()
    path = f"/sites/{urllib.parse.quote(args.site, safe='')}/searchAnalytics/query"
    complete = None
    if not args.end or args.end >= (today - dt.timedelta(days=5)).isoformat():
        complete = last_complete_day(path)
    end = args.end or complete or (today - dt.timedelta(days=3)).isoformat()
    start = args.start or (dt.date.fromisoformat(end)
                           - dt.timedelta(days=args.days - 1)).isoformat()
    dims = [d for d in args.dimensions.split(",") if d]
    base = {"startDate": start, "endDate": end, "dimensions": dims,
            "type": args.type}
    if args.ai:
        base["scope"] = "GENERATIVE_AI"
    if args.filter:
        filters = []
        for f in args.filter:
            parts = f.split(None, 2)
            if len(parts) != 3:
                sys.exit(f"Bad --filter {f!r}; expected 'dimension operator value'")
            filters.append(dict(zip(("dimension", "operator", "expression"), parts)))
        base["dimensionFilterGroups"] = [{"filters": filters}]
    rows = []
    while len(rows) < args.limit:
        size = min(25000, args.limit - len(rows))
        page = api(path, {**base, "rowLimit": size,
                          "startRow": len(rows)}).get("rows", [])
        rows += page
        if len(page) < size:
            break
    out = {"site": args.site, "start": start, "end": end, "type": args.type,
           "ai_only": args.ai, "dimensions": dims}
    warnings = []
    if not args.ai and hides_rare_queries(dims, args.filter or []):
        warnings.append("Incomplete: Google leaves data, such as rare queries, out of "
                        "this breakdown. "
                        "Do not sum these rows as totals; pull page or country alone.")
    if complete and end > complete:
        warnings.append(f"Complete data ends on {complete}; later days are missing or partial.")
    if len(rows) == args.limit:
        warnings.append(f"Stopped at --limit {args.limit}; there may be more rows.")
    if complete:
        out["complete_through"] = complete
    if set(dims) - {"date"}:
        out["coverage"] = cov = coverage(path, base, rows)
        short = [m for m, c in cov.items() if c["rows"] < c["total"]]
        if short and not warnings:
            warnings.append(f"Rows add up to fewer {' and '.join(short)} than the total: "
                            "Google dropped rows, which it may do when grouping by page or "
                            "above 50,000 rows a day.")
    if warnings:
        out["warning"] = " ".join(warnings)
    out["rows"] = rows
    print(json.dumps(out, ensure_ascii=False, indent=1))


p = argparse.ArgumentParser(description=__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter)
sub = p.add_subparsers(required=True)
s = sub.add_parser("login")
s.add_argument("--client", default=str(CONF / "client.json"))
s.set_defaults(fn=login)
s = sub.add_parser("sites")
s.set_defaults(fn=sites)
s = sub.add_parser("query")
s.add_argument("site")
s.add_argument("--start")
s.add_argument("--end")
s.add_argument("--days", type=int, default=28)
s.add_argument("--dimensions", default="")
s.add_argument("--type", default="web")
s.add_argument("--limit", type=int, default=1000)
s.add_argument("--ai", action="store_true",
               help="only Google generative AI features")
s.add_argument("--filter", action="append",
               help="'dimension operator value', repeatable (AND)")
s.set_defaults(fn=query)
s = sub.add_parser("inspect")
s.add_argument("site")
s.add_argument("urls", nargs="+", metavar="url")
s.set_defaults(fn=inspect)

if __name__ == "__main__":
    a = p.parse_args()
    a.fn(a)
