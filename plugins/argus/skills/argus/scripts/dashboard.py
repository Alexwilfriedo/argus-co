"""Build and serve the local dashboard of a campaign: data here, presentation in assets/dashboard."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import shlex
import shutil
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
import campaign as store  # noqa: E402

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "dashboard"
SOURCES = ("campaign.json", "plan.json", "inventory.json", "events.jsonl", "activity.json")
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; media-src 'self'; font-src 'self'; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
EXECUTED = {"pass", "fail"}
SILENT_AFTER_S = 120
# The Playwright of the project, started without npx when it is installed there; npx otherwise, as before.
PLAYWRIGHT = "$(command -v node_modules/.bin/playwright || echo npx playwright)"


def known(value):
    """A measured value, told apart from a value the engine did not give."""
    return {"value": value, "state": "known"} if value is not None else {"value": None, "state": "unknown"}


def ratio(part, whole):
    return {"value": round(part / whole, 4), "state": "known"} if whole else {"value": None, "state": "na"}


def evidence(case):
    """Proof of the last executed attempt: present, missing although expected, or not applicable."""
    ran = [attempt for attempt in case["attempts"] if attempt["status"] in EXECUTED]
    if not ran:
        return {"video": "na", "shots": 0, "shots_missing": 0, "missing": []}
    last = ran[-1]
    return {"video": "present" if last["video_ok"] else "missing", "shots": sum(shot["ok"] for shot in last["shots"]),
            "shots_missing": sum(not shot["ok"] for shot in last["shots"]), "missing": last["missing"]}


def matrix(state):
    """Feature by role: counts per status, `unplanned` when the inventory says the role reaches the feature
    but no case is planned, `na` when an explored role does not reach it, `unexplored` when the role was never
    explored, `unknown` when the inventory does not locate the feature."""
    reach, explored = {}, set(state["inventory"].get("roles", []))
    for screen in state["inventory"].get("screens", []):
        for feature in {screen.get("feature"), *(form.get("feature") for form in screen.get("forms", []))} - {None, ""}:
            reach.setdefault(feature, set()).update(screen.get("roles", []))
    cells = {}
    for case in state["cases"]:
        cells.setdefault((case["feature"], case["role"]), Counter())[case["status"]] += 1
    features = sorted({feature for feature, _ in cells} | set(reach))
    roles = sorted({role for _, role in cells} | {role for found in reach.values() for role in found})
    rows = []
    for feature in features:
        row = []
        for role in roles:
            counts = cells.get((feature, role))
            if counts:
                row.append({"role": role, "state": "planned", "cases": sum(counts.values()),
                            **{status: counts[status] for status in store.LABEL}})
            else:
                state_of = "unplanned" if role in reach.get(feature, ()) else "unexplored" if role not in explored else \
                    "na" if feature in reach else "unknown"
                row.append({"role": role, "state": state_of, "cases": 0})
        rows.append({"feature": feature, "cases": sum(cell["cases"] for cell in row), "cells": row})
    return {"roles": roles, "rows": rows}


def launch(base, cases=None):
    """The command that runs the executable cases, all of them or the given ones; nothing when none can run."""
    folder = f"ARGUS_CAMPAIGN={shlex.quote(str(Path(base).resolve()))} {PLAYWRIGHT} test tests/campaign.spec.ts"
    if cases is None:
        return folder
    ids = sorted({case["scenario"] for case in cases if case["runnable"]})
    return f"{folder} -g {shlex.quote('|'.join(re.escape(f'[{sid}]') for sid in ids))}" if ids else ""


def moment(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def stage(base, state):
    """Which screen tells the truth now: nothing yet, exploring, silent application, plan before execution, campaign.
    Also returns what the tools last reported and the stop that still stands, if any."""
    found = store.read_json(base / "activity.json", {})
    found = found if isinstance(found, dict) else {}
    kind, status, error = found.get("kind"), found.get("status"), found.get("error") or None
    executed = any(case["attempts"] or case["status"] == "running" for case in state["cases"])
    if kind == "exploration" and status == "running" and \
            datetime.now(timezone.utc).timestamp() - moment(found.get("updated_at")) > SILENT_AFTER_S:
        status, error = "failed", {"url": found.get("base_url", ""), "at": found.get("updated_at", ""),
                                   "detail": "exploration sans nouvelles"}
    report = {key: found.get(key) for key in ("kind", "base_url", "screens", "forms", "roles", "current", "updated_at")}
    if kind == "run" and status == "failed" and moment(error and error.get("at")) > moment(state["campaign"]["updated_at"]):
        return ("campaign" if executed else "error"), report, error
    if kind == "exploration" and not state["cases"] and status in {"running", "failed"}:
        return ("exploring" if status == "running" else "error"), report, error if status == "failed" else None
    if not state["cases"] and not state["inventory"].get("screens"):
        return "empty", report, None
    return ("campaign" if executed else "plan"), report, None


def view(base):
    """The whole dashboard as data. Presentation reads this and decides nothing about results."""
    base = Path(base)
    state = store.load_state(base)
    plan = {scenario["id"]: scenario for scenario in store.read_json(base / "plan.json")["scenarios"]}
    phase = state["campaign"]["phase"]
    step, activity, halt = stage(base, state)
    for case in state["cases"]:
        case["href"] = f"cas/{case['slug']}.html"
        for attempt in case["attempts"]:
            attempt["shots"] = [{key: shot.get(key, "") for key in ("path", "label", "at", "ok")} for shot in attempt["shots"]]
        case["evidence"] = evidence(case)
        case["duration"] = known(case["duration_ms"]) if case["attempts"] else {"value": None, "state": "na"}
        case["runnable"] = bool(plan[case["scenario"]].get("run"))
        case["related"] = [other["id"] for other in state["cases"] if other["id"] != case["id"] and (
            other["scenario"] == case["scenario"] or (case["late"] and case["late"].get("origin") == other["id"]))]
        case["command"] = launch(base, [case]) if phase == "running" else ""
    totals = state["totals"]
    late = {}
    for case in state["cases"]:
        if case["late"]:
            key = (case["late"]["reason"], case["late"].get("origin", ""))
            group = late.setdefault(key, {"reason": key[0], "origin": key[1], "at": case["late"]["at"], "scenarios": [], "features": []})
            group["scenarios"] += [case["scenario"]] if case["scenario"] not in group["scenarios"] else []
            group["features"] += [case["feature"]] if case["feature"] not in group["features"] else []
    failed = [case for case in state["cases"] if case["status"] == "failed"]
    runnable = any(case["runnable"] for case in state["cases"])
    address = activity["base_url"] or state["inventory"].get("base_url") or "http://127.0.0.1:PORT"
    # Only what can be done now: an empty text means the action is not offered.
    commands = {
        "explore": f"node scripts/argus-explore.mjs --base {shlex.quote(address)} "
                   f"--out {shlex.quote(str(base.resolve() / 'exploration.json'))} --campaign {shlex.quote(str(base.resolve()))}" if not state["cases"] and phase == "draft" else "",
        "freeze": f"python3 {shlex.quote(str(Path(store.__file__).resolve()))} freeze {shlex.quote(str(base.resolve()))}"
                  if state["cases"] and phase == "draft" else "",
        "launch": launch(base) if runnable and phase in {"ready", "running"} else "",
        "retry": launch(base, failed) if phase == "running" else ""}
    reports = [{"label": f"Ouvrir le PDF {report.name}", "href": f"../{report.name}"} for report in sorted(base.glob("*.pdf"))]
    siblings = []
    for folder in sorted(path.parent for path in base.resolve().parent.glob("*/campaign.json")):
        try:
            other = state if folder == base.resolve() else store.load_state(folder)
        except (store.CampaignError, OSError, ValueError, KeyError, TypeError):
            continue
        siblings.append({"title": other["campaign"]["title"], "build": other["campaign"]["build"], "phase": other["campaign"]["phase"],
                         "verdict": other["verdict"], "totals": other["totals"], "current": folder == base.resolve(),
                         "href": f"../../{folder.name}/dashboard/index.html" if (folder / "dashboard" / "index.html").is_file() else ""})
    marks = "|".join(str((base / name).stat().st_mtime_ns) for name in SOURCES if (base / name).exists())
    return {**state, "revision": hashlib.sha256(f"{marks}|{step}".encode()).hexdigest()[:12],
            "stage": step, "activity": activity, "halt": halt, "commands": commands, "reports": reports,
            "rates": {"success_among_executed": ratio(totals["passed"], totals["with_result"]),
                      "plan_verified": ratio(totals["with_result"], totals["cases"])},
            "matrix": matrix(state), "late": list(late.values()), "campaigns": siblings,
            "roles": sorted({case["role"] for case in state["cases"]}),
            "running": [{"id": case["id"], "ref": case["ref"], "title": case["title"], "href": case["href"],
                         "target_label": case["target_label"], "attempt": len(case["attempts"]) + 1,
                         "since": case["running_since"], "progress": case["progress"]}
                        for case in state["cases"] if case["status"] == "running"]}


def page(view_name, title, root, case=""):
    shell = (ASSETS / "page.html").read_text(encoding="utf-8")
    # A policy given by a meta element cannot carry frame-ancestors: the server header does.
    for key, value in (("title", title), ("root", root), ("view", view_name), ("case", case),
                       ("policy", POLICY.replace("; frame-ancestors 'none'", ""))):
        shell = shell.replace("{{" + key + "}}", value.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;"))
    return shell


def build(base):
    """Write the dashboard next to the campaign: one stable page per case, readable without a server."""
    base = Path(base)
    data = view(base)
    out = base / "dashboard"
    (out / "cas").mkdir(parents=True, exist_ok=True)
    for asset in ASSETS.iterdir():
        if asset.is_file() and asset.name != "page.html":
            shutil.copyfile(asset, out / asset.name)
    title = data["campaign"]["title"]
    for name, label in (("index", "Campagne"), ("plan", "Plan des scénarios"), ("inventaire", "Inventaire")):
        (out / f"{name}.html").write_text(page(name, f"{label} · {title}", "."), encoding="utf-8")
    for case in data["cases"]:
        (out / case["href"]).write_text(page("cas", f"{case['ref']} · {case['title']}", "..", case["id"]), encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    draft = out / "data.js.tmp"
    draft.write_text(f"window.ARGUS_DATA = {payload};\n", encoding="utf-8")
    draft.replace(out / "data.js")
    return out / "index.html", data


class Handler(BaseHTTPRequestHandler):
    """Loopback only, GET only, inside the campaign only; rebuilds the data when the journal moved."""
    base, lock, built = None, threading.Lock(), ""
    server_version = "Argus"

    def refresh(self):
        marks = "|".join(str((self.base / name).stat().st_mtime_ns) for name in SOURCES if (self.base / name).exists())
        with self.lock:
            if marks != type(self).built:
                build(self.base)
                type(self).built = marks

    def reply(self, status, body=b"", headers=None):
        self.send_response(status)
        for key, value in {"Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                           "Referrer-Policy": "no-referrer", "Content-Security-Policy": POLICY, **(headers or {})}.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host not in {"127.0.0.1", "localhost"}:
            return self.reply(403, b"Acces local uniquement.")
        route = self.path.split("?", 1)[0].split("#", 1)[0]
        if route in {"/", "/dashboard", "/dashboard/"}:
            return self.reply(302, headers={"Location": "/dashboard/index.html"})
        target = (self.base / route.lstrip("/")).resolve()
        allowed = any(root in target.parents for root in (self.base / "dashboard", self.base / "media")) or \
            (target.parent == self.base and target.suffix == ".pdf")
        if not allowed:
            return self.reply(404, b"Introuvable.")
        if target.parent.name == "dashboard" or target.parent.parent.name == "dashboard":
            try:
                self.refresh()
            except (store.CampaignError, OSError, ValueError, KeyError, TypeError) as error:
                return self.reply(500, f"Campagne illisible : {error}".encode())
        if not target.is_file():
            return self.reply(404, b"Introuvable.")
        size = target.stat().st_size
        start, end, status = 0, size - 1, 200
        wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if wanted and (wanted.group(1) or wanted.group(2)):
            start = int(wanted.group(1)) if wanted.group(1) else max(0, size - int(wanted.group(2)))
            end = min(int(wanted.group(2)), size - 1) if wanted.group(1) and wanted.group(2) else size - 1
            if start > end or start >= size:
                return self.reply(416, headers={"Content-Range": f"bytes */{size}"})
            status = 206
        with open(target, "rb") as handle:
            handle.seek(start)
            body = handle.read(end - start + 1)
        kind = {".js": "text/javascript; charset=utf-8", ".webm": "video/webm"}.get(
            target.suffix, mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        headers = {"Content-Type": kind + ("; charset=utf-8" if kind.startswith("text/") and "charset" not in kind else ""),
                   "Accept-Ranges": "bytes"}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return self.reply(status, body, headers)

    do_HEAD = do_GET

    def log_message(self, *arguments):
        return


def serve(base, port=0):
    """One handler class per campaign, so that two dashboards never share their state."""
    handler = type("CampaignHandler", (Handler,), {"base": Path(base).resolve(), "built": "", "lock": threading.Lock()})
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "serve", "data"))
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        if args.command == "data":
            print(json.dumps(view(args.campaign), ensure_ascii=False, indent=2))
        elif args.command == "build":
            print(build(args.campaign)[0])
        else:
            build(args.campaign)
            server = serve(args.campaign, args.port)
            print(f"Tableau de bord local · http://127.0.0.1:{server.server_address[1]}/dashboard/index.html", flush=True)
            server.serve_forever()
    except (store.CampaignError, OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"Tableau de bord Argus · {error}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main(sys.argv[1:])
