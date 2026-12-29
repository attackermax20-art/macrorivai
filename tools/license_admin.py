"""CLI admin tool to generate, list, revoke, extend, and unbind Macroribai access codes.

Usage examples:
    set MACRORIBAI_LICENSE_URL=https://macroribai-license.YOURNAME.workers.dev
    set MACRORIBAI_ADMIN_SECRET=your-admin-secret
    python tools/license_admin.py create --plan 1d --count 3 --note "1-day trial"
    python tools/license_admin.py create --plan weekly --count 5 --note "Beta Batch 1"
    python tools/license_admin.py create --plan monthly --note "User #12"
    python tools/license_admin.py create --plan lifetime --note "Owner"
    python tools/license_admin.py list
    python tools/license_admin.py revoke MR-XXXX-XXXX-XXXX
    python tools/license_admin.py reset-hwid MR-XXXX-XXXX-XXXX
    python tools/license_admin.py extend MR-XXXX-XXXX-XXXX --days 30
"""
import argparse
import datetime
import json
import os
import urllib.error
import urllib.parse
import urllib.request


def _cfg(args):
    url = (args.url or os.environ.get("MACRORIBAI_LICENSE_URL") or "").strip().rstrip("/")
    secret = (args.secret or os.environ.get("MACRORIBAI_ADMIN_SECRET") or "").strip()
    if not url or not secret:
        raise SystemExit("Set MACRORIBAI_LICENSE_URL & MACRORIBAI_ADMIN_SECRET (or pass --url / --secret).")
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" and not (parsed.scheme == "http" and host in ("localhost", "127.0.0.1")):
        raise SystemExit("License server URL must use https:// (except localhost/127.0.0.1).")
    return url, secret


def _call(url, secret, path, body=None):
    req = urllib.request.Request(
        f"{url}{path}",
        data=None if body is None else json.dumps(body).encode("utf-8"),
        method="GET" if body is None else "POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {secret}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"HTTP {e.code}: {e.read().decode('utf-8', errors='replace')}")


def _fmt_ts(ts):
    if not ts:
        return "Lifetime"
    return datetime.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M")


def main():
    ap = argparse.ArgumentParser(description="Macroribai license admin CLI")
    ap.add_argument("--url", help="Cloudflare Worker base URL")
    ap.add_argument("--secret", help="Worker ADMIN_SECRET")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create", help="Generate one-time access code(s)")
    c.add_argument("--plan", default="weekly", help="Plan name (1d, 3d, weekly, monthly, lifetime, custom)")
    c.add_argument("--days", type=float, help="Custom duration in days")
    c.add_argument("--hours", type=float, help="Custom duration in hours")
    c.add_argument("--count", type=int, default=1, help="How many codes (1..50)")
    c.add_argument("--max-bots", type=int, default=0, help="Simultaneous bots cap per PC (0 = unlimited)")
    c.add_argument("--note", default="", help="Customer/batch label")

    sub.add_parser("list", help="List existing access codes")

    for act in ("revoke", "reactivate", "reset-hwid", "delete"):
        p = sub.add_parser(act, help=f"{act} a code")
        p.add_argument("code")

    e = sub.add_parser("extend", help="Add days to a code's expiry")
    e.add_argument("code")
    e.add_argument("--days", type=float, required=True)

    args = ap.parse_args()
    url, secret = _cfg(args)

    if args.cmd == "create":
        body = {
            "plan": args.plan,
            "lifetime": args.plan.lower() == "lifetime",
            "count": args.count,
            "max_bots": args.max_bots,
            "note": args.note,
        }
        if args.days is not None:
            body["days"] = args.days
        if args.hours is not None:
            body["hours"] = args.hours
        res = _call(url, secret, "/api/admin/codes", body)
        for item in res.get("created", []):
            print(f"{item['code']}  plan={item['plan']}  max_bots={item['max_bots']}  note={item['note']}")
    elif args.cmd == "list":
        res = _call(url, secret, "/api/admin/codes")
        now = int(res.get("server_time") or 0)
        for item in res.get("codes", []):
            st = "expired" if (item["status"] == "active" and item["expires_at"] and now >= item["expires_at"]) else item["status"]
            print(f"{item['code']}  {st:<8}  {item['plan']:<9}  exp={_fmt_ts(item['expires_at']):<16}  hwid={(item['bound_hwid'] or '-')[:12]}  {item['note']}")
    elif args.cmd == "extend":
        _call(url, secret, "/api/admin/action", {"action": "extend", "code": args.code, "days": args.days})
        print(f"Extended {args.code} by {args.days} day(s).")
    else:
        action = args.cmd.replace("-", "_")
        _call(url, secret, "/api/admin/action", {"action": action, "code": args.code})
        print(f"{args.cmd}: {args.code} OK")


if __name__ == "__main__":
    main()
