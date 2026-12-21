"""Keep the inventory, plan and results of a QA campaign in a private local folder."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET

LABEL = {"planned": "Prévu", "running": "En cours", "passed": "Réussi",
         "failed": "Échoué", "blocked": "Bloqué", "not_run": "Non exécuté"}
RAW = {"pass": "Réussi", "fail": "Échoué", "blocked": "Bloqué", "skip": "Non exécuté"}
SEVERITIES = ("blocker", "critical", "major", "minor", "info")
VERDICT = {"draft": "Plan en préparation", "ready": "Plan prêt, exécution non commencée",
           "running": "Campagne en cours", "failed": "Échecs observés",
           "review": "À examiner", "verified": "Campagne vérifiée"}
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
VIDEO, IMAGE = (".webm", ".mp4"), (".png", ".jpg", ".jpeg")


class CampaignError(ValueError):
    """A request the campaign cannot honour without misreporting its state."""


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path, default=None):
    if not path.exists():
        if default is None:
            raise CampaignError(f"Fichier de campagne absent ({path.name}).")
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    draft = path.with_name(path.name + ".tmp")
    draft.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    draft.replace(path)


def ident(value, kind):
    if not isinstance(value, str) or not IDENT.match(value):
        raise CampaignError(f"Identifiant de {kind} invalide ({value!r}) : lettres, chiffres, point, tiret.")
    return value


def init(base, title, build, env, scope, targets):
    """Create the campaign folder, private and ignored by Git as a whole."""
    if (base / "campaign.json").exists():
        raise CampaignError("Cette campagne existe déjà. Choisir un nouveau dossier.")
    if not targets:
        raise CampaignError("Déclarer au moins une cible.")
    seen = [ident(target["id"], "cible") for target in targets]
    if len(seen) != len(set(seen)):
        raise CampaignError("Chaque cible demande un identifiant distinct.")
    base.mkdir(parents=True, exist_ok=True)
    os.chmod(base, 0o700)
    (base / ".gitignore").write_text("*\n", encoding="utf-8")
    write_json(base / "campaign.json", {"title": title, "build": build, "env": env, "scope": scope,
                                        "targets": targets, "created": now()})
    write_json(base / "plan.json", {"scenarios": []})


def fingerprint(scenarios):
    initial = [{key: value for key, value in scenario.items() if key != "late"}
               for scenario in scenarios if not scenario.get("late")]
    text = json.dumps(initial, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def add_scenarios(base, scenarios, reason=None, origin=None):
    """Add scenarios; once the plan is frozen each addition records why and where it came from."""
    campaign = read_json(base / "campaign.json")
    plan = read_json(base / "plan.json")
    frozen = "frozen" in campaign
    if campaign.get("closed"):
        raise CampaignError("Campagne close : ouvrir une nouvelle campagne.")
    if frozen and not (reason or "").strip():
        raise CampaignError("Plan figé : un ajout tardif demande son motif (--reason).")
    known = {scenario["id"] for scenario in plan["scenarios"]}
    targets = {target["id"] for target in campaign["targets"]}
    for scenario in scenarios:
        sid = ident(scenario.get("id"), "scénario")
        if sid in known:
            raise CampaignError(f"Scénario déjà au plan ({sid}). Un identifiant ne se réutilise pas.")
        for field in ("title", "expected"):
            if not str(scenario.get(field, "")).strip():
                raise CampaignError(f"{sid} · champ « {field} » requis.")
        if not scenario.get("steps"):
            raise CampaignError(f"{sid} · au moins une étape est requise.")
        scenario.setdefault("targets", sorted(targets))
        unknown = set(scenario["targets"]) - targets
        if unknown or not scenario["targets"]:
            raise CampaignError(f"{sid} · cible inconnue ou absente ({', '.join(sorted(unknown))}).")
        if scenario.get("severity", "major") not in SEVERITIES:
            raise CampaignError(f"{sid} · gravité inconnue ({scenario['severity']}).")
        scenario.pop("late", None)
        if frozen:
            scenario["late"] = {"at": now(), "reason": reason.strip(), "origin": origin or ""}
        known.add(sid)
        plan["scenarios"].append(scenario)
    write_json(base / "plan.json", plan)
    return len(scenarios)


def freeze(base):
    """Seal the initial plan; execution is refused until this is done."""
    campaign = read_json(base / "campaign.json")
    scenarios = read_json(base / "plan.json")["scenarios"]
    if "frozen" in campaign:
        raise CampaignError("Le plan initial est déjà figé.")
    if not scenarios:
        raise CampaignError("Plan vide : ajouter les scénarios avant de figer.")
    campaign["frozen"] = {"at": now(), "hash": fingerprint(scenarios), "count": len(scenarios)}
    write_json(base / "campaign.json", campaign)
    return campaign["frozen"]


def read_events(base):
    events, issues = [], []
    path = base / "events.jsonl"
    if path.exists():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                event = json.loads(line)
                event["case"], event["type"]
                events.append(event)
            except (ValueError, KeyError, TypeError):
                issues.append(f"Journal d’exécution · ligne {number} illisible, ignorée.")
    return events, issues


def append_event(base, event):
    line = json.dumps({"at": now(), **event}, ensure_ascii=False) + "\n"
    with open(base / "events.jsonl", "a", encoding="utf-8") as journal:
        journal.write(line)


def check_case(base, case):
    """Refuse an execution record that the frozen plan does not announce."""
    campaign = read_json(base / "campaign.json")
    if "frozen" not in campaign:
        raise CampaignError("Figer le plan avant toute exécution (commande freeze).")
    if campaign.get("closed"):
        raise CampaignError("Campagne close : ouvrir une nouvelle campagne.")
    sid, _, tid = case.partition("@")
    for scenario in read_json(base / "plan.json")["scenarios"]:
        if scenario["id"] == sid and tid in scenario["targets"]:
            return
    raise CampaignError(f"Cas absent du plan ({case}). Ajouter le scénario avec son motif avant de l’exécuter.")


def store_media(base, case, source, label=""):
    """Copy a proof next to the campaign so a later run cannot erase it."""
    source = Path(source)
    if not source.is_file() or not source.stat().st_size:
        return ""
    attempt = sum(e["case"] == case and e["type"] == "result" for e in read_events(base)[0]) + 1
    folder = base / "media" / case.replace("@", "--") / str(attempt)
    folder.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", label or source.stem).strip("-") or "preuve"
    target = folder / f"{name}{source.suffix.lower()}"
    serial = 1
    while target.exists():
        serial += 1
        target = folder / f"{name}-{serial}{source.suffix.lower()}"
    shutil.copyfile(source, target)
    return target.relative_to(base).as_posix()


def record_start(base, case):
    check_case(base, case)
    append_event(base, {"type": "start", "case": case})


def record_result(base, case, status, observed="", video="", shots=(), reason="", error="",
                  duration_ms=None, started=""):
    check_case(base, case)
    if status not in RAW:
        raise CampaignError(f"Statut inconnu ({status}). Attendus : {', '.join(RAW)}.")
    if status in {"blocked", "skip"} and not (reason or observed).strip():
        raise CampaignError("Un cas bloqué ou non exécuté demande son motif (--reason).")
    stored = [{"path": store_media(base, case, shot["path"], shot.get("label", "")),
               "label": shot.get("label", ""), "at": shot.get("at") or now(), "source": str(shot["path"])}
              for shot in shots]
    append_event(base, {"type": "result", "case": case, "status": status, "observed": observed,
                        "reason": reason, "error": error, "duration_ms": duration_ms, "started": started,
                        "video": store_media(base, case, video, "video") if video else "",
                        "video_source": str(video or ""), "shots": stored})


def close(base):
    campaign = read_json(base / "campaign.json")
    if "frozen" not in campaign:
        raise CampaignError("Une campagne sans plan figé ne se clôt pas.")
    campaign.setdefault("closed", now())
    write_json(base / "campaign.json", campaign)


def media_ok(base, reference, suffixes):
    """True when the proof is a non-empty file of the announced kind inside the campaign."""
    if not reference:
        return False
    path = (base / reference).resolve()
    if base.resolve() not in path.parents or path.suffix.lower() not in suffixes or not path.is_file():
        return False
    with open(path, "rb") as handle:
        head = handle.read(12)
    return {".webm": head.startswith(b"\x1a\x45\xdf\xa3"), ".mp4": head[4:8] == b"ftyp",
            ".png": head.startswith(b"\x89PNG\r\n\x1a\n")}.get(path.suffix.lower(), head.startswith(b"\xff\xd8"))


def attempt_view(base, number, event):
    missing = []
    video_ok = media_ok(base, event.get("video"), VIDEO)
    if event["status"] in {"pass", "fail"} and not video_ok:
        missing.append("Vidéo absente ou illisible" + (f" ({Path(event['video_source']).name})" if event.get("video_source") else ""))
    shots = []
    for shot in event.get("shots", []):
        ok = media_ok(base, shot.get("path"), IMAGE)
        shots.append({**shot, "ok": ok})
        if not ok:
            missing.append(f"Capture absente ou illisible ({shot.get('label') or Path(shot.get('source', '')).name})")
    return {"n": number, "status": event["status"], "label": RAW[event["status"]], "ended": event["at"],
            "started": event.get("started", ""), "duration_ms": event.get("duration_ms"),
            "observed": event.get("observed", ""), "reason": event.get("reason", ""),
            "error": event.get("error", ""), "video": event.get("video", "") if video_ok else "",
            "video_ok": video_ok, "shots": shots, "missing": missing, "steps": event.get("steps", [])}


def case_view(base, scenario, target, events, closed):
    """Derive what may honestly be claimed for one scenario on one target."""
    attempts, open_start, progress = [], "", None
    for event in events:
        if event["type"] == "step":
            progress = {key: event.get(key) for key in ("index", "total", "title")}
        elif event["type"] == "start":
            if open_start:
                attempts.append({"n": len(attempts) + 1, "status": "blocked", "label": RAW["blocked"], "ended": event["at"],
                                 "started": open_start, "duration_ms": None, "observed": "", "error": "",
                                 "reason": "Exécution interrompue avant résultat.", "video": "", "video_ok": False,
                                 "shots": [], "missing": [], "steps": []})
            open_start, progress = event["at"], None
        elif event["type"] == "result" and event.get("status") in RAW:
            view = attempt_view(base, len(attempts) + 1, event)
            view["started"] = view["started"] or open_start
            attempts.append(view)
            open_start = ""
    last = attempts[-1] if attempts else None
    raw, reason = (last["status"] if last else ""), (last["reason"] if last else "")
    if open_start:
        status = "blocked" if closed else "running"
        reason = "Exécution interrompue avant résultat." if closed else ""
    elif not last:
        status = "not_run" if closed else "planned"
        reason = "Aucune exécution enregistrée à la clôture." if closed else ""
    elif raw == "pass" and not last["video_ok"]:
        status, reason = "blocked", "Résultat brut réussi, sans vidéo lisible : succès non prouvé."
    else:
        status = {"pass": "passed", "fail": "failed", "blocked": "blocked", "skip": "not_run"}[raw]
    flaky = status == "passed" and any(attempt["status"] == "fail" for attempt in attempts)
    durations = [attempt["duration_ms"] for attempt in attempts if attempt["duration_ms"] is not None]
    cid = f"{scenario['id']}@{target['id']}"
    return {"id": cid, "slug": cid.replace("@", "--"), "scenario": scenario["id"], "title": scenario["title"],
            "feature": scenario.get("feature") or "Non classé", "role": scenario.get("role") or "Non précisé",
            "target": target["id"], "target_label": target.get("label", target["id"]),
            "severity": scenario.get("severity", "major"), "status": status, "label": LABEL[status],
            "raw": raw, "flaky": flaky, "reason": reason, "expected": scenario["expected"],
            "observed": last["observed"] if last else "", "preconditions": scenario.get("preconditions", []),
            "data": scenario.get("data", {}), "steps": scenario["steps"], "source": scenario.get("source", ""),
            "technique": scenario.get("technique", ""), "hypothesis": scenario.get("hypothesis", ""),
            "form": scenario.get("form", ""), "fields": scenario.get("fields", []),
            "late": scenario.get("late"), "attempts": attempts, "running_since": open_start,
            "progress": progress if open_start else None,
            "duration_ms": sum(durations) if durations else None,
            "media_missing": [item for attempt in attempts for item in attempt["missing"]]}


def form_coverage(inventory, cases):
    """Per inventoried form: fields that a planned or an executed scenario exercises."""
    rows = []
    for screen in inventory.get("screens", []):
        for form in screen.get("forms", []):
            names = [field["name"] for field in form.get("fields", []) if field.get("name")]
            mine = [case for case in cases if case["form"] == form.get("id")]
            done = [case for case in mine if case["status"] in {"passed", "failed"}]
            planned = {name for case in mine for name in case["fields"]}
            executed = {name for case in done for name in case["fields"]}
            rows.append({"form": form.get("id", ""), "screen": screen.get("id", ""), "fields": len(names),
                         "planned_fields": len(planned & set(names)), "executed_fields": len(executed & set(names)),
                         "uncovered": sorted(set(names) - planned), "scenarios": len({case["scenario"] for case in mine})})
    return rows


def load_state(base):
    """Everything a reader may be shown, derived from the files and never stored as a verdict."""
    base = Path(base)
    campaign = read_json(base / "campaign.json")
    scenarios = read_json(base / "plan.json")["scenarios"]
    inventory = read_json(base / "inventory.json", {})
    events, issues = read_events(base)
    frozen, closed = campaign.get("frozen"), bool(campaign.get("closed"))
    if frozen and fingerprint(scenarios) != frozen["hash"]:
        issues.append("Le plan initial a été modifié après son gel : empreinte différente.")
    targets = {target["id"]: target for target in campaign["targets"]}
    by_case = {}
    for event in events:
        by_case.setdefault(event["case"], []).append(event)
    cases = [case_view(base, scenario, targets[tid], by_case.pop(f"{scenario['id']}@{tid}", []), closed)
             for scenario in scenarios for tid in scenario["targets"] if tid in targets]
    order = {scenario["id"]: number for number, scenario in enumerate(scenarios, 1)}
    for case in cases:
        case["ref"] = f"C-{order[case['scenario']]:03d}"
    issues.extend(f"Résultat sans scénario au plan ({case})." for case in sorted(by_case))
    totals = Counter(case["status"] for case in cases)
    flaky = sum(case["flaky"] for case in cases)
    missing = sum(bool(case["media_missing"]) for case in cases)
    if not frozen:
        code = "draft"
    elif not events and not closed:
        code = "ready"
    elif totals["failed"]:
        code = "failed"
    elif not closed and (totals["planned"] or totals["running"]):
        code = "running"
    elif issues or flaky or missing or len(cases) != totals["passed"]:
        code = "review"
    else:
        code = "verified"

    def breakdown(key):
        groups = {}
        for case in cases:
            groups.setdefault(case[key], Counter())[case["status"]] += 1
        order = SEVERITIES.index if key == "severity" else str
        return [{"key": name, **{status: groups[name][status] for status in LABEL}, "cases": sum(groups[name].values())}
                for name in sorted(groups, key=order)]

    return {"schema": 1, "generated_at": now(), "labels": LABEL,
            "campaign": {**campaign, "phase": "closed" if closed else code if code in {"draft", "ready"} else "running",
                         "plan_intact": not frozen or fingerprint(scenarios) == frozen["hash"],
                         "started_at": events[0]["at"] if events else "", "updated_at": events[-1]["at"] if events else "",
                         "initial": sum(not s.get("late") for s in scenarios),
                         "late": sum(bool(s.get("late")) for s in scenarios)},
            "verdict": {"code": code, "label": VERDICT[code]},
            "totals": {**{status: totals[status] for status in LABEL}, "cases": len(cases), "flaky": flaky,
                       "media_missing": missing, "with_result": totals["passed"] + totals["failed"]},
            "breakdowns": {key: breakdown(key) for key in ("feature", "role", "target", "severity")},
            "forms": form_coverage(inventory, cases), "cases": cases, "inventory": inventory,
            "hypotheses": inventory.get("hypotheses", []), "gaps": inventory.get("gaps", []), "issues": issues}


def ingest_maestro(base, run, target):
    """Record the flows of one mobile.sh run; a flow is matched by the scenario id in its name."""
    run = Path(run)
    scenarios = {s["id"]: s for s in read_json(base / "plan.json")["scenarios"] if target in s["targets"]}
    root = ET.parse(run / "junit.xml").getroot()
    code = (run / "exit-code.txt").read_text().strip() if (run / "exit-code.txt").exists() else "?"
    files = [path for path in (run / "artifacts").rglob("*") if path.is_file()] if (run / "artifacts").exists() else []
    recorded = []
    for flow in root.iter("testcase"):
        name = flow.get("name", "")
        sid = next((key for key in scenarios if key == name or f"[{key}]" in name), None)
        if not sid:
            continue
        failure, error = flow.find("failure"), flow.find("error")
        reported = flow.get("status", "").upper()
        if error is not None or reported == "ERROR":
            status, reason = "blocked", "Erreur du moteur ou de l’appareil."
        elif failure is not None or reported in {"FAILED", "FAILURE"}:
            status, reason = "fail", ""
        elif flow.find("skipped") is not None or reported == "SKIPPED":
            status, reason = "skip", "Flow ignoré par Maestro."
        else:
            status, reason = "pass", ""
        mine = [path for path in files if sid.lower() in path.name.lower()]
        video = next((path for path in mine if path.suffix.lower() in VIDEO), "")
        detail = failure if failure is not None else error
        seconds = float(flow.get("time") or 0)
        record_result(base, f"{sid}@{target}", status, reason=reason, video=video,
                      observed=f"Maestro · {name} · code de sortie du run {code}",
                      error=(detail.get("message") or detail.text or "").strip() if detail is not None else "",
                      duration_ms=round(seconds * 1000) if seconds else None,
                      shots=[{"path": path, "label": path.stem} for path in mine if path.suffix.lower() in IMAGE])
        recorded.append(sid)
    return recorded


def pdf_manifest(base):
    """Write a manifest that scripts/report.py turns into the campaign PDF, unchanged."""
    state = load_state(base)
    campaign = state["campaign"]
    targets = []
    for target in campaign["targets"]:
        mine = [case for case in state["cases"] if case["target"] == target["id"]]
        observations = []
        for case in mine:
            status = {"passed": "flaky" if case["flaky"] else "pass", "failed": "fail", "blocked": "blocked",
                      "running": "blocked"}.get(case["status"])
            last = case["attempts"][-1] if case["attempts"] else {}
            shot = next((s["path"] for s in last.get("shots", []) if s["ok"] and s["path"].endswith(".png")), "")
            if status:
                entry = {"name": f"[{case['scenario']}] {case['title']}", "status": status, "expected": case["expected"],
                         "actual": case["observed"] or case["reason"], "evidence": last.get("video") or shot or "events.jsonl",
                         "severity": case["severity"] if status == "fail" else "", "screenshot": shot}
                observations.append({key: value for key, value in entry.items() if value})
        if mine:
            targets.append({"label": target.get("label", target["id"]), "observations": observations,
                            "planned": [f"[{case['scenario']}] {case['title']}" for case in mine if not case["late"]]
                            or [f"[{case['scenario']}] {case['title']}" for case in mine]})
    write_json(base / "pdf-manifest.json", {"title": campaign["title"], "build": campaign["build"],
                                             "scope": campaign["scope"], "targets": targets})
    return base / "pdf-manifest.json"


def plan_markdown(state):
    """The plan as text, to show before execution when no screen is at hand."""
    campaign, lines = state["campaign"], []
    lines.append(f"# Plan de campagne · {campaign['title']}\n")
    lines.append(f"Build {campaign['build']} · environnement {campaign['env']} · {state['verdict']['label']}\n")
    lines.append(f"{campaign['initial']} scénarios au plan initial, {campaign['late']} ajoutés ensuite, "
                 f"{state['totals']['cases']} cas (scénario × cible).\n")
    seen = set()
    for case in state["cases"]:
        if case["scenario"] in seen:
            continue
        seen.add(case["scenario"])
        cibles = ", ".join(c["target_label"] for c in state["cases"] if c["scenario"] == case["scenario"])
        lines.append(f"## {case['scenario']} · {case['title']}\n")
        lines.append(f"- Fonctionnalité : {case['feature']} · rôle : {case['role']} · gravité : {case['severity']}")
        lines.append(f"- Cibles : {cibles}")
        if case["late"]:
            lines.append(f"- Ajout tardif du {case['late']['at']} : {case['late']['reason']}")
        for label, values in (("Préconditions", case["preconditions"]), ("Étapes", case["steps"])):
            lines.append(f"- {label} :")
            lines.extend(f"  {n}. {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}"
                         for n, value in enumerate(values, 1))
        if case["data"]:
            lines.append(f"- Données synthétiques : {json.dumps(case['data'], ensure_ascii=False)}")
        lines.append(f"- Effet attendu : {case['expected']}")
        if case["hypothesis"]:
            lines.append(f"- Hypothèse : {case['hypothesis']}")
        lines.append("")
    for title, items in (("Hypothèses", state["hypotheses"]), ("Zones inaccessibles et lacunes", state["gaps"])):
        lines.append(f"## {title}\n")
        lines.extend(f"- {item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)}" for item in items)
        lines.append("" if items else "- Aucune relevée.\n")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, *arguments):
        sub = commands.add_parser(name)
        sub.add_argument("campaign", type=Path)
        for flags, options in arguments:
            sub.add_argument(*flags, **options)

    command("init", (["--title"], {"required": True}), (["--build"], {"required": True}),
            (["--env"], {"required": True}), (["--scope"], {"required": True}),
            (["--target"], {"action": "append", "default": [], "metavar": "ID=LIBELLÉ[=PROJET]"}))
    command("inventory", (["file"], {"type": Path}))
    command("plan-add", (["file"], {"type": Path}), (["--reason"], {}), (["--origin"], {}))
    for name in ("freeze", "plan", "state", "close", "pdf-manifest"):
        command(name)
    command("start", (["case"], {}))
    command("result", (["case"], {}), (["--status"], {"required": True, "choices": sorted(RAW)}),
            (["--observed"], {"default": ""}), (["--reason"], {"default": ""}), (["--error"], {"default": ""}),
            (["--video"], {"default": ""}), (["--shot"], {"action": "append", "default": [], "metavar": "FICHIER[=LIBELLÉ]"}),
            (["--duration-ms"], {"type": int}))
    command("ingest-maestro", (["run"], {"type": Path}), (["--target"], {"required": True}))
    args = parser.parse_args(argv)
    base = args.campaign
    try:
        if args.command == "init":
            targets = []
            for value in args.target:
                tid, label, project = (value.split("=") + ["", ""])[:3]
                targets.append({"id": tid, "label": label or tid, "project": project or label or tid})
            init(base, args.title, args.build, args.env, args.scope, targets)
            print(f"Campagne créée · {base}")
        elif args.command == "inventory":
            read_json(base / "campaign.json")
            write_json(base / "inventory.json", json.loads(args.file.read_text(encoding="utf-8")))
            print("Inventaire enregistré.")
        elif args.command == "plan-add":
            data = json.loads(args.file.read_text(encoding="utf-8"))
            count = add_scenarios(base, data["scenarios"] if isinstance(data, dict) else data, args.reason, args.origin)
            print(f"{count} scénario(s) ajouté(s).")
        elif args.command == "freeze":
            frozen = freeze(base)
            print(f"Plan figé · {frozen['count']} scénarios · empreinte {frozen['hash'][:12]}")
        elif args.command == "plan":
            print(plan_markdown(load_state(base)))
        elif args.command == "state":
            print(json.dumps(load_state(base), ensure_ascii=False, indent=2))
        elif args.command == "start":
            record_start(base, args.case)
        elif args.command == "result":
            shots = [dict(zip(("path", "label"), value.split("=", 1))) for value in args.shot]
            record_result(base, args.case, args.status, args.observed, args.video, shots, args.reason,
                          args.error, args.duration_ms)
        elif args.command == "ingest-maestro":
            print(f"{len(ingest_maestro(base, args.run, args.target))} flow(s) rapproché(s) du plan.")
        elif args.command == "close":
            close(base)
            print(f"Campagne close · {load_state(base)['verdict']['label']}")
        elif args.command == "pdf-manifest":
            print(pdf_manifest(base))
    except (CampaignError, OSError, KeyError, TypeError, ValueError, ET.ParseError) as error:
        parser.exit(1, f"Campagne Argus · {error}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
