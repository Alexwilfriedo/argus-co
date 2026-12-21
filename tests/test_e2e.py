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
import time
import unittest

from test_campaign import campaign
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
        campaign.close(folder)
        closed = campaign.load_state(folder)
        added = next(c for c in closed["cases"] if c["scenario"] == "REG-PARTICIPANTS-13")
        self.assertEqual((added["status"], bool(added["late"]), closed["campaign"]["late"]), ("passed", True, 1))
        manifest = json.loads(campaign.pdf_manifest(folder).read_text())
        self.assertEqual(len(manifest["targets"][0]["planned"]), closed["campaign"]["initial"])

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
