"""Campaign store: the plan precedes execution and no result is greener than its proof."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import stat
import tempfile
import unittest

from test_report import SKILL, report

spec = importlib.util.spec_from_file_location("campaign", SKILL / "scripts" / "campaign.py")
campaign = importlib.util.module_from_spec(spec)
spec.loader.exec_module(campaign)

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 32
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def scenario(sid, **extra):
    return {"id": sid, "title": f"Scénario {sid}", "expected": "La demande est enregistrée.",
            "steps": ["Ouvrir le formulaire", "Valider"], "feature": "Inscription", "role": "visiteur", **extra}


class CampaignCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "campagne"
        campaign.init(self.base, "Atelier", "build-1", "local", "Données synthétiques",
                      [{"id": "web", "label": "Web", "project": "Desktop Chrome"},
                       {"id": "ios", "label": "iOS"}])

    def plan(self, *scenarios, freeze=True):
        campaign.add_scenarios(self.base, list(scenarios))
        if freeze:
            campaign.freeze(self.base)

    def media(self, name, content=WEBM):
        path = self.root / name
        path.write_bytes(content)
        return path

    def state(self):
        return campaign.load_state(self.base)

    def case(self, cid):
        return next(case for case in self.state()["cases"] if case["id"] == cid)


class PlanTest(CampaignCase):
    def test_folder_is_private_and_ignored_by_git(self):
        self.assertEqual(stat.S_IMODE(self.base.stat().st_mode), 0o700)
        self.assertEqual((self.base / ".gitignore").read_text(), "*\n")
        with self.assertRaisesRegex(campaign.CampaignError, "existe déjà"):
            campaign.init(self.base, "A", "b", "local", "s", [{"id": "web"}])

    def test_execution_is_refused_until_the_plan_is_frozen(self):
        self.plan(scenario("F-01", targets=["web"]), freeze=False)
        self.assertEqual(self.state()["verdict"]["code"], "draft")
        for record in (lambda: campaign.record_start(self.base, "F-01@web"),
                       lambda: campaign.record_result(self.base, "F-01@web", "pass")):
            with self.assertRaisesRegex(campaign.CampaignError, "Figer le plan"):
                record()
        campaign.freeze(self.base)
        self.assertEqual(self.state()["verdict"]["code"], "ready")
        self.assertEqual(self.case("F-01@web")["status"], "planned")

    def test_late_scenario_is_traced_and_initial_plan_kept(self):
        self.plan(scenario("F-01", targets=["web"]))
        with self.assertRaisesRegex(campaign.CampaignError, "motif"):
            campaign.add_scenarios(self.base, [scenario("F-02", targets=["web"])])
        with self.assertRaisesRegex(campaign.CampaignError, "déjà au plan"):
            campaign.add_scenarios(self.base, [scenario("F-01")], reason="doublon")
        campaign.add_scenarios(self.base, [scenario("F-02", targets=["web"])],
                               reason="Champ apparu après le choix du type", origin="F-01@web")
        state = self.state()
        self.assertEqual((state["campaign"]["initial"], state["campaign"]["late"]), (1, 1))
        self.assertTrue(state["campaign"]["plan_intact"])
        late = self.case("F-02@web")["late"]
        self.assertEqual((late["reason"], late["origin"]), ("Champ apparu après le choix du type", "F-01@web"))
        self.assertIsNone(self.case("F-01@web")["late"])

    def test_editing_the_frozen_plan_is_reported(self):
        self.plan(scenario("F-01", targets=["web"]))
        plan = json.loads((self.base / "plan.json").read_text())
        plan["scenarios"][0]["expected"] = "Attendu réécrit après coup."
        (self.base / "plan.json").write_text(json.dumps(plan))
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("v.webm"))
        state = self.state()
        self.assertFalse(state["campaign"]["plan_intact"])
        self.assertEqual(state["verdict"]["code"], "review")
        self.assertIn("modifié après son gel", " ".join(state["issues"]))

    def test_invalid_scenarios_are_refused(self):
        for broken, message in ((scenario("a b"), "invalide"), (scenario("F-1", expected=" "), "expected"),
                                (scenario("F-1", steps=[]), "étape"), (scenario("F-1", targets=["tv"]), "cible"),
                                (scenario("F-1", severity="grave"), "gravité")):
            with self.assertRaisesRegex(campaign.CampaignError, message):
                campaign.add_scenarios(self.base, [broken])
        self.assertEqual(self.state()["totals"]["cases"], 0)


class ResultTest(CampaignCase):
    def test_progress_from_planned_to_proven_success(self):
        self.plan(scenario("F-01", targets=["web"]))
        campaign.record_start(self.base, "F-01@web")
        campaign.append_event(self.base, {"type": "step", "case": "F-01@web", "index": 2, "total": 5, "title": "Valider"})
        running = self.case("F-01@web")
        self.assertEqual((running["status"], running["progress"]["index"], running["ref"]), ("running", 2, "C-001"))
        self.assertEqual(self.state()["verdict"]["code"], "running")
        campaign.record_result(self.base, "F-01@web", "pass", observed="Ligne relue après rechargement.",
                               video=self.media("run.webm"), duration_ms=1200,
                               shots=[{"path": self.media("fin.png", PNG), "label": "liste"}])
        case = self.case("F-01@web")
        self.assertEqual((case["status"], case["duration_ms"], case["media_missing"]), ("passed", 1200, []))
        self.assertIsNone(case["progress"])
        self.assertTrue(self.state()["campaign"]["started_at"] <= self.state()["campaign"]["updated_at"])
        attempt = case["attempts"][0]
        self.assertTrue((self.base / attempt["video"]).is_file())
        self.assertTrue(attempt["started"] and attempt["shots"][0]["ok"] and attempt["shots"][0]["at"])
        self.assertEqual(self.state()["verdict"]["code"], "verified")

    def test_success_without_readable_video_is_not_green(self):
        self.plan(*(scenario(f"F-0{n}", targets=["web"]) for n in range(1, 5)))
        outside = self.media("ailleurs.webm")
        campaign.record_result(self.base, "F-01@web", "pass")
        campaign.record_result(self.base, "F-02@web", "pass", video=self.media("vide.webm", b""))
        campaign.record_result(self.base, "F-03@web", "pass", video=self.media("texte.webm", b"pas une video"))
        campaign.append_event(self.base, {"type": "result", "case": "F-04@web", "status": "pass",
                                          "video": f"../{outside.name}"})
        state = self.state()
        self.assertEqual((state["totals"]["passed"], state["totals"]["blocked"]), (0, 4))
        self.assertEqual(state["verdict"]["code"], "review")
        case = self.case("F-01@web")
        self.assertEqual(case["raw"], "pass")
        self.assertIn("non prouvé", case["reason"])
        self.assertIn("Vidéo absente", case["media_missing"][0])
        self.assertEqual(self.case("F-02@web")["media_missing"], ["Vidéo absente ou illisible (vide.webm)"])

    def test_failure_stays_failed_and_names_missing_proof(self):
        self.plan(scenario("F-01", targets=["web"], severity="critical"))
        campaign.record_result(self.base, "F-01@web", "fail", observed="Ancienne valeur relue.",
                               shots=[{"path": self.root / "absente.png", "label": "relecture"}])
        case = self.case("F-01@web")
        self.assertEqual((case["status"], case["severity"]), ("failed", "critical"))
        self.assertEqual(len(case["media_missing"]), 2)
        self.assertEqual(self.state()["verdict"]["code"], "failed")

    def test_retry_keeps_first_failure_and_marks_instability(self):
        self.plan(scenario("F-01", targets=["web"]))
        campaign.record_result(self.base, "F-01@web", "fail", video=self.media("a.webm"))
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("b.webm"))
        case = self.case("F-01@web")
        self.assertEqual([a["status"] for a in case["attempts"]], ["fail", "pass"])
        self.assertNotEqual(case["attempts"][0]["video"], case["attempts"][1]["video"])
        self.assertTrue(case["flaky"])
        state = self.state()
        self.assertEqual((state["totals"]["flaky"], state["verdict"]["code"]), (1, "review"))

    def test_interruptions_are_explicit(self):
        self.plan(scenario("F-01", targets=["web"]), scenario("F-02", targets=["web"]))
        campaign.record_start(self.base, "F-01@web")
        campaign.record_start(self.base, "F-01@web")
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("v.webm"))
        attempts = self.case("F-01@web")["attempts"]
        self.assertEqual([a["status"] for a in attempts], ["blocked", "pass"])
        self.assertIn("interrompue", attempts[0]["reason"])
        campaign.record_start(self.base, "F-02@web")
        campaign.close(self.base)
        case = self.case("F-02@web")
        self.assertEqual(case["status"], "blocked")
        self.assertIn("interrompue", case["reason"])
        with self.assertRaisesRegex(campaign.CampaignError, "close"):
            campaign.record_start(self.base, "F-02@web")

    def test_closing_separates_not_run_from_planned(self):
        self.plan(scenario("F-01", targets=["web"]), scenario("F-02", targets=["web"]),
                  scenario("F-03", targets=["web"]))
        with self.assertRaisesRegex(campaign.CampaignError, "motif"):
            campaign.record_result(self.base, "F-02@web", "blocked")
        campaign.record_result(self.base, "F-02@web", "blocked", reason="Compte gestionnaire non fourni.")
        campaign.record_result(self.base, "F-03@web", "skip", reason="Hors périmètre autorisé.")
        self.assertEqual(self.case("F-01@web")["status"], "planned")
        campaign.close(self.base)
        state = self.state()
        self.assertEqual([c["status"] for c in state["cases"]], ["not_run", "blocked", "not_run"])
        self.assertEqual((state["campaign"]["phase"], state["verdict"]["code"]), ("closed", "review"))
        self.assertEqual(state["totals"]["with_result"], 0)

    def test_unknown_case_and_damaged_journal(self):
        self.plan(scenario("F-01", targets=["web"]))
        with self.assertRaisesRegex(campaign.CampaignError, "absent du plan"):
            campaign.record_result(self.base, "F-01@ios", "pass")
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("v.webm"))
        with open(self.base / "events.jsonl", "a") as journal:
            journal.write('{"type": "result", "case": "X-9@web", "status": "pass", "at": "t"}\n{"type": "res')
        state = self.state()
        self.assertEqual(state["totals"]["passed"], 1)
        self.assertEqual(state["verdict"]["code"], "review")
        self.assertEqual(len(state["issues"]), 2)

    def test_breakdowns_and_form_coverage(self):
        self.plan(scenario("F-01", form="inscription", fields=["nom", "email"], severity="minor"),
                  scenario("G-01", targets=["ios"], feature="Liste", role="gestionnaire"))
        (self.base / "inventory.json").write_text(json.dumps({"gaps": ["/admin : accès refusé"], "screens": [
            {"id": "nouvelle", "forms": [{"id": "inscription", "fields": [
                {"name": "nom"}, {"name": "email"}, {"name": "age"}]}]}]}))
        campaign.record_result(self.base, "F-01@web", "fail", video=self.media("v.webm"))
        state = self.state()
        for key, expected in (("feature", ["Inscription", "Liste"]), ("role", ["gestionnaire", "visiteur"]),
                              ("target", ["ios", "web"]), ("severity", ["major", "minor"])):
            rows = state["breakdowns"][key]
            self.assertEqual([row["key"] for row in rows], expected)
            self.assertEqual(sum(row["cases"] for row in rows), 3)
        form = state["forms"][0]
        self.assertEqual((form["fields"], form["planned_fields"], form["executed_fields"]), (3, 2, 2))
        self.assertEqual((form["uncovered"], state["gaps"]), (["age"], ["/admin : accès refusé"]))


class ExchangeTest(CampaignCase):
    def test_maestro_run_is_matched_by_scenario_id(self):
        self.plan(scenario("M-01", targets=["ios"]), scenario("M-02", targets=["ios"]),
                  scenario("M-03", targets=["ios"]), scenario("M-04", targets=["ios"]))
        run = self.root / "ios-01"
        (run / "artifacts" / "flow").mkdir(parents=True)
        (run / "exit-code.txt").write_text("1")
        (run / "artifacts" / "flow" / "M-01.mp4").write_bytes(MP4)
        (run / "artifacts" / "flow" / "m-02-refus.png").write_bytes(PNG)
        (run / "junit.xml").write_text(
            '<testsuites><testsuite><testcase name="[M-01] Création" time="2.5"/>'
            '<testcase name="[M-02] Refus"><failure message="Texte absent"/></testcase>'
            '<testcase name="M-03"><error>Driver</error></testcase>'
            '<testcase name="Hors plan"/></testsuite></testsuites>')
        self.assertEqual(campaign.ingest_maestro(self.base, run, "ios"), ["M-01", "M-02", "M-03"])
        statuses = {case["scenario"]: case for case in self.state()["cases"]}
        self.assertEqual([statuses[k]["status"] for k in ("M-01", "M-02", "M-03", "M-04")],
                         ["passed", "failed", "blocked", "planned"])
        self.assertEqual(statuses["M-01"]["duration_ms"], 2500)
        self.assertEqual(statuses["M-02"]["attempts"][0]["error"], "Texte absent")
        self.assertTrue(statuses["M-02"]["attempts"][0]["shots"][0]["ok"])

    def test_pdf_manifest_feeds_the_existing_report(self):
        self.plan(scenario("F-01", targets=["web"]), scenario("F-02", targets=["web"]),
                  scenario("F-03", targets=["web"]))
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("a.webm"))
        campaign.record_result(self.base, "F-02@web", "fail", observed="Valeur non relue.")
        campaign.close(self.base)
        manifest = campaign.pdf_manifest(self.base)
        html = report.build_html(json.loads(manifest.read_text()), manifest.parent)
        self.assertIn("2 / 3", html)
        self.assertIn("Échecs observés", html)
        self.assertIn("[F-02] Scénario F-02", html)

    def test_command_line_shows_the_plan_before_execution(self):
        (self.root / "plan.json").write_text(json.dumps([scenario(
            "F-01", targets=["web"], hypothesis="Unicité de l’e-mail supposée.", data={"nom": "qa_argus"})]))
        (self.root / "inv.json").write_text(json.dumps({"hypotheses": ["Fuseau UTC"], "gaps": []}))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            campaign.main(["inventory", str(self.base), str(self.root / "inv.json")])
            campaign.main(["plan-add", str(self.base), str(self.root / "plan.json")])
            campaign.main(["freeze", str(self.base)])
            campaign.main(["plan", str(self.base)])
        text = output.getvalue()
        for expected in ("F-01 · Scénario F-01", "Unicité de l’e-mail", "qa_argus", "Fuseau UTC",
                         "Aucune relevée", "1 scénarios au plan initial"):
            self.assertIn(expected, text)
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()):
            campaign.main(["result", str(self.base), "F-01@web", "--status", "blocked"])
        self.assertEqual(stop.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
