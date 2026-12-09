#!/usr/bin/env python3
"""Hourly Mastodon monitor for HeatMind issue reports.

Scans kwabratseur@masto.nu (public API, no Mastodon token needed) for posts
about HeatMind/MoPreCont and files a GitHub issue for every report from
another account that is not already tracked.

Scan coverage (unauthenticated):
  - the account's own posts + replies
  - #HeatMind / #MoPreCont / #mpc_heating tag timelines (local + federated)
  - thread context of every HeatMind-related post (catches replies from others)

With a Mastodon read token in MASTODON_TOKEN it additionally scans
/api/v1/mentions and /api/v2/search (fediverse-wide full text).

Usage:
  python3 tools/monitor_mastodon.py                 # scan + print only
  python3 tools/monitor_mastodon.py --auto-issue    # also file GitHub issues
                                                    # (needs GH_TOKEN / gh auth)
  python3 tools/monitor_mastodon.py --auto-issue --repo Kwabratseur/home-heating-mpc

Dedupe: an issue containing the Mastodon status id is searched before filing,
so the same report is never filed twice (works across CI runs).
"""
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

INSTANCE = "https://masto.nu"
ACCT = "kwabratseur"
DEFAULT_REPO = "Kwabratseur/home-heating-mpc"
KEYWORDS = re.compile(r"heatmind|moprecont|mpc_heating", re.I)
CRITICAL = re.compile(
    r"couldn'?t get|not working|doesn'?t work|error|bug|crash|exception|"
    r"traceback|TypeError|AttributeError|KeyError|mislukt|werkt niet|"
    r"not set up|failed|help|kapot|error in|warning", re.I)
# tokens from a report that are worth grepping the code base for:
# quoted strings first (error messages, log lines), then dotted/underscored
# identifiers and exception names — generic words are useless
QUOTED = re.compile(r"[\"'`]([^\"'`]{6,120})[\"'`]")
# log-message-like phrases ("house_gen renderen mislukt", "not set up yet")
PHRASE = re.compile(r"\b[a-z][a-z0-9_]*(?: [a-z0-9_.]+){2,5}\b")
TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{7,}")
STOPWORDS = {
    "temperature", "heatmind", "homeassistant", "home assistant", "moprecont",
    "dashboard", "integration", "settings", "devices", "services", "sensor",
    "restart", "warning", "syncworker", "custom_components", "mpc_heating",
    "https", "display", "status", "sensor.mpc_heating_status",
}


def report_tokens(report_text):
    """Best grep keys first: quoted strings, then log-like phrases, then identifiers."""
    quoted = [q.strip() for q in QUOTED.findall(report_text) if len(q.strip()) >= 6]
    phrases = [p.strip() for p in PHRASE.findall(report_text)
               if not any(w in STOPWORDS for w in p.lower().split())]
    idents = [t for t in TOKEN.findall(report_text)
              if ("_" in t or "." in t or t.endswith("Error")) and t.lower() not in STOPWORDS]
    out = []
    for group in (quoted, phrases, idents):
        out += sorted(set(group), key=len, reverse=True)
    return list(dict.fromkeys(out))

STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          ".mastodon_monitor_state.json")

# ---------------------------------------------------------------------------
# Categorization: every auto-filed issue gets type + priority + area labels.
# Order matters: first matching rule wins per dimension.
CRASH = re.compile(r"traceback|TypeError|AttributeError|KeyError|ValueError|"
                   r"Error\\?\(|can't be awaited|crash|mislukt|exception", re.I)
BLOCKED = re.compile(r"couldn'?t get|not working|doesn'?t work|not set up|"
                     r"won'?t work|failed to|kan niet|werkt niet", re.I)
AREAS = [
    (re.compile(r"scan|discover", re.I), "area: discovery"),
    (re.compile(r"price|tariff|kwh|gas|electricity|euro|£|\\$|currency", re.I), "area: tariffs"),
    (re.compile(r"plant|heat source|warmtepomp|boiler|verwarming|heat pump|dhw|tank|water", re.I), "area: plant"),
    (re.compile(r"hot water|dhw|tank|boiler", re.I), "area: dhw"),
    (re.compile(r"\\bev\\b|electric car|charg", re.I), "area: ev"),
    (re.compile(r"holiday|vacation|away|calendar", re.I), "area: holidays"),
    (re.compile(r"solar|pv|\\bbattery\\b|export|feed.?in", re.I), "area: solar"),
    (re.compile(r"translat|currency|decimal|comma|language|english|dutch|€", re.I), "area: ui-i18n"),
    (re.compile(r"room|climate|sensor|setup|config", re.I), "area: setup-ux"),
]


