"""bugs — the developer's side of the bug hub (Python 3, standard library only). Works the same for people and for
any AI agent (Codex, Claude Code, Cursor, Gemini CLI…): the CLI is the interface.

  bugs login --url=https://hub.example.com --key=bh_...
  bugs init [--project=] [--part=] [--test=]   (in a project: AGENTS.md section, .bughub.json; never a key)
  bugs pull [--project=] [--part=] [--status=open] [--id=] [--out=bugs]
                                             (bugs/<id>/: REPORT.md, FIX.md, report.json, images/, frames/)
  bugs next [--project=] [--part=] [--any]   (the most urgent open report that is AI-ready, pulled)
  bugs timeline <id>                         (the report's timeline as text)
  bugs fixed <id> --note=... [--commit=] [--build=] [--awaiting] [--group]
  bugs transfer <id> --to=<part> [--note=...] [--evidence=request:3]
  bugs request <id> --to=<part> --note=... [--evidence=request:3]   (the report returns to you when that part is done)
  bugs done <id> --note=... [--commit=]      (finish a request made to your part)
  bugs reject <id> --note=...                (refuse it, with the reason)
  bugs reply <id> --body=...                 (a message to the tester, in «بلاغاتي»)
  bugs released --project=<slug> --part=<part> [--note=]
  bugs open <id>
  bugs mcp                                   (a stdio MCP server with the same actions, for agents)

The personal key lives in ~/.bughub (JSON, mode 600); set BUGHUB_CONFIG to use another file.
Project defaults (project, part, test command, output folder) come from .bughub.json, found upwards from the
current folder.
"""
import argparse, json, os, re, sys, urllib.request, urllib.error, urllib.parse, webbrowser

# a Flutter screen tree can be hundreds of levels deep
sys.setrecursionlimit(20000)


