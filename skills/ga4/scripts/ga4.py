#!/usr/bin/env python3
"""Read-only Google Analytics 4 client (standard library only).

  ga4.py login [--client client_secret.json]
  ga4.py properties
  ga4.py fields PROPERTY [--search text]
  ga4.py query PROPERTY [--start D --end D | --days N] [--metrics sessions,totalUsers]
                        [--dimensions sessionSourceMedium] [--limit N]
                        [--filter "eventName in sign_up,profile_completed"]...

Credentials live in ~/.config/ga4 (mode 600), outside any repo. If there is no
client.json there, the one of the gsc skill (~/.config/gsc) is used.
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

CONF = Path.home() / ".config" / "ga4"
TOKEN = CONF / "token.json"
CLIENT = CONF / "client.json"
if not CLIENT.exists() and (CONF.parent / "gsc" / "client.json").exists():
    CLIENT = CONF.parent / "gsc" / "client.json"
SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ADMIN = "https://analyticsadmin.googleapis.com/v1beta"
DATA = "https://analyticsdata.googleapis.com/v1beta"
LOGIN_TIMEOUT = 540
PAGE = 100000
TIME_DIMS = ("date", "yearWeek", "isoYearIsoWeek", "yearMonth", "year")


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
        sys.exit("Not logged in. Run: ga4.py login")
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
    return http(path, json.dumps(body).encode() if body is not None else None,
                headers)


def prop(value):
    pid = value.removeprefix("properties/")
    if not pid.isdigit():
        sys.exit("PROPERTY must be the numeric id shown by: ga4.py properties")
    return pid


def properties(args):
    token = ""
    while True:
        qs = urllib.parse.urlencode({"pageSize": 200, "pageToken": token})
        r = api(f"{ADMIN}/accountSummaries?{qs}")
        for a in r.get("accountSummaries", []):
            for p in a.get("propertySummaries", []):
                print(f"{p['property'].split('/')[1]}\t{p['displayName']}\t"
                      f"(account: {a['displayName']})")
        token = r.get("nextPageToken", "")
        if not token:
            return


def fields(args):
    r = api(f"{DATA}/properties/{prop(args.property)}/metadata")
    needle = (args.search or "").lower()
    for kind in ("dimensions", "metrics"):
        for f in r.get(kind, []):
            line = f"{kind[:-1]}\t{f['apiName']}\t{f['uiName']}"
            if needle in line.lower():
                print(line)


def parse_filter(text):
    parts = text.split(None, 2)
    if len(parts) != 3:
        sys.exit(f'Bad filter "{text}". Use: "dimension operator value"')
    name, op, value = parts
    match = {"contains": "CONTAINS", "equals": "EXACT", "beginsWith": "BEGINS_WITH",
             "includingRegex": "PARTIAL_REGEXP"}
    negated = {"notContains": "contains", "notEquals": "equals",
               "excludingRegex": "includingRegex", "notIn": "in"}
    base = negated.get(op, op)
    if base == "in":
        f = {"inListFilter": {"values": [v.strip() for v in value.split(",")]}}
    elif base in match:
        f = {"stringFilter": {"matchType": match[base], "value": value}}
    else:
        sys.exit(f"Unknown operator {op}. Use: "
                 + ", ".join([*match, "in", *negated]))
    expr = {"filter": {"fieldName": name, **f}}
    return {"notExpression": expr} if op in negated else expr


def number(text):
    try:
        return int(text)
    except ValueError:
        return float(text)


def truncation_warning(reason):
    kind = reason.get("dataTruncationType", "").replace("DATA_TRUNCATION_TYPE_", "")
    text = f"Google may lack some data for this period ({kind or 'UNSPECIFIED'})"
    spans = [f"{s.get('startDate')} to {s.get('endDate')}"
             for s in reason.get("dataTruncationDateRanges", [])]
    if spans:
        text += ": " + ", ".join(spans)
    elif reason.get("dataTruncationDate"):
        text += f": before {reason['dataTruncationDate']}"
    return text + "."


def query(args):
    pid = prop(args.property)
    if bool(args.start) != bool(args.end):
        sys.exit("Give both --start and --end, or neither.")
    if args.start:
        start, end = args.start, args.end
    else:
        last = dt.date.today() - dt.timedelta(days=2)
        start = (last - dt.timedelta(days=args.days - 1)).isoformat()
        end = last.isoformat()
    dims = [d.strip() for d in args.dimensions.split(",") if d.strip()]
    mets = [m.strip() for m in args.metrics.split(",") if m.strip()]
    body = {"dateRanges": [{"startDate": start, "endDate": end}],
            "dimensions": [{"name": d} for d in dims],
            "metrics": [{"name": m} for m in mets],
            "returnPropertyQuota": True}
    timed = next((d for d in dims if d in TIME_DIMS), None)
    first = ({"dimension": {"dimensionName": timed}} if timed
             else {"metric": {"metricName": mets[0]}, "desc": True})
    # Dimensions as tie-breakers keep paging stable.
    body["orderBys"] = [first] + [{"dimension": {"dimensionName": d}}
                                  for d in dims if d != timed]
    if args.filter:
        body["dimensionFilter"] = {
            "andGroup": {"expressions": [parse_filter(f) for f in args.filter]}}
    rows, meta, total = [], {}, 0
    while len(rows) < args.limit:
        body["offset"] = str(len(rows))
        body["limit"] = str(min(PAGE, args.limit - len(rows)))
        r = api(f"{DATA}/properties/{pid}:runReport", body)
        meta, total = r.get("metadata", {}), r.get("rowCount", 0)
        got = r.get("rows", [])
        for row in got:
            item = {d: v["value"] for d, v in zip(dims, row.get("dimensionValues", []))}
            item.update({m: number(v["value"])
                         for m, v in zip(mets, row["metricValues"])})
            rows.append(item)
        if not got or len(rows) >= total:
            break
    warnings = []
    if meta.get("subjectToThresholding"):
        warnings.append("Subject to thresholding: rows with few users may be withheld.")
    if meta.get("dataLossFromOtherRow"):
        warnings.append("Rare values were folded into an (other) row.")
    if meta.get("samplingMetadatas"):
        warnings.append("The report is based on sampled data.")
    truncated = []
    for reason in meta.get("dataTruncationReasons", []):
        if reason not in truncated:  # Google repeats the same reason
            truncated.append(reason)
    warnings += [truncation_warning(t) for t in truncated]
    restricted = meta.get("schemaRestrictionResponse", {}).get("activeMetricRestrictions", [])
    if restricted:
        names = ", ".join(m.get("metricName", "?") for m in restricted)
        warnings.append(f"This account may not see {names}; do not read zeros there as real.")
    if len(rows) < total:
        warnings.append(f"Only {len(rows)} of {total} rows shown; raise --limit.")
    out = {"property": pid, "start": start, "end": end,
           "timeZone": meta.get("timeZone"), "rowCount": total}
    if warnings:
        out["warning"] = " ".join(warnings)
    if truncated:
        out["dataTruncationReasons"] = truncated
    if restricted:
        out["activeMetricRestrictions"] = restricted
    left = r.get("propertyQuota", {}).get("tokensPerDay", {}).get("remaining")
    if left is not None:
        out["quotaTokensLeftToday"] = left
    out["rows"] = rows
    print(json.dumps(out, indent=1, ensure_ascii=False))


def positive(text):
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(required=True)
    s = sub.add_parser("login")
    s.add_argument("--client", default=str(CLIENT))
    s.set_defaults(func=login)
    s = sub.add_parser("properties")
    s.set_defaults(func=properties)
    s = sub.add_parser("fields")
    s.add_argument("property")
    s.add_argument("--search")
    s.set_defaults(func=fields)
    s = sub.add_parser("query")
    s.add_argument("property")
    s.add_argument("--start")
    s.add_argument("--end")
    s.add_argument("--days", type=positive, default=28)
    s.add_argument("--metrics", default="sessions,totalUsers")
    s.add_argument("--dimensions", default="")
    s.add_argument("--filter", action="append", default=[])
    s.add_argument("--limit", type=positive, default=1000)
    s.set_defaults(func=query)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