def classify(report_text):
    """Return (labels, priority_note) for a report: type + priority + area."""
    t = report_text.lower()
    labels = ["mastodon"]
    if CRASH.search(t):
        labels += ["bug", "priority: critical"]
    elif BLOCKED.search(t):
        labels += ["bug", "priority: high"]
    elif re.search(r"would like|want to|feature|suggestion|wish", t):
        labels += ["feature", "priority: medium"]
    elif re.search(r"not sure|unclear|confusing|docs|help|question", t):
        labels += ["docs", "priority: medium"]
    else:
        labels += ["bug", "priority: high"]
    for rx, area in AREAS:
        if rx.search(t):
            labels.append(area)
            break
    return labels


def get(url):
    token = os.environ.get("MASTODON_TOKEN")
    req = urllib.request.Request(url, headers={"User-Agent": "heatmind-monitor/1.0"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    return json.load(urllib.request.urlopen(req, timeout=30))


def text(h):
    t = re.sub(r"<[^>]+>", " ", h or "")
    return html.unescape(re.sub(r"\s+", " ", t)).strip()


def acct_label(a):
    host = a.get("url", "").split("/")[2] if a.get("url") else ""
    return f"@{a['acct']}" + (f" ({host})" if host and host != INSTANCE[8:] else "")


def scan_status(s, seen):
    """Return the status dict if it is a critical report from another account."""
    if s["id"] in seen:
        return None
    seen.add(s["id"])
    t = text(s.get("content", ""))
    if not KEYWORDS.search(t):
        return None
    if s["account"]["acct"] == ACCT:
        return None
    if not CRITICAL.search(t):
        return None
    s["_text"] = t
    return s


def collect(token=None):
    seen, reports = set(), []
    me = get(f"{INSTANCE}/api/v1/accounts/lookup?acct={ACCT}")

    url = f"{INSTANCE}/api/v1/accounts/{me['id']}/statuses?limit=40&exclude_reblogs=true"
    posts = []
    while url and len(posts) < 200:
        d = get(url)
        posts += d
        url = (f"{INSTANCE}/api/v1/accounts/{me['id']}/statuses"
               f"?limit=40&exclude_reblogs=true&max_id={d[-1]['id']}") if d else None
    for s in posts:
        r = scan_status(s, seen)
        if r:
            reports.append(r)
        elif KEYWORDS.search(text(s.get("content", ""))):
            try:
                ctx = get(f"{INSTANCE}/api/v1/statuses/{s['id']}/context")
                for side in ("ancestors", "descendants"):
                    for x in ctx.get(side, []):
                        r = scan_status(x, seen)
                        if r:
                            reports.append(r)
            except Exception:
                pass

    for tag in ("HeatMind", "MoPreCont", "mpc_heating"):
        for local in (True, False):
            try:
                q = urllib.parse.urlencode({"limit": 40, "local": str(local).lower()})
                for s in get(f"{INSTANCE}/api/v1/timelines/tag/{tag}?{q}"):
                    r = scan_status(s, seen)
                    if r:
                        reports.append(r)
            except Exception:
                pass

    if token:
        try:
            for m in get(f"{INSTANCE}/api/v1/mentions?limit=40"):
                r = scan_status(m, seen)
                if r:
                    reports.append(r)
        except Exception:
            pass
        try:
            q = urllib.parse.urlencode({"q": "heatmind", "type": "statuses", "limit": 40})
            for s in get(f"{INSTANCE}/api/v2/search?{q}").get("statuses", []):
                r = scan_status(s, seen)
                if r:
                    reports.append(r)
        except Exception:
            pass
    return me, reports


def already_tracked(repo, status_id):
    out = subprocess.run(
        ["gh", "issue", "list", "--repo", repo, "--state", "all", "--limit", "200",
         "--json", "number,title,body"],
        capture_output=True, text=True)
    if out.returncode != 0:
        return None
    for issue in json.loads(out.stdout or "[]"):
        if status_id in (issue.get("body") or "") or status_id in issue["title"]:
            return issue["number"]
    return None


def involved_code(report_text, root):
    """Grep the repo for distinctive tokens from the report; return file:line hits."""
    hits, seen_files = [], set()
    for tok in report_tokens(report_text):
        if tok.lower().startswith(("http", "https", "www.")):
            continue
        out = subprocess.run(
            ["grep", "-rn", "--include=*.py", "--include=*.js", "-m", "3",
             "-F", tok, os.path.join(root, "custom_components")],
            capture_output=True, text=True)
        for line in out.stdout.splitlines():
            path = line.split(":", 2)[0]
            rel = os.path.relpath(path, root)
            if rel not in seen_files and len(hits) < 8:
                seen_files.add(rel)
                hits.append(f"{rel}: {line.split(':', 2)[2].strip()[:120]}")
    return hits or ["(no direct hits in custom_components — likely frontend (heatmind-dashboard), config flow, or HACS-side)"]


def fix_evidence(report_text, root):
    """git log -S for the most distinctive quoted/identifier token: is a fix committed?"""
    for tok in report_tokens(report_text)[:5]:
        if len(tok) < 8:
            continue
        out = subprocess.run(["git", "-C", root, "log", "--oneline", "-3",
                              "-S", tok, "--", "custom_components"],
                             capture_output=True, text=True)
        if out.returncode == 0 and out.stdout.strip():
            return f"`git log -S '{tok}'` shows commits touching this string:\n" + \
                   "\n".join("  " + l for l in out.stdout.strip().splitlines())
    return ""


def file_issue(repo, report, root):
    sid = report["id"]
    existing = already_tracked(repo, sid)
    if existing:
        print(f"  already tracked as #{existing}, skipping")
        return existing
    labels = classify(report["_text"])
    body = f"""## Mastodon report (auto-filed by hourly monitor)

- **Reporter:** {acct_label(report['account'])}
- **Posted:** {report['created_at']}
- **Source:** {report['url']} (status id `{sid}`)
- **Visibility:** {report.get('visibility')}

### Report

> {report['_text']}

### Involved code (auto-grep of this repo for tokens from the report)

```
{chr(10).join(involved_code(report['_text'], root)) or '(no direct hits — likely frontend/HACS or config-side)'}
```

### Fix evidence in git history

{fix_evidence(report['_text'], root) or '_No commit references the reported string yet — likely unfixed._'}

### Categorization (auto)

Labels applied on filing: `{labels}` — see the issue labels for priority/type/area.

### Possible solution

Triage: reproduce from the report, check the files above first; if the error
string appears in `git log -S` output above, verify the fix is released and
reply to the reporter with the version to update to.

---
_Automated report from `tools/monitor_mastodon.py` (hourly workflow). Dedupe key: status id `{sid}`._
"""
    title = f"Mastodon report {acct_label(report['account'])}: {report['_text'][:70]}"
    tf, bf = "/tmp/mastodon-issue-title.txt", "/tmp/mastodon-issue-body.md"
    with open(tf, "w") as f:
        f.write(title)
    with open(bf, "w") as f:
        f.write(body)
    out = subprocess.run(
        ["gh", "issue", "create", "--repo", repo, "--title", open(tf).read().strip(),
         "--body-file", bf] + sum([["--label", l] for l in labels], []),
        capture_output=True, text=True)
    print(f"  labels: {', '.join(labels)}")
    if out.returncode != 0:
        print(f"  FAILED to file issue: {out.stderr.strip()}", file=sys.stderr)
        return None
    url = out.stdout.strip()
    num = url.rstrip("/").split("/")[-1]
    print(f"  filed issue #{num}: {url}")
    return num


def main():
    auto_issue = "--auto-issue" in sys.argv
    repo = DEFAULT_REPO
    if "--repo" in sys.argv:
        repo = sys.argv[sys.argv.index("--repo") + 1]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    me, reports = collect(os.environ.get("MASTODON_TOKEN"))
    print(f"# scanned {acct_label(me)} (last status {me['last_status_at']}): "
          f"{len(reports)} critical report(s) from others")
    for r in reports:
        print(f"[{r['created_at'][:16]}] {acct_label(r['account'])} id={r['id']}")
        print(f"    {r['_text'][:300]}")
        if auto_issue:
            file_issue(repo, r, root)
        print()

    # local state file (best-effort dedupe for local runs; CI dedupes via issues)
    try:
        state = {}
        if os.path.exists(STATE_FILE):
            state = json.load(open(STATE_FILE))
        for r in reports:
            state[r["id"]] = r["created_at"]
        json.dump(state, open(STATE_FILE, "w"), indent=1)
    except Exception:
        pass


if __name__ == "__main__":
    main()