def unfold(v):
    """The hub stores a part deeper than its database takes as `{"__json": "<its JSON>"}`: read back whole here."""
    if isinstance(v, dict):
        if len(v) == 1 and isinstance(v.get("__json"), str):
            try:
                return unfold(json.loads(v["__json"]))
            except ValueError:
                return v
        return {k: unfold(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unfold(x) for x in v]
    return v

CONFIG = os.environ.get("BUGHUB_CONFIG", os.path.join(os.path.expanduser("~"), ".bughub"))   # %USERPROFILE%\.bughub on Windows
VERSION = "1.0.0"
PRIORITY = {"urgent": 0, "normal": 1, "improvement": 2}


class HubError(Exception):
    pass


def utf8_console():
    """Arabic titles never crash a Windows console (cp1252, cp437…): the CLI always speaks UTF-8."""
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def die(msg, code=1):
    print("bugs: " + msg, file=sys.stderr)
    sys.exit(code)


def load():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        raise HubError("not logged in; run `bugs login --url=... --key=...`")


def project_conf():
    """.bughub.json of the project we are in (upwards from the current folder), and its folder."""
    d = os.getcwd()
    while True:
        f = os.path.join(d, ".bughub.json")
        if os.path.isfile(f):
            try:
                with open(f, encoding="utf-8") as fh:
                    return json.load(fh), d
            except (OSError, ValueError):
                return {}, d
        up = os.path.dirname(d)
        if up == d:
            return {}, None
        d = up


def call(method, path, body=None, query=None, raw=False):
    cfg = load()
    url = cfg["url"].rstrip("/") + "/api/dev/v1/" + path.lstrip("/")
    if query:
        url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v not in (None, "")})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + cfg["key"], "Accept": "application/json", "Content-Type": "application/json", **agent()})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            payload = r.read()
            return payload if raw else unfold(json.loads(payload or b"{}"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("message", "")
        except Exception:
            msg = ""
        raise HubError("server answered %d %s" % (e.code, msg))
    except urllib.error.URLError as e:
        raise HubError("cannot reach the hub: %s" % e.reason)


def download(url, dest):
    cfg = load()
    p = urllib.parse.urlparse(url)  # the link is signed for its path+query; reach it through the configured host
    full = cfg["url"].rstrip("/") + p.path + ("?" + p.query if p.query else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(full), timeout=120) as r, open(dest, "wb") as f:
            f.write(r.read())
    except (urllib.error.URLError, OSError) as e:
        print("  ! could not download %s: %s" % (os.path.basename(dest), e), file=sys.stderr)
        return False
    return True


def agent():
    """The AI agent this runs in, if any: the report's history says it was done through it."""
    for var, name in (("CLAUDECODE", "Claude Code"), ("CODEX_SANDBOX", "Codex"), ("CODEX_THREAD_ID", "Codex"), ("CURSOR_AGENT", "Cursor"), ("GEMINI_CLI", "Gemini CLI"), ("BUGS_AGENT", os.environ.get("BUGS_AGENT", ""))):
        if os.environ.get(var) and name:
            return {"X-BugHub-Agent": name}
    return {}


def cmd_login(a):
    cfg = {"url": a.url.rstrip("/"), "key": a.key}
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    try:
        os.chmod(CONFIG, 0o600)   # only the owner reads the key; Windows keeps it in the user's own folder
    except OSError:
        pass
    me = call("GET", "me")["data"]
    print("logged in as %s: %s" % (me["name"], "; ".join("%s [%s]" % (p["project"], ",".join(p["parts"])) for p in me["projects"])))


# *************** REPORT.md

def ev(e):  # evidence is {"ref": "request:3"} (or a list of refs) as the hub stores it
    return e if isinstance(e, str) else e.get("ref") if isinstance(e, dict) and e.get("ref") else json.dumps(e, ensure_ascii=False)


def js(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=2)


def fence(v, lang="", limit=6000):
    text = js(v)
    if len(text) > limit:
        text = text[:limit] + "\n… (cut; the whole value is in report.json)"
    return ["```" + lang, text.replace("```", "ˋˋˋ"), "```"]


def iso(at):
    """An ISO time with its offset, in UTC (the device says Z, the server +03:00: one zone reads in order).
    Milliseconds are kept when there are any; a value that is not a time is returned as it is."""
    if not at:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?$", str(at).strip())
    if not m:
        return str(at)
    from datetime import datetime, timedelta, timezone
    day, hh, mi, ss, frac, off = m.groups()
    us = int(((frac or "") + "000000")[:6])
    d = datetime.strptime("%s %s:%s:%s" % (day, hh, mi, ss), "%Y-%m-%d %H:%M:%S").replace(microsecond=us)
    if off and off != "Z":
        sign = 1 if off[0] == "+" else -1
        off = off[1:].replace(":", "")
        d = d - sign * timedelta(hours=int(off[:2]), minutes=int(off[2:]))
    d = d.replace(tzinfo=timezone.utc)
    return d.isoformat(timespec="milliseconds" if us else "seconds").replace("+00:00", "Z")


def build_of(r):
    ctx = r.get("context") or {}
    b = ctx.get("build_info") or {}
    return {"version": b.get("version") or ctx.get("app_version"), "build": b.get("build") or r.get("app_build"), "commit": b.get("commit") or ctx.get("commit")}


def tl_line(e):
    k = e["kind"]
    mark = ""
    if k == "request":
        mark = " ✓" if e.get("ok") else " ✗"
    title = e.get("title") or ""
    if e.get("action") == "shot" and e.get("shot"):
        # the tester's own shot: its number in the draft and the file `bugs pull` writes for it
        title = "shot #%s" % e["shot"] + (" (images/%s-%s)" % (e["file_id"], safe(e.get("file_name"))) if e.get("file_id") else "")
    head = "`%s` %s%s %s" % (iso(e.get("at")), k, mark, title)
    bits = []
    if "status" in e:
        bits.append(str(e.get("status") or "no answer"))
    if e.get("duration_ms") is not None:
        bits.append("%s ms" % e["duration_ms"])
    srv = e.get("server") or {}
    for x in (srv.get("exceptions") or [])[:2]:
        bits.append("server: %s %s at %s:%s" % (x.get("class") or "", (x.get("message") or "")[:120], x.get("file") or "?", x.get("line") or "?"))
    if srv.get("queries"):
        bits.append("%d SQL" % len(srv["queries"]))
    if e.get("server_logs"):
        bits.append("%d server log line(s)" % len(e["server_logs"]))
    if e.get("side") == "server":
        bits.append("seen on the server only")
    elif e.get("side") == "app_older":
        bits.append("this app run's, older than the app's last 50 requests (bodies from the server)")
    if k == "push":
        bits.append(", ".join("%s %s" % (s, iso(e[s + "_at"])) for s in ("sent", "received", "opened") if e.get(s + "_at")))
        if e.get("receipt") == "before_run":
            bits.append("sent before this app run (no receipt possible)")
        elif e.get("receipt") == "missing":
            bits.append("no receipt from the device (in the background the system shows it without the app's code)")
    if k in ("log", "server_log") and e.get("level"):
        bits.append(e["level"])
    if e.get("trace_id"):
        bits.append("trace " + e["trace_id"])
    line = "- " + head + (" — " + " · ".join(b for b in bits if b) if bits else "")
    return "**" + line[2:] + "**" if False else (("- **" + line[2:] + "**") if (k == "request" and not e.get("ok")) or k == "error" else line)


def exceptions_md(r):
    """The project's own exceptions: an automatic error's (with how often it happened), or the ones behind a tester's failed requests."""
    L = []
    occ = r.get("occurrences") or {}
    for x in r.get("exceptions") or []:
        auto = r.get("source") == "exception"
        L += ["", "## %s" % ("The error (the server reported it by itself)" if auto else "The error on the server"), ""]
        L.append("`%s`: %s" % (x.get("class"), js(x.get("message") or "")))
        L.append("")
        if x.get("app_file"):
            L.append("- where in the code: `%s:%s`" % (x["app_file"], x.get("app_line")))
        if (x.get("file"), x.get("line")) != (x.get("app_file"), x.get("app_line")):
            L.append("- thrown at: `%s:%s`" % (x.get("file"), x.get("line")))
        q = x.get("request") or {}
        if q:
            L.append("- request: `%s %s` → %s%s" % (q.get("method") or "GET", q.get("path") or "", q.get("status") or "?", " (trace %s)" % x["trace_id"] if x.get("trace_id") else ""))
            for k, label in (("route", "route"), ("controller", "controller"), ("view", "view file")):
                if q.get(k):
                    L.append("- %s: `%s`" % (label, q[k]))
        for k, label in (("job", "queue job"), ("command", "command"), ("schedule", "scheduled task")):
            if x.get(k):
                L.append("- %s: `%s`" % (label, x[k]))
        a = x.get("account") or {}
        if a:
            L.append("- account: %s #%s %s" % (a.get("type") or "", a.get("id") or "?", a.get("phone") or ""))
        if x.get("commit"):
            L.append("- commit: `%s`" % x["commit"])
        if occ:
            L.append("- happened %s time(s): first %s, last %s" % (occ.get("count"), iso(occ.get("first_at")), iso(occ.get("last_at"))))
        elif x.get("report_id"):
            L.append("- the automatic report of it: #%s" % x["report_id"])
        sql = x.get("sql") or {}
        if sql.get("sql"):
            L += ["", "Query:", ""] + fence(sql["sql"] + ("\n-- values: " + js(sql["bindings"]) if sql.get("bindings") else "") + ("\n-- error: " + sql["error"] if sql.get("error") else ""), "sql", 4000)
        if q.get("body"):
            L += ["", "Request body:", ""] + fence(q["body"], limit=4000)
        for p in x.get("previous") or []:
            L.append("- caused by `%s`: %s at `%s:%s`" % (p.get("class"), p.get("message"), p.get("file"), p.get("line")))
        if x.get("trace"):
            L += ["", "Stack trace:", ""] + fence("\n".join(x["trace"]), limit=12000)
        if len(occ.get("last") or []) > 1:
            L += ["", "The last times:", ""]
            L += ["- %s %s" % (iso(o.get("at")), ("`%s %s`" % ((o.get("request") or {}).get("method") or "", (o.get("request") or {}).get("path") or "")) if o.get("request") else "") for o in occ["last"]]
    return L


def md(r):
    ctx = r.get("context") or {}
    b = build_of(r)
    rd = r.get("ai_readiness") or {}
    L = ["# Bug #%d: %s" % (r["id"], r["title"] or ""), ""]
    L += ["| | |", "|---|---|"]
    L.append("| Project / part | %s / %s%s |" % (r["project"], r["part"], " (suggested: %s)" % r["suggested_part"] if r.get("suggested_part") and not r.get("part_confirmed") else ""))
    L.append("| Type / status / priority | %s / %s / %s |" % (r["type"], r["status"], r.get("priority") or "-"))
    L.append("| App | %s %s, version %s, build %s |" % (r["app"] or "-", r["platform"] or "", b["version"] or "-", b["build"] or "-"))
    L.append("| Commit (code the tester ran) | %s |" % ("`%s`" % b["commit"] if b["commit"] else "unknown"))
    if ctx.get("screen"):
        L.append("| Screen | `%s` |" % ctx["screen"])
    L.append("| Happened | %s%s%s |" % (iso(r.get("occurred_at") or r["created_at"]), ", %s min before the report" % r["happened_ago"] if r.get("happened_ago") else "", ", " + r["frequency"] if r.get("frequency") else ""))
    rep = r["reporter"]
    L.append("| Reporter | %s %s%s |" % (rep["name"] or "-", rep["phone"] or "", " (%s)" % rep["account"] if rep.get("account") else ""))
    if rd:
        L.append("| AI-readiness | %s |" % ("ready" if rd.get("ready") else "missing: " + ", ".join(rd.get("missing_labels") or rd.get("missing") or [])))
    q = r.get("request")
    if q:
        state = {"open": "OPEN — waiting for %s" % q["to"], "done": "DONE by %s" % q["to"], "rejected": "REJECTED by %s" % q["to"]}[q["status"]]
        L += ["", "**Request (%s → %s): %s**%s" % (q["from"], q["to"], state, " — done, not deployed yet" if q.get("awaiting_deploy") else ""),
              "- asked: %s%s" % (q["note"], " (evidence %s)" % ev(q["evidence"]) if q.get("evidence") else "")]
        if q.get("reply"):
            L.append("- reply: %s%s" % (q["reply"], " (commit %s)" % q["commit"] if q.get("commit") else ""))
    if r.get("needs_decision"):
        L += ["", "**Needs a decision** (the report bounced between the same two parts)."]

    L += exceptions_md(r)
    auto = r.get("source") == "exception"
    if not auto:
        L += ["", "## What the tester says"]
    for k, label in (("steps", "What they did"), ("expected", "What they expected"), ("actual", "What happened"), ("correct_text", "The correct text")):
        if r.get(k) and not auto:
            L += ["", "**%s**" % label, "", js(r[k])]

    areas = r.get("areas") or []
    if areas:
        by_id = {f["id"]: f for f in r.get("files") or []}
        L += ["", "## Selected place", "", "The tester pointed at this part of the page: start there."]
        for x in areas:
            L += ["", "- element: `%s`%s" % (x.get("selector") or x.get("type") or "-", " (an area drawn by hand, inside it)" if x.get("kind") == "rect" else "")]
            for k, label in (("text", "text on it"), ("testid", "test id"), ("component", "component"), ("file", "component file"), ("view", "view file"), ("route", "route / controller")):
                if x.get(k):
                    L.append("- %s: `%s`" % (label, str(x[k]).replace("`", "'")))
            if x.get("components"):
                L.append("- inside: `%s`" % js(x["components"]))
            if x.get("rect"):
                L.append("- place: %s, %s; size %s x %s%s" % (tuple(x["rect"]) + (", in a window of %s x %s" % tuple(x["viewport"]) if x.get("viewport") else "",)))
            pic = by_id.get(x.get("file_id")) or {}
            if pic.get("_local"):
                L.append("- picture: ![the selected place](%s)" % pic["_local"])

    t = r.get("ai_triage")
    if t and not t.get("error"):
        L += ["", "## AI triage (a first guess, check it)", "", t.get("summary") or ""]
        if t.get("part"):
            L.append("- suspected part: %s" % t["part"])
        if t.get("cause"):
            L.append("- suspected cause: %s" % t["cause"])
        for x in t.get("questions") or []:
            L.append("- %s the tester: %s" % ("asked" if t.get("asked", True) else "could ask", x))
    hist = r.get("fix_history") or []
    rt = r.get("retest") or {}
    if hist or rt.get("result"):
        L += ["", "## Earlier fixes", ""]
        for h in hist:
            L.append("- [%s] %s%s: %s%s" % (iso(h["at"]), h["status"], " (commit %s)" % h["commit"] if h.get("commit") else "", h.get("note") or "",
                                           " — patch not committed yet: `files/%s-fix-%d.patch`" % (h["patch"], r["id"]) if h.get("patch") else ""))
        if rt.get("result"):
            L.append("- the tester's re-test: **%s** (%s)%s" % ("solved" if rt["result"] == "fixed" else "NOT SOLVED", iso(rt.get("at")), ", %d failed re-test(s)" % rt["failures"] if rt.get("failures") else ""))
        if rt.get("result") == "not_fixed":
            L.append("- the earlier fix did not solve it: read its note above, then the new capture in the conversation, before fixing again")
    grp = r.get("duplicate_group") or []
    if grp:
        L += ["", "## Same bug in other reports", "", "One fix may close them all: `bugs fixed %d --group …` (each tester still confirms)." % r["id"], ""]
        for g in grp:
            L.append("- #%d %s [%s, %s]: %s" % (g["id"], g["title"], g["status"], g.get("part") or "-", "; ".join(g.get("shared") or [])))

    tl = r.get("timeline") or []
    if tl:
        L += ["", "## Timeline", "", "Oldest first: the tester's steps, the app's requests joined with what the server did (by trace id), sockets, pushes, errors. Failures in bold.", ""]
        L += [tl_line(e) for e in tl]

    bad = [e for e in tl if e["kind"] == "request" and not e.get("ok")]
    if bad:
        L += ["", "## Failed requests in full"]
        for e in bad[:10]:
            L += ["", "### %s → %s%s" % (e["title"], e.get("status") or "no answer", " (trace %s)" % e["trace_id"] if e.get("trace_id") else ""), ""]
            if e.get("url"):
                L.append("- url: `%s`" % e["url"])
            if e.get("error"):
                L.append("- error on the device: %s" % e["error"])
            for k, label in (("request_body", "Request body"), ("response_body", "Response body")):
                if e.get(k):
                    L += ["", label + ":", ""] + fence(e[k], limit=4000)
            srv = e.get("server") or {}
            if srv:
                L += ["", "On the server: status %s%s" % (srv.get("status", "?"), ", %s ms" % srv["duration_ms"] if srv.get("duration_ms") is not None else "")]
                for x in srv.get("exceptions") or []:
                    L += ["", "Exception `%s`: %s at `%s:%s`" % (x.get("class"), x.get("message"), x.get("file"), x.get("line")), ""] + fence("\n".join(x.get("trace") or []) if isinstance(x.get("trace"), list) else x.get("trace") or "", limit=4000)
                if srv.get("queries"):
                    L += ["", "SQL (in order):", ""] + fence("\n".join("%s  -- %s ms%s" % (x.get("sql"), x.get("time_ms", "?"), "  ERROR " + x["error"] if x.get("error") else "") for x in srv["queries"]), "sql", 6000)
            if e.get("server_logs"):
                L += ["", "Server log lines of this request:", ""] + fence("\n".join(e["server_logs"]), limit=6000)
    elif ctx.get("failed_requests"):
        L += ["", "## Failed requests", ""] + fence(ctx["failed_requests"], "json")

    rp = r.get("replay") or []
    if rp:
        L += ["", "## Replay", "", "Failed or slow requests as `curl` lines. Set `BASE_URL` (local/staging) and `TOKEN`; other `$NAMES` are values masked on the device.", ""]
        for x in rp:
            L += ["- %s %s → %s (%s)%s" % (x["method"], x["url"], x.get("status") or "no answer", x["why"], ", trace " + x["trace_id"] if x.get("trace_id") else ""), "", "```sh", x["curl"], "```", ""]

    en = r.get("enrichment") or {}
    if en.get("server_logs"):
        L += ["", "## Server log (around the report)", ""] + fence(en["server_logs"], limit=12000)
    rest = {k: v for k, v in en.items() if k not in ("server_logs", "server_requests")}
    if rest:
        L += ["", "## Server state (from the project's server)", ""] + fence(rest, "json", 8000)
    elif r.get("enrichment_status") == "failed":
        L += ["", "## Server state", "", "_not enriched (the project server did not answer)_"]

    tree = ctx.get("screen_tree")
    if ctx.get("screen") or tree:
        L += ["", "## Screen", ""]
        if ctx.get("screen"):
            L.append("- name: `%s` (find it in the code)" % ctx["screen"])
        if isinstance(tree, dict):
            for k in ("component", "file", "route", "url"):
                if tree.get(k):
                    L.append("- %s: `%s`" % (k, js(tree[k]) if not isinstance(tree[k], str) else tree[k]))
            L.append("- the screen's outline (%s nodes%s): `screen_tree.json`" % (tree.get("nodes", "?"), ", cut" if tree.get("truncated") else ""))

    files = r.get("files") or []
    imgs = [f for f in files if f.get("_local") and f["kind"] in ("image", "screenshot")]
    if files:
        L += ["", "## Images and files", ""]
        for f in files:
            if not f.get("_local"):
                continue
            cap = (f.get("caption") or f.get("name") or "").replace("]", ")")
            if f in imgs:
                L.append("![%s](%s)%s" % (cap, f["_local"], " — " + f["caption"] if f.get("caption") else ""))
            else:
                L.append("- [%s](%s) (%s%s)" % (f.get("name") or f["id"], f["_local"], f["kind"], ", %s s" % f["duration"] if f.get("duration") else ""))
            if f.get("_sheet"):
                L.append("  - frame sheet: ![frames](%s)" % f["_sheet"])
            for fr in f.get("_frames") or []:
                L.append("  - frame at %ss%s: `%s`" % (fr["t"], " — " + fr["note"] if fr.get("note") else "", fr["path"]))

    dev = {k: ctx[k] for k in ("platform", "device", "display", "account", "notifications", "online", "url") if k in ctx}
    if dev:
        L += ["", "## Device", ""] + fence(dev, "json", 3000)
    if r.get("messages"):
        L += ["", "## Conversation", ""]
        for m in r["messages"]:
            who = m["admin"] or m["author"]
            line = "- [%s] %s (%s)" % (iso(m["created_at"]), who, m["kind"])
            if m["kind"] in ("transfer", "request"):
                line += " %s → %s" % (m["from_part"], m["to_part"])
            L.append(line + (": " + m["body"] if m["body"] else "") + (" — evidence " + ev(m["evidence"]) if m.get("evidence") else "") + (" — commit " + m["commit"] if m.get("commit") else ""))
    L += ["", "---", "Everything above, and more (the whole device context, app log, socket events), is in `report.json`."]
    return "\n".join(L) + "\n"


def fix_md(r, conf):
    b = build_of(r)
    test = conf.get("test")
    n = r["id"]
    L = ["# How to fix #%d" % n, "",
         "You are fixing a bug a tester reported through the bug hub. Work in this project's repository.", "",
         "1. Read `REPORT.md` (in this folder) whole: the tester's words, the timeline, the failed requests with what the server did, the replay lines, the screen, the images. `report.json` has every raw value.",
         "2. Open the code as the tester ran it: commit `%s`%s. Find the screen and the endpoint named in the report." % (b["commit"] or "unknown", " (`git show %s` / `git log %s..HEAD` to see what changed since)" % (b["commit"], b["commit"]) if b["commit"] else ""),
         "3. Decide whose bug it is. This report is on the **%s** part. If the cause is in another part, do not patch around it here:" % r["part"],
         "   - `bugs transfer %d --to=<part> [--note=\"<why, with the evidence>\"] [--evidence=request:<n>]` moves it;" % n,
         "   - `bugs request %d --to=<part> --note=\"<what you need>\"` asks that part and brings it back to you when done." % n,
         "4. **Write a failing test first** that reproduces the bug (the same input as the failed request, the same screen state). A fix without a regression test is not done.",
         "5. Fix the cause, the smallest safe change. Then run the tests%s and make them all pass." % (": `%s`" % test if test else " (the project's own test command)"),
         "6. Commit, then close it: `bugs fixed %d --commit=<sha> --note=\"<what was wrong and what changed, one or two lines>\"`%s." % (n, " (add `--group` to close the same bug in the other reports listed in REPORT.md)" if r.get("duplicate_group") else ""),
         "   Cannot commit (a sandbox keeps `.git` read-only)? Still fix and test, then `git diff > fix.patch` (`git add -N` new files first) and `bugs fixed %d --patch fix.patch --note=\"…\"`: the patch is stored with the report and the developer commits it." % n,
         "   - For a mobile app the fix reaches the tester with a new build: add `--build=<number>` when you know it, or `--awaiting` until it ships.",
         "7. If something is missing to reproduce it, ask the tester: `bugs reply %d --body=\"<one short question>\"`, and stop." % n, ""]
    rt = r.get("retest") or {}
    if rt.get("result") == "not_fixed":
        L += ["**This bug came back after an earlier fix.** Read «Earlier fixes» in REPORT.md and the newest capture in the conversation: the first fix missed a case.", ""]
    L += ["Never commit secrets from the report (tokens, phones). Never push unless the project's own rules say so."]
    return "\n".join(L) + "\n"


def safe(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name or "file")[:80]


def pull_one(r, out, conf):
    d = os.path.join(out, str(r["id"]))
    os.makedirs(os.path.join(d, "images"), exist_ok=True)
    got = 0
    for fl in r.get("files") or []:
        name = "%s-%s" % (fl["id"], safe(fl.get("name")))
        if "." not in name and fl.get("ext"):
            name += "." + fl["ext"]
        sub = "images" if fl["kind"] in ("image", "screenshot") else "files"
        os.makedirs(os.path.join(d, sub), exist_ok=True)
        if download(fl["url"], os.path.join(d, sub, name)):
            fl["_local"] = sub + "/" + name
            got += 1
        if fl.get("sheet_url") or fl.get("frames"):
            os.makedirs(os.path.join(d, "frames"), exist_ok=True)
            if fl.get("sheet_url") and download(fl["sheet_url"], os.path.join(d, "frames", "%s-sheet.jpg" % fl["id"])):
                fl["_sheet"] = "frames/%s-sheet.jpg" % fl["id"]
            fl["_frames"] = []
            for fr in fl.get("frames") or []:
                p = "frames/%s-%s.jpg" % (fl["id"], fr["n"])
                if download(fr["url"], os.path.join(d, p)):
                    fl["_frames"].append({"t": fr["t"], "note": fr.get("note"), "path": p})
    ctx = r.get("context") or {}
    if isinstance(ctx.get("screen_tree"), dict):
        with open(os.path.join(d, "screen_tree.json"), "w", encoding="utf-8") as f:
            json.dump(ctx["screen_tree"], f, ensure_ascii=False, indent=1)
    with open(os.path.join(d, "report.json"), "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)
    with open(os.path.join(d, "REPORT.md"), "w", encoding="utf-8") as f:
        f.write(md(r))
    with open(os.path.join(d, "FIX.md"), "w", encoding="utf-8") as f:
        f.write(fix_md(r, conf))
    return d, got


def defaults(a):
    conf, root = project_conf()
    project = getattr(a, "project", None) or conf.get("project")
    part = getattr(a, "part", None) or conf.get("part")
    if part == "all":  # every part of the project
        part = None
    out = getattr(a, "out", None) or (os.path.join(root, conf.get("out", "bugs")) if root else "bugs")
    return conf, project, part, out


def cmd_pull(a):
    conf, project, part, out = defaults(a)
    rows = call("GET", "reports", query={"project": project, "part": part if not a.id else None, "status": a.status if not a.id else None, "id": a.id})["data"]
    if not rows:
        print("nothing to pull")
        return
    for r in rows:
        d, got = pull_one(r, out, conf)
        print("#%d %s [%s] -> %s (%d file(s))" % (r["id"], r["title"], r["part"], d, got))


def pick_next(project, part, any_ready=False):
    rows = call("GET", "reports", query={"project": project, "part": part, "status": "open"})["data"]
    rows = [r for r in rows if not (r.get("request") or {}).get("status") == "open"]  # waiting on another part
    ready = [r for r in rows if (r.get("ai_readiness") or {}).get("ready")]
    pool = ready or (rows if any_ready else [])
    pool.sort(key=lambda r: (PRIORITY.get(r.get("priority"), 1), -int((r.get("retest") or {}).get("failures") or 0), r.get("created_at") or ""))
    return pool[0] if pool else None, len(ready), len(rows)


def cmd_next(a):
    conf, project, part, out = defaults(a)
    r, ready, total = pick_next(project, part, a.any)
    if not r:
        print("no open report is AI-ready (%d open%s)" % (total, "; `bugs next --any` takes the most urgent anyway" if total else ""))
        return
    d, _ = pull_one(r, out, conf)
    print("#%d %s [%s, %s] -> %s" % (r["id"], r["title"], r["part"], r.get("priority"), d))
    print("next: read %s and follow %s" % (os.path.join(d, "REPORT.md"), os.path.join(d, "FIX.md")))


def timeline_text(r):
    return "\n".join(tl_line(e) for e in r.get("timeline") or []) or "(no timeline)"


def one(rid):
    rows = call("GET", "reports", query={"id": rid})["data"]
    if not rows:
        raise HubError("report #%d not found (or not yours)" % rid)
    return rows[0]


def cmd_timeline(a):
    print(timeline_text(one(a.id)))


def cmd_fixed(a):
    body = {"note": a.note, "awaiting": bool(a.awaiting), "group": bool(a.group)}
    if a.commit:
        body["commit"] = a.commit
    if a.build:
        body["build"] = a.build
    if a.patch:
        # the agent's sandbox could not commit: the patch goes with the report, the developer applies and commits it
        try:
            with open(a.patch, encoding="utf-8") as fh:
                body["patch"] = fh.read()
        except OSError as e:
            raise HubError("cannot read the patch %s: %s" % (a.patch, e))
        if not body["patch"].strip():
            raise HubError("the patch %s is empty" % a.patch)
    d = call("POST", "reports/%d/fixed" % a.id, body)["data"]
    print("#%d is now %s" % (d["id"], d["status"]) + (" (with the same bug in #%s)" % ", #".join(str(i) for i in d["group"]) if d.get("group") else ""))
    if d.get("patch"):
        print("the patch is stored with the report: `bugs pull %d`, then `git apply bugs/%d/files/%s-fix-%d.patch` and commit" % (d["id"], d["id"], d["patch"], d["id"]))


def cmd_transfer(a):
    body = {"to": a.to}
    if a.note:
        body["note"] = a.note
    if a.evidence:
        body["evidence"] = a.evidence
    d = call("POST", "reports/%d/transfer" % a.id, body)["data"]
    print("#%d moved to %s%s" % (d["id"], d["part"], " — NEEDS A DECISION (bounced 3 times)" if d["needs_decision"] else ""))


def cmd_request(a):
    body = {"to": a.to, "note": a.note}
    if a.evidence:
        body["evidence"] = a.evidence
    d = call("POST", "reports/%d/request" % a.id, body)["data"]
    print("#%d now waits on %s (request #%d); it returns to %s when done" % (d["id"], d["part"], d["request"], d["requested_by_part"]))


def cmd_done(a):
    d = call("POST", "reports/%d/done" % a.id, {"note": a.note, "commit": a.commit})["data"]
    print("#%d is back with %s%s" % (d["id"], d["part"], " — done, not deployed yet" if d["awaiting_deploy"] else ""))


def cmd_reject(a):
    d = call("POST", "reports/%d/reject" % a.id, {"note": a.note})["data"]
    print("#%d is back with %s — request rejected" % (d["id"], d["part"]))


def cmd_reply(a):
    call("POST", "reports/%d/reply" % a.id, {"body": a.body})
    print("#%d: sent to the tester" % a.id)


def cmd_released(a):
    parts = [a.part] if a.part else next((m["parts"] for m in call("GET", "me")["data"]["projects"] if m["project"] == a.project), [])
    for part in parts:  # --part defaults to the developer's own parts
        ids = call("POST", "projects/%s/released" % a.project, {"part": part, "note": a.note})["data"]["released"]
        print("%s: %d report(s) are now fixed%s" % (part, len(ids), ": #" + ", #".join(map(str, ids)) if ids else ""))


def cmd_open(a):
    url = load()["url"].rstrip("/") + "/admin/reports/%d" % a.id
    print(url)
    webbrowser.open(url)


# *************** bugs init

AGENTS_START, AGENTS_END = "<!-- bughub:start -->", "<!-- bughub:end -->"


def guess_test(root):
    has = lambda *p: os.path.exists(os.path.join(root, *p))
    if has("artisan"):
        return "php artisan test"
    if has("package.json"):
        try:
            with open(os.path.join(root, "package.json"), encoding="utf-8") as f:
                if (json.load(f).get("scripts") or {}).get("test"):
                    return "npm test"
        except (OSError, ValueError):
            pass
    if has("pubspec.yaml"):
        return "flutter test"
    if has("gradlew"):
        return "./gradlew test"
    if has("Package.swift"):
        return "swift test"
    if has("pyproject.toml") or has("pytest.ini"):
        return "pytest"
    if has("go.mod"):
        return "go test ./..."
    return None


def agents_section(conf):
    return "\n".join([AGENTS_START, "## Bug reports (bug hub)", "",
        "Testers' bug reports for this project come from the bug hub through the `bugs` CLI (also an MCP server: `bugs mcp`).", "",
        "- `bugs next` pulls the most urgent open report that is ready for an AI (or `bugs pull --id=<n>`) into `%s/<id>/`." % conf.get("out", "bugs"),
        "- Read `REPORT.md` there, then follow `FIX.md` step by step: reproduce with a failing test first, fix, run `%s`, commit, then `bugs fixed <id> --commit=<sha> --note=\"…\"` (no commit allowed in your sandbox: `git diff > fix.patch`, then `bugs fixed <id> --patch fix.patch --note=\"…\"`)." % (conf.get("test") or "the tests"),
        "- When the cause is in another part: `bugs transfer` / `bugs request` instead of a workaround. To ask the tester: `bugs reply`.",
        "- The pulled folders hold the tester's data: never commit them.", AGENTS_END, ""])


def upsert_section(path, section):
    text = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
    if AGENTS_START in text and AGENTS_END in text:
        text = text[:text.index(AGENTS_START)] + section.rstrip("\n") + text[text.index(AGENTS_END) + len(AGENTS_END):]
    else:
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + section
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def cmd_init(a):
    root = os.getcwd()
    old, _ = project_conf() if os.path.isfile(os.path.join(root, ".bughub.json")) else ({}, None)
    conf = {"project": a.project or old.get("project"), "part": a.part or old.get("part"), "test": a.test or old.get("test") or guess_test(root), "out": a.out or old.get("out") or "bugs"}
    if not conf["project"]:
        try:
            mine = call("GET", "me")["data"]["projects"]
            if len(mine) == 1:
                conf["project"], conf["part"] = mine[0]["project"], conf["part"] or (mine[0]["parts"][0] if len(mine[0]["parts"]) == 1 else None)
        except HubError:
            pass
    with open(os.path.join(root, ".bughub.json"), "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in conf.items() if v}, f, indent=2)
        f.write("\n")
    upsert_section(os.path.join(root, "AGENTS.md"), agents_section(conf))
    done = [".bughub.json", "AGENTS.md"]
    claude = os.path.join(root, "CLAUDE.md")
    if os.path.exists(claude):
        with open(claude, encoding="utf-8") as f:
            text = f.read()
        if "bughub" not in text.lower() and "bugs next" not in text:
            with open(claude, "a", encoding="utf-8") as f:
                f.write("\n- Bug reports from testers: see the «Bug reports» section of AGENTS.md (`bugs next`, REPORT.md, FIX.md).\n")
            done.append("CLAUDE.md")
    gi = os.path.join(root, ".gitignore")
    line = "/" + conf["out"].strip("/") + "/"
    if os.path.exists(gi):
        with open(gi, encoding="utf-8") as f:
            text = f.read()
        if line not in text.splitlines():
            with open(gi, "a", encoding="utf-8") as f:
                f.write(("\n" if text and not text.endswith("\n") else "") + line + "\n")
            done.append(".gitignore")
    print("bugs init: %s (project %s, part %s, tests: %s)" % (", ".join(done), conf["project"] or "?", conf["part"] or "any", conf["test"] or "unknown"))


# *************** bugs mcp: a stdio MCP server (JSON-RPC 2.0, one message per line)

def _schema(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


_ID = {"id": {"type": "integer", "description": "The report id"}}
TOOLS = [
    ("list_reports", "The reports of a project/part (open by default): id, title, part, priority, whether it is AI-ready.",
     _schema({"project": {"type": "string"}, "part": {"type": "string"}, "status": {"type": "string", "description": "open (default), fixed, awaiting, closed"}})),
    ("next_report", "Pull the most urgent open report that is AI-ready; returns its REPORT.md and FIX.md paths and text.",
     _schema({"project": {"type": "string"}, "part": {"type": "string"}, "any": {"type": "boolean", "description": "take the most urgent even if not AI-ready"}})),
    ("get_report", "Pull one report into the project's bugs folder; returns the REPORT.md text and the paths of FIX.md, report.json, images and frames.", _schema(_ID, ["id"])),
    ("get_timeline", "The report's timeline (steps, requests with the server's side, pushes, errors) as text.", _schema(_ID, ["id"])),
    ("mark_fixed", "Mark a report fixed after the tests pass: with the commit, or, when you cannot commit, with patch_file (a `git diff` you wrote) that the developer commits.",
     _schema(dict(_ID, note={"type": "string"}, commit={"type": "string"}, build={"type": "integer"}, awaiting={"type": "boolean"}, group={"type": "boolean"},
                  patch_file={"type": "string", "description": "path of a diff file, e.g. fix.patch"}), ["id", "note"])),
    ("transfer", "Move a report to the part where the cause is.", _schema(dict(_ID, to={"type": "string"}, note={"type": "string"}, evidence={"type": "string"}), ["id", "to"])),
    ("request_from_part", "Ask another part for something; the report comes back when it is done.", _schema(dict(_ID, to={"type": "string"}, note={"type": "string"}, evidence={"type": "string"}), ["id", "to", "note"])),
    ("reply", "Send the tester a message (a short question when something is missing).", _schema(dict(_ID, body={"type": "string"}), ["id", "body"])),
]


def _report_answer(r, d):
    with open(os.path.join(d, "REPORT.md"), encoding="utf-8") as f:
        text = f.read()
    paths = {"folder": os.path.abspath(d), "fix": os.path.abspath(os.path.join(d, "FIX.md")), "json": os.path.abspath(os.path.join(d, "report.json"))}
    return "Folder: %(folder)s\nFollow: %(fix)s\nAll data: %(json)s\n\n" % paths + text


def mcp_tool(name, args):
    conf, project, part, out = defaults(argparse.Namespace(project=args.get("project"), part=args.get("part"), out=None))
    if name == "list_reports":
        rows = call("GET", "reports", query={"project": project, "part": part, "status": args.get("status") or "open"})["data"]
        return json.dumps([{"id": r["id"], "title": r["title"], "part": r["part"], "status": r["status"], "priority": r.get("priority"),
                            "ai_ready": bool((r.get("ai_readiness") or {}).get("ready")), "created_at": r.get("created_at")} for r in rows], ensure_ascii=False, indent=1)
    if name == "next_report":
        r, ready, total = pick_next(project, part, bool(args.get("any")))
        if not r:
            return "No open report is AI-ready (%d open)." % total
        d, _ = pull_one(r, out, conf)
        return _report_answer(r, d)
    rid = int(args["id"])
    if name == "get_report":
        r = one(rid)
        d, _ = pull_one(r, out, conf)
        return _report_answer(r, d)
    if name == "get_timeline":
        return timeline_text(one(rid))
    if name == "mark_fixed":
        body = {k: args[k] for k in ("note", "commit", "build", "awaiting", "group") if args.get(k) is not None}
        if args.get("patch_file"):
            with open(args["patch_file"], encoding="utf-8") as fh:
                body["patch"] = fh.read()
        d = call("POST", "reports/%d/fixed" % rid, body)["data"]
        return "#%d is now %s%s%s" % (d["id"], d["status"], " (with #%s)" % ", #".join(map(str, d["group"])) if d.get("group") else "",
                                      "; the patch is stored with the report for the developer to commit" if d.get("patch") else "")
    if name in ("transfer", "request_from_part"):
        body = {k: args[k] for k in ("to", "note", "evidence") if args.get(k)}
        d = call("POST", "reports/%d/%s" % (rid, "transfer" if name == "transfer" else "request"), body)["data"]
        return "#%d is now with %s" % (d["id"], d["part"])
    if name == "reply":
        call("POST", "reports/%d/reply" % rid, {"body": args["body"]})
        return "Sent to the tester."
    raise HubError("unknown tool " + name)


def cmd_mcp(a):
    def send(msg):
        sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:  # a notification (initialized, cancelled…)
            continue
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": params.get("protocolVersion") or "2025-06-18",
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "bughub", "version": VERSION},
                  "instructions": "Bug reports from testers. next_report or get_report, then follow FIX.md; close with mark_fixed."}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [{"name": n, "description": d, "inputSchema": s} for n, d, s in TOOLS]}})
        elif method == "tools/call":
            try:
                text = mcp_tool(params.get("name"), params.get("arguments") or {})
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}]}})
            except (HubError, KeyError, ValueError, OSError) as e:
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": "bugs: %s" % e}], "isError": True}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found: %s" % method}})


