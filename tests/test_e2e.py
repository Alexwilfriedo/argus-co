"""Real campaigns on the two demo applications. Needs Playwright: ARGUS_E2E_MODULES=<node_modules folder>.

ARGUS_E2E_KEEP=<folder> keeps the campaign folders (videos, captures, journal) instead of deleting them.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest

from test_campaign import campaign
from test_dashboard import dashboard
from test_forms import forms
from test_report import SKILL

MODULES = os.environ.get("ARGUS_E2E_MODULES")
DEMO = Path(__file__).resolve().parent / "demo"
SCAFFOLD = SKILL / "assets" / "scaffold"


def step(text, **run):
    return {"say": text, "run": run}


def manual(sid, title, expected, steps, **extra):
    return {"id": sid, "title": title, "expected": expected, "targets": ["web"], "steps": [s["say"] for s in steps],
            "run": [s["run"] for s in steps], **extra}


@unittest.skipUnless(MODULES, "ARGUS_E2E_MODULES non défini : exécution réelle non lancée.")
class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="argus-e2e-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.keep = Path(os.environ["ARGUS_E2E_KEEP"]) if os.environ.get("ARGUS_E2E_KEEP") else self.root
        self.project = self.root / "projet"
        self.project.mkdir()
        subprocess.run(["bash", str(SKILL / "scripts" / "install.sh"), str(self.project)], check=True, stdout=subprocess.DEVNULL)
        (self.project / "node_modules").symlink_to(MODULES, target_is_directory=True)

    def serve(self, script, **env):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = subprocess.Popen(["node", str(DEMO / script)], env={**os.environ, "PORT": str(port), **env},
                                  stdout=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    return f"http://127.0.0.1:{port}", server
            time.sleep(0.05)
        self.fail("L’application factice ne répond pas.")

    def node(self, base, *command, wait=True, **env):
        process = subprocess.Popen(["node", *command], cwd=self.project, start_new_session=True,
                                   env={**os.environ, "ARGUS_BASE_URL": base, "ARGUS_AUTH": "off", **env},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return process.wait() if wait else process

    def play(self, base, folder, *options, **env):
        return self.node(base, "node_modules/@playwright/test/cli.js", "test", "tests/campaign.spec.ts", *options,
                         ARGUS_CAMPAIGN=str(folder), **env)

    def read(self, url, *options, wait=True):
        """What a reader gets from the dashboard in a real browser: links, played videos, decoded captures, requests."""
        browser = subprocess.Popen(["node", str(DEMO / "dashboard-check.mjs"), url, *options], cwd=self.project,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(browser.stdout.close)
        self.addCleanup(browser.kill)
        if not wait:
            return browser
        report = json.loads(browser.communicate(timeout=300)[0])
        self.assertEqual((report["external"], report["console"], report["broken"]), ([], [], []))
        return report

    def board(self, folder):
        server = dashboard.serve(folder)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}/dashboard/index.html"

    def open_campaign(self, name, base, enrich, extra):
        """Explore, derive the form scenarios, add the documented rules and freeze the plan."""
        inventory = self.root / f"{name}.json"
        self.assertEqual(self.node(base, "scripts/argus-explore.mjs", "--base", base, "--out", str(inventory)), 0)
        found = json.loads(inventory.read_text())
        enrich({form["id"]: form for screen in found["screens"] for form in screen["forms"]})
        inventory.write_text(json.dumps(found))
        scenarios, _ = forms.derive(found, ["web"])
        folder = self.keep / name
        shutil.rmtree(folder, True)
        campaign.init(folder, f"Démonstration {name}", name, "local", "Application factice, données synthétiques",
                      [{"id": "web", "label": "Web Chrome", "project": "Desktop Chrome"}])
        campaign.write_json(folder / "inventory.json", found)
        campaign.add_scenarios(folder, [*scenarios, *extra])
        campaign.freeze(folder)
        ready = campaign.load_state(folder)
        self.assertEqual((ready["verdict"]["code"], ready["totals"]["planned"]), ("ready", ready["totals"]["cases"]))
        return folder, found

    def atelier(self, name, defects):
        base, server = self.serve("atelier.mjs", DEMO_DEFECTS=defects)

        def enrich(found):
            found["inscription"].update(feature="Inscription", oracles={
                "reread": "/inscriptions", "marker": "nom", "success": "Inscription enregistrée",
                "edit": {"label": "Modifier", "field": "email", "value": "qa.modifie@example.test", "form": "modification"}})
            found["connexion"]["skip"] = "identifiants du gestionnaire non fournis"

        sunday = manual("REG-DIMANCHE", "Jour d’atelier un dimanche", "Refus avec message, rien n’est enregistré.", [
            step("Ouvrir le formulaire", goto="/inscriptions/nouvelle"), step("Saisir le nom", fill="nom", value="Qa Argus dimanche"),
            step("Saisir l’e-mail", fill="email", value="qa.dimanche@example.test"), step("Choisir adulte", select="profil", value="adulte"),
            step("Choisir le dimanche 3 mars 2030", fill="jour", value="2030-03-03"), step("Accepter le règlement", check="accord"),
            step("Soumettre", submit="inscription"), step("Constater le refus", expect="refused"),
            step("Ouvrir la liste", goto="/inscriptions"), step("Vérifier l’absence", expectNoText="Qa Argus dimanche")],
            feature="Inscription", role="anonyme", source="Aide du champ jour", severity="major")
        export = {"id": "GES-STATS", "title": "Consulter les statistiques", "expected": "Le gestionnaire voit les statistiques.",
                  "steps": ["Se connecter en gestionnaire", "Ouvrir les statistiques"], "targets": ["web"],
                  "feature": "Gestion", "role": "gestionnaire"}
        folder, found = self.open_campaign(name, base, enrich, [sunday, export])
        self.play(base, folder)
        campaign.record_result(folder, "GES-STATS@web", "blocked", reason="Identifiants du gestionnaire non fournis.")
        return base, server, folder, found

    def test_atelier_defects_are_detected_then_gone_after_the_fix(self):
        base, server, folder, found = self.atelier("atelier-defauts", "edit,double")
        form = next(f for s in found["screens"] for f in s["forms"] if f["id"] == "inscription")
        self.assertEqual({d["when"]["value"]: d["shows"] for d in form["dependencies"]},
                         {"enfant": ["age"], "association": ["association", "participants"]})
        self.assertTrue(any("HTTP 403" in gap for gap in found["gaps"]) and any("/connexion" in gap for gap in found["gaps"]))
        self.assertTrue(any("dimanche" in rule["rule"] for rule in found["rules"]))
        state = campaign.load_state(folder)
        failed = sorted(case["scenario"] for case in state["cases"] if case["status"] == "failed")
        self.assertEqual(failed, ["FRM-INSCRIPTION-DOUBLE", "FRM-INSCRIPTION-MODIFICATION-EMAIL"])
        self.assertEqual((state["totals"]["blocked"], state["totals"]["planned"], state["verdict"]["code"]), (1, 0, "failed"))
        self.assertEqual(state["totals"]["passed"], state["totals"]["cases"] - 3)
        for case in state["cases"]:
            if case["status"] in {"passed", "failed"}:
                attempt = case["attempts"][-1]
                self.assertTrue(attempt["video_ok"] and (folder / attempt["video"]).stat().st_size > 1000, case["id"])
                self.assertEqual(len(attempt["steps"]), len(case["steps"]))
            if case["status"] == "failed":
                self.assertTrue(attempt["shots"] and attempt["shots"][0]["ok"] and attempt["shots"][0]["at"])
                self.assertEqual([s["status"] for s in attempt["steps"]].count("fail"), 1)
        self.assertIn('"type": "step"', (folder / "events.jsonl").read_text().replace('"type":"step"', '"type": "step"'))
        # Reprise sur la même campagne après redémarrage sans défaut : le premier échec reste, le cas est instable.
        server.terminate()
        server.wait()
        fixed = subprocess.Popen(["node", str(DEMO / "atelier.mjs")], stdout=subprocess.DEVNULL,
                                 env={**os.environ, "PORT": base.rsplit(":", 1)[1]})
        self.addCleanup(fixed.wait)
        self.addCleanup(fixed.terminate)
        time.sleep(0.5)
        self.play(base, folder, "-g", r"-MODIFICATION-EMAIL\]")
        retried = next(c for c in campaign.load_state(folder)["cases"] if c["scenario"] == "FRM-INSCRIPTION-MODIFICATION-EMAIL")
        self.assertEqual(([a["status"] for a in retried["attempts"]], retried["flaky"]), (["fail", "pass"], True))
        # Découverte tardive, tracée, puis exécutée.
        late = manual("REG-PARTICIPANTS-13", "Association de 13 participants, côté serveur", "Refus du serveur.", [
            step("Ouvrir le formulaire", goto="/inscriptions/nouvelle"), step("Saisir le nom", fill="nom", value="Qa Argus treize"),
            step("Saisir l’e-mail", fill="email", value="qa.treize@example.test"), step("Choisir association", select="profil", value="association"),
            step("Nommer l’association", fill="association", value="Qa Association"),
            step("Saisir 13 participants", fill="participants", value="13", raw=True), step("Accepter le règlement", check="accord"),
            step("Soumettre sans validation du navigateur", submit="inscription", bypassClient=True),
            step("Constater le refus", expect="refused")], feature="Inscription", role="anonyme")
        campaign.add_scenarios(folder, [late], reason="Borne vue pendant le cas COND-PROFIL-ASSOCIATION", origin="FRM-INSCRIPTION-COND-PROFIL-ASSOCIATION@web")
        self.play(base, folder, "-g", "REG-PARTICIPANTS-13")
        # Campagne encore ouverte avec un échec : l'en-tête porte en plus la commande de relance, et tient à toutes les largeurs.
        self.assertEqual(self.read(dashboard.build(folder)[0].as_uri())["fit"], {"checked": 24, "problems": []})
        campaign.close(folder)
        closed = campaign.load_state(folder)
        added = next(c for c in closed["cases"] if c["scenario"] == "REG-PARTICIPANTS-13")
        self.assertEqual((added["status"], bool(added["late"]), closed["campaign"]["late"]), ("passed", True, 1))
        manifest = json.loads(campaign.pdf_manifest(folder).read_text())
        self.assertEqual(len(manifest["targets"][0]["planned"]), closed["campaign"]["initial"])
        # Relecture à la fin, depuis les fichiers et réseau coupé : chaque vidéo se lit, l'échec montre sa capture.
        report = self.read(dashboard.build(folder)[0].as_uri())
        pages = {case["slug"]: case for case in report["cases"]}
        self.assertEqual((report["stage"], report["font"], report["rows"], report["failedRows"], len(pages)),
                         ("campaign", True, closed["totals"]["cases"], 1, closed["totals"]["cases"]))
        self.assertIn("1 échoué.", report["h1"])
        self.assertEqual((report["towers"], report["scenarios"]), (2, len(pages)))
        for case in closed["cases"]:
            page, last = pages[case["slug"]], case["attempts"][-1]
            self.assertEqual(len(page["videos"]), int(last["video_ok"]), case["id"])
            self.assertTrue(all(video["played"] and video["width"] > 0 and not video["error"] for video in page["videos"]), case["id"])
        double = pages["FRM-INSCRIPTION-DOUBLE--web"]
        self.assertTrue(double["images"] and min(double["images"]) > 0 and double["seek"] > 0)
        self.assertIn("instable", pages["FRM-INSCRIPTION-MODIFICATION-EMAIL--web"]["text"])
        self.assertEqual(pages["GES-STATS--web"]["noMedia"], 1)
        self.assertIn("Aucune preuve attendue", pages["GES-STATS--web"]["text"])
        self.assertIn("après le gel", pages["REG-PARTICIPANTS-13--web"]["text"])
        # Du téléphone à l'ordinateur (campagne, plan, cas, 8 largeurs) : rien ne dépasse de la fenêtre, aucun mot n'est coupé.
        self.assertEqual(report["fit"], {"checked": 24, "problems": []})
        # La navigation ne se replie que strictement sous 640 px ; la preuve passe avant les étapes tant que l'écran est étroit.
        narrow, wide = {"nav": "none", "proofFirst": True, "overflow": False}, {"nav": "flex", "proofFirst": True, "overflow": False}
        self.assertEqual(report["phone"], {"390": narrow, "639": narrow, "640": wide})

    def test_atelier_without_defect_has_no_failure(self):
        base, _, folder, _ = self.atelier("atelier-corrige", "")
        campaign.close(folder)
        state = campaign.load_state(folder)
        self.assertEqual((state["totals"]["failed"], state["totals"]["blocked"], state["totals"]["flaky"]), (0, 1, 0))
        self.assertEqual(state["verdict"]["code"], "review")
        self.assertEqual(state["totals"]["passed"], state["totals"]["cases"] - 1)

    def test_recording_failure_and_interruption_are_never_green(self):
        base, _ = self.serve("atelier.mjs")
        folder, _ = self.open_campaign("atelier-sans-video", base, lambda found: found["inscription"].update(
            oracles={"reread": "/inscriptions", "marker": "nom"}) or found["connexion"].update(skip="hors périmètre"), [])
        self.play(base, folder, "-g", r"-(VALIDE|VIDE-NOM)\]", ARGUS_VIDEO="off")
        state = campaign.load_state(folder)
        unproven = [case for case in state["cases"] if case["attempts"]]
        self.assertEqual(len(unproven), 2)
        self.assertTrue(all(case["status"] == "blocked" and case["raw"] == "pass" for case in unproven))
        self.assertEqual(state["totals"]["passed"], 0)
        pages = {case["slug"]: case for case in self.read(dashboard.build(folder)[0].as_uri())["cases"]}
        for case in unproven:
            page = pages[case["slug"]]
            self.assertEqual((page["noMedia"], page["videos"], "bloqué" in page["status"]), (1, [], True))
            self.assertIn("Pas de vidéo pour cette tentative", page["text"])
        runner = self.play(base, folder, "--workers=1", "-g", "BORNE|LONGUEUR", wait=False)
        journal = folder / "events.jsonl"
        while journal.read_text().count('"start"') < 4:
            time.sleep(0.05)
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
        campaign.close(folder)
        state = campaign.load_state(folder)
        interrupted = [case for case in state["cases"] if "interrompue" in case["reason"]]
        self.assertEqual(len(interrupted), 1)
        self.assertEqual((interrupted[0]["status"], state["totals"]["running"], state["totals"]["planned"]), ("blocked", 0, 0))

    def test_dashboard_is_readable_before_during_and_after_a_real_run(self):
        base, _ = self.serve("atelier.mjs")
        folder, _ = self.open_campaign("atelier-direct", base, lambda found: found["inscription"].update(
            feature="Inscription", oracles={"reread": "/inscriptions", "marker": "nom"}) or found["connexion"].update(skip="hors périmètre"), [])
        url = self.board(folder)
        # Avant toute exécution : le plan est consultable, rien n'est vert.
        before = self.read(url)
        cases = campaign.load_state(folder)["totals"]["cases"]
        self.assertEqual((before["stage"], before["scenarios"], len(before["cases"])), ("plan", cases, cases))
        self.assertIn("Voici ce qu’il propose de tester.", before["h1"])
        self.assertIn(f"Il propose {cases} cas. Rien n’a encore tourné.", before["text"])
        self.assertIn("Zone inaccessible pour le rôle anonyme", before["text"])
        self.assertEqual(before["buttons"], ["Copier la commande de lancement"])
        self.assertTrue(all("prévu" in page["status"] and not page["videos"] and "Pas encore de tentative" in page["text"]
                            for page in before["cases"]))
        self.play(base, folder, "-g", r"INSCRIPTION-VALIDE\]")
        # Pendant une exécution réelle : la page ouverte suit le journal sans rechargement, la vidéo ouverte continue.
        stop = self.root / "stop"
        watcher = self.read(url, "--watch", str(stop), "--case", "FRM-INSCRIPTION-VALIDE--web", wait=False)
        self.assertEqual(watcher.stdout.readline().strip(), "ready")
        self.play(base, folder, "--workers=1", "-g", "BORNE|LONGUEUR")
        stop.touch()
        report = json.loads(watcher.communicate(timeout=120)[0])
        live, state = report["live"], campaign.load_state(folder)
        self.assertEqual((report["external"], report["console"]), ([], []))
        self.assertTrue(live["running"] and live["progress"] and live["revisions"] >= 3, live)
        self.assertEqual(live["passed"], sorted(set(live["passed"])))
        self.assertGreaterEqual(len(live["passed"]), 3)
        self.assertEqual((live["shown"]["kept"], live["shown"]["passed"]), (True, state["totals"]["passed"]))
        self.assertTrue(live["video"]["kept"] and not live["video"]["paused"], live["video"])
        self.assertGreater(state["totals"]["planned"], 0)
        # À la fin : ce qui n'a pas été lancé est dit non exécuté, sans preuve attendue.
        campaign.close(folder)
        after = self.read(url)
        closed = campaign.load_state(folder)
        self.assertEqual(sum("non exécuté" in page["status"] for page in after["cases"]), closed["totals"]["not_run"])
        self.assertEqual(sum(bool(page["videos"]) and all(v["played"] for v in page["videos"]) for page in after["cases"]), closed["totals"]["passed"])
        self.assertEqual(after["range"]["status"], 206)

    def test_states_before_any_result_are_told_as_they_are(self):
        folder = self.keep / "etats"
        shutil.rmtree(folder, True)
        campaign.init(folder, "Démonstration états", "etats", "local", "Application factice, données synthétiques",
                      [{"id": "web", "label": "Web Chrome", "project": "Desktop Chrome"}])
        url, quick = self.board(folder), {"ARGUS_REACH_TRIES": "2", "ARGUS_REACH_TIMEOUT_S": "1"}
        empty = self.read(url)
        self.assertEqual((empty["stage"], empty["h1"], empty["nav"], empty["buttons"]),
                         ("empty", "Aucune campagne pour l’instant.", [], ["Copier la commande d’exploration"]))
        # Application muette : rien n'est exploré, et l'écran le dit.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            dead = f"http://127.0.0.1:{probe.getsockname()[1]}"
        inventory = self.root / "etats.json"
        self.assertEqual(self.node(dead, "scripts/argus-explore.mjs", "--base", dead, "--out", str(inventory), "--campaign", str(folder), **quick), 1)
        silent = self.read(url)
        self.assertEqual((inventory.exists(), silent["stage"], silent["h1"]), (False, "error", "L’application ne répond pas."))
        self.assertIn(f"{dead} n’a pas répondu après 2 essais de 1 s", silent["text"])
        self.assertIn("Copier la commande de relance", silent["buttons"])
        # Exploration réelle : son avancement est suivi, puis l'écran d'exploration le montre.
        base, server = self.serve("atelier.mjs")
        explorer = self.node(base, "scripts/argus-explore.mjs", "--base", base, "--out", str(inventory), "--campaign", str(folder), wait=False)
        seen = []
        while explorer.poll() is None:
            try:
                seen.append(json.loads((folder / "activity.json").read_text()))
            except (OSError, ValueError):
                pass
            time.sleep(0.02)
        found, final = json.loads(inventory.read_text()), json.loads((folder / "activity.json").read_text())
        running = [note for note in seen if note["status"] == "running" and note["base_url"] == base]
        self.assertTrue(running and max(note["screens"] for note in running) >= 2, seen[-3:])
        steps = {str(note.get("current", "")).split(" ")[0] for note in running}
        self.assertLessEqual({"écran", "formulaire"}, steps)
        self.assertEqual((final["status"], final["screens"]), ("done", len(found["screens"])))
        campaign.write_json(folder / "activity.json", {**running[-1], "updated_at": campaign.now()})
        exploring = self.read(url)
        self.assertEqual((exploring["stage"], exploring["h1"], exploring["nav"]), ("exploring", "Argus explore l’application.", []))
        self.assertIn(f"{running[-1]['screens']} écrans visités", exploring["text"])
        # Plan figé, application arrêtée au lancement : rien n'est exécuté, aucun résultat n'est écrit.
        campaign.write_json(folder / "activity.json", final)
        forms_found = {form["id"]: form for screen in found["screens"] for form in screen["forms"]}
        forms_found["inscription"].update(feature="Inscription", oracles={"reread": "/inscriptions", "marker": "nom"})
        forms_found["connexion"]["skip"] = "hors périmètre"
        campaign.write_json(folder / "inventory.json", found)
        campaign.add_scenarios(folder, forms.derive(found, ["web"])[0])
        campaign.freeze(folder)
        server.terminate()
        server.wait()
        self.assertNotEqual(self.play(base, folder, **quick), 0)
        halted = self.read(url)
        self.assertEqual((campaign.read_events(folder)[0], halted["stage"], halted["h1"]), ([], "error", "L’application ne répond pas."))
        self.assertIn("Argus n’a rien exécuté : aucun résultat de cette campagne n’est faussé.", halted["text"])
        # Application revenue : la relance s'exécute et l'arrêt ne tient plus.
        back = subprocess.Popen(["node", str(DEMO / "atelier.mjs")], stdout=subprocess.DEVNULL, env={**os.environ, "PORT": base.rsplit(":", 1)[1]})
        self.addCleanup(back.wait)
        self.addCleanup(back.terminate)
        time.sleep(0.5)
        self.play(base, folder, "-g", r"INSCRIPTION-VALIDE\]")
        again = dashboard.view(folder)
        self.assertEqual((again["stage"], again["halt"], again["totals"]["passed"]), ("campaign", None, 1))

    def test_loans_refused_with_http_200_and_period_rule(self):
        base, _ = self.serve("prets.mjs")

        def enrich(found):
            form = found["pret"]
            form.update(feature="Prêt", oracles={"reread": "/prets", "marker": "emprunteur"})
            for field in form["fields"]:
                field.update({"debut": {"example": "2030-06-11"}, "fin": {"example": "2030-06-12"}}.get(field["name"], {}))

        def period(sid, end, outcome, name):
            tail = [step("Vérifier la présence", expectText=name)] if outcome == "accepted" else [step("Vérifier l’absence", expectNoText=name)]
            return manual(sid, f"Retour le {end} pour un début le 2030-06-11", "Début strictement avant le retour.", [
                step("Ouvrir le formulaire", goto="/prets/nouveau"), step("Saisir l’emprunteur", fill="emprunteur", value=name),
                step("Saisir la quantité", fill="quantite", value="1"), step("Saisir le début", fill="debut", value="2030-06-11"),
                step("Saisir le retour", fill="fin", value=end), step("Soumettre", submit="pret"),
                step("Constater le résultat", expect=outcome), step("Ouvrir la liste", goto="/prets"), *tail],
                feature="Prêt", role="anonyme", source="Aide du champ retour")

        folder, _ = self.open_campaign("prets", base, enrich, [
            period("REG-PERIODE-12", "2030-06-12", "accepted", "Qa Periode douze"),
            period("REG-PERIODE-11", "2030-06-11", "refused", "Qa Periode onze"),
            period("REG-PERIODE-10", "2030-06-10", "refused", "Qa Periode dix")])
        self.play(base, folder)
        campaign.close(folder)
        state = campaign.load_state(folder)
        self.assertEqual((state["totals"]["failed"], state["totals"]["passed"]), (0, state["totals"]["cases"]))
        self.assertEqual(state["verdict"]["code"], "verified")
        equal = next(case for case in state["cases"] if case["scenario"] == "REG-PERIODE-11")
        self.assertIn("HTTP 200", equal["observed"])
        self.assertIn("suivre le début", equal["observed"])


if __name__ == "__main__":
    unittest.main()