def main(argv=None):
    utf8_console()
    p = argparse.ArgumentParser(prog="bugs", description="The bug hub from the terminal")
    p.add_argument("--version", action="version", version="bugs " + VERSION)
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("login"); x.add_argument("--url", required=True); x.add_argument("--key", required=True); x.set_defaults(f=cmd_login)
    x = s.add_parser("init"); [x.add_argument("--" + k) for k in ("project", "part", "test", "out")]; x.set_defaults(f=cmd_init)
    x = s.add_parser("pull"); [x.add_argument("--" + k) for k in ("project", "part")]; x.add_argument("--status", default="open"); x.add_argument("--id", type=int); x.add_argument("--out"); x.set_defaults(f=cmd_pull)
    x = s.add_parser("next"); [x.add_argument("--" + k) for k in ("project", "part", "out")]; x.add_argument("--any", action="store_true"); x.set_defaults(f=cmd_next)
    x = s.add_parser("timeline"); x.add_argument("id", type=int); x.set_defaults(f=cmd_timeline)
    x = s.add_parser("fixed"); x.add_argument("id", type=int); x.add_argument("--note", required=True); x.add_argument("--commit"); x.add_argument("--build", type=int); x.add_argument("--awaiting", action="store_true"); x.add_argument("--group", action="store_true", help="also the open reports of the same bug"); x.add_argument("--patch", help="a diff file (git diff > fix.patch) stored with the report, when the agent could not commit"); x.set_defaults(f=cmd_fixed)
    x = s.add_parser("request"); x.add_argument("id", type=int); x.add_argument("--to", required=True); x.add_argument("--note", required=True); x.add_argument("--evidence"); x.set_defaults(f=cmd_request)
    x = s.add_parser("done"); x.add_argument("id", type=int); x.add_argument("--note"); x.add_argument("--commit"); x.set_defaults(f=cmd_done)
    x = s.add_parser("reject"); x.add_argument("id", type=int); x.add_argument("--note", required=True); x.set_defaults(f=cmd_reject)
    x = s.add_parser("transfer"); x.add_argument("id", type=int); x.add_argument("--to", required=True); x.add_argument("--note"); x.add_argument("--evidence"); x.set_defaults(f=cmd_transfer)
    x = s.add_parser("reply"); x.add_argument("id", type=int); x.add_argument("--body", required=True); x.set_defaults(f=cmd_reply)
    x = s.add_parser("released"); x.add_argument("--project", required=True); x.add_argument("--part"); x.add_argument("--note"); x.set_defaults(f=cmd_released)
    x = s.add_parser("open"); x.add_argument("id", type=int); x.set_defaults(f=cmd_open)
    x = s.add_parser("mcp"); x.set_defaults(f=cmd_mcp)
    a = p.parse_args(argv)
    try:
        a.f(a)
    except HubError as e:
        die(str(e))


if __name__ == "__main__":
    main()
