"""Dashboard: the page shows what the journal proves, tells missing from unknown from not applicable, and stays local."""
import http.client
import importlib.util
import json
import shutil
import subprocess
import threading

from test_campaign import PNG, WEBM, CampaignCase, campaign, scenario
from test_report import SKILL

spec = importlib.util.spec_from_file_location("dashboard", SKILL / "scripts" / "dashboard.py")
dashboard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dashboard)

RUN = [{"goto": "/"}, {"expectText": "Atelier"}]


class ViewTest(CampaignCase):
    def view(self):
        return dashboard.view(self.base)

    def case(self, cid):
        return next(case for case in self.view()["cases"] if case["id"] == cid)

    def test_missing_proof_unknown_value_and_not_applicable_are_told_apart(self):
        self.plan(scenario("F-01", targets=["web", "ios"]), scenario("F-02", targets=["web"]), scenario("F-03", targets=["web"]))
        empty = self.view()
        self.assertEqual({name: rate["state"] for name, rate in empty["rates"].items()},
                         {"success_among_executed": "na", "plan_verified": "known"})
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("a.webm"), duration_ms=1200)
        campaign.record_result(self.base, "F-02@web", "fail", shots=[{"path": self.media("b.png", PNG), "label": "Erreur"},
                                                                     {"path": self.root / "perdue.png", "label": "Perdue"}])
        campaign.record_result(self.base, "F-03@web", "pass", video=self.media("c.webm"))
        self.assertEqual((self.case("F-01@web")["evidence"]["video"], self.case("F-01@web")["duration"]),
                         ("present", {"value": 1200, "state": "known"}))
        self.assertEqual((self.case("F-01@ios")["evidence"]["video"], self.case("F-01@ios")["duration"]["state"]), ("na", "na"))
        failed = self.case("F-02@web")
        self.assertEqual((failed["evidence"]["video"], failed["evidence"]["shots"], failed["evidence"]["shots_missing"]), ("missing", 1, 1))
        self.assertEqual(self.case("F-03@web")["duration"], {"value": None, "state": "unknown"})
        self.assertEqual(self.view()["rates"]["success_among_executed"], {"value": 0.6667, "state": "known"})
        self.assertEqual(sorted(failed["attempts"][0]["shots"][0]), ["at", "label", "ok", "path"])

    def test_matrix_tells_unplanned_unexplored_unknown_and_not_applicable(self):
        campaign.write_json(self.base / "inventory.json", {"roles": ["visiteur", "agent"], "screens": [
            {"id": "inscription", "feature": "Inscription", "roles": ["visiteur", "agent"], "forms": []},
            {"id": "export", "roles": ["agent"], "forms": [{"id": "export", "feature": "Export", "fields": []}]}]})
        self.plan(scenario("F-01", targets=["web"]), scenario("G-01", targets=["web"], feature="Gestion", role="admin"))
        found = self.view()["matrix"]
        cells = {(row["feature"], cell["role"]): cell["state"] for row in found["rows"] for cell in row["cells"]}
        self.assertEqual(found["roles"], ["admin", "agent", "visiteur"])
        self.assertEqual(cells, {
            ("Inscription", "visiteur"): "planned", ("Inscription", "agent"): "unplanned", ("Inscription", "admin"): "unexplored",
            ("Export", "agent"): "unplanned", ("Export", "visiteur"): "na", ("Export", "admin"): "unexplored",
            ("Gestion", "admin"): "planned", ("Gestion", "agent"): "unknown", ("Gestion", "visiteur"): "unknown"})

    def test_only_available_commands_are_offered(self):
        self.plan(scenario("F-01", targets=["web"], run=RUN), freeze=False)
        draft = self.view()["commands"]
        self.assertEqual([name for name, text in draft.items() if text], ["freeze"])
        self.assertTrue(draft["freeze"].endswith(f"campaign.py freeze {self.base.resolve()}"), draft["freeze"])
        campaign.freeze(self.base)
        campaign.add_scenarios(self.base, [scenario("F.02", targets=["web"], run=RUN), scenario("M-01", targets=["web"])], reason="Vu après")
        ready = self.view()["commands"]
        self.assertEqual([name for name, text in ready.items() if text], ["launch"])
        self.assertEqual(ready["launch"], f"ARGUS_CAMPAIGN={self.base.resolve()} {dashboard.PLAYWRIGHT} test tests/campaign.spec.ts")
        campaign.record_result(self.base, "F.02@web", "fail")
        campaign.record_result(self.base, "M-01@web", "fail")
        self.assertTrue(self.view()["commands"]["retry"].endswith(r"-g '\[F\.02\]'"), self.view()["commands"]["retry"])
        self.assertEqual([bool(self.case(cid)["command"]) for cid in ("F-01@web", "F.02@web", "M-01@web")], [True, True, False])
        self.assertEqual(self.view()["reports"], [])
        (self.base / "rapport.pdf").write_bytes(b"%PDF-1.7")
        self.assertEqual(self.view()["reports"], [{"label": "Ouvrir le PDF rapport.pdf", "href": "../rapport.pdf"}])
        campaign.close(self.base)
        closed = self.view()
        self.assertFalse(any(closed["commands"].values()) or any(case["command"] for case in closed["cases"]))

    def test_launch_runs_the_local_playwright_without_npx_and_falls_back(self):
        self.plan(scenario("F-01", targets=["web"], run=RUN))
        command = self.view()["commands"]["launch"]
        project, bare, tools = self.root / "projet", self.root / "sans-modules", self.root / "outils"
        bare.mkdir()
        for folder, name in ((project / "node_modules" / ".bin", "playwright"), (tools, "npx")):
            folder.mkdir(parents=True)
            (folder / name).write_text(f'#!/bin/sh\necho "{name}|$ARGUS_CAMPAIGN|$*"\n')
            (folder / name).chmod(0o755)
        shells = [shell for shell in ("sh", "bash", "zsh") if shutil.which(shell)]
        self.assertTrue(shells)
        for shell in shells:
            def said(folder):
                return subprocess.run([shell, "-c", command], cwd=folder, env={"PATH": f"{tools}:/usr/bin:/bin"},
                                      capture_output=True, text=True).stdout.strip()
            self.assertEqual(said(project), f"playwright|{self.base.resolve()}|test tests/campaign.spec.ts", shell)
            self.assertEqual(said(bare), f"npx|{self.base.resolve()}|playwright test tests/campaign.spec.ts", shell)

    def test_folder_with_a_quote_cannot_break_the_copied_command(self):
        other = self.root / "l'essai $(touch x)"
        campaign.init(other, "Essai", "b", "local", "s", [{"id": "web"}])
        campaign.add_scenarios(other, [scenario("F-01", targets=["web"], run=RUN)])
        campaign.freeze(other)
        import shlex
        words = shlex.split(dashboard.view(other)["commands"]["launch"])
        self.assertEqual(words[0], f"ARGUS_CAMPAIGN={other.resolve()}")

    def test_stage_says_which_screen_tells_the_truth(self):
        def note(**activity):
            campaign.write_json(self.base / "activity.json", activity)
            found = self.view()
            return found["stage"], found["halt"]

        stamp = campaign.now()
        self.assertEqual((self.view()["stage"], bool(self.view()["commands"]["explore"])), ("empty", True))
        self.assertEqual(note(kind="exploration", status="running", base_url="http://127.0.0.1:9", updated_at=stamp, screens=2, current="écran /"),
                         ("exploring", None))
        self.assertIn("--base http://127.0.0.1:9 ", self.view()["commands"]["explore"])
        stage, halt = note(kind="exploration", status="running", base_url="http://127.0.0.1:9", updated_at="2020-01-01T00:00:00.000Z")
        self.assertEqual((stage, halt["detail"]), ("error", "exploration sans nouvelles"))
        silent = {"url": "http://127.0.0.1:9", "tries": 3, "timeout_s": 10, "at": "2099-01-01T00:00:00.000Z", "detail": "ECONNREFUSED"}
        self.assertEqual(note(kind="exploration", status="failed", updated_at=stamp, error=silent), ("error", silent))
        self.assertEqual(note(kind="exploration", status="done", updated_at=stamp), ("empty", None))
        campaign.write_json(self.base / "inventory.json", {"roles": ["visiteur"], "screens": [{"id": "accueil", "roles": ["visiteur"], "forms": []}]})
        self.assertEqual(self.view()["stage"], "plan")
        self.plan(scenario("F-01", targets=["web"], run=RUN), scenario("F-02", targets=["web"], run=RUN))
        self.assertEqual(note(kind="exploration", status="failed", updated_at=stamp, error=silent), ("plan", None))
        self.assertEqual(note(kind="run", status="failed", updated_at=stamp, error=silent), ("error", silent))
        self.assertEqual(self.view()["totals"]["with_result"], 0)
        campaign.record_start(self.base, "F-02@web")
        self.assertEqual(note(kind="run", status="running", updated_at=stamp), ("campaign", None))
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("a.webm"))
        self.assertEqual(note(kind="run", status="failed", updated_at=stamp, error=silent), ("campaign", silent))
        self.assertEqual(note(kind="run", status="failed", updated_at=stamp, error={**silent, "at": "2020-01-01T00:00:00.000Z"}), ("campaign", None))
        self.assertEqual(note(kind="run", status="running", updated_at=stamp), ("campaign", None))
        (self.base / "activity.json").write_text("[1]")
        self.assertEqual(self.view()["stage"], "campaign")

    def test_late_additions_and_sibling_campaigns(self):
        self.plan(scenario("F-01", targets=["web"]))
        campaign.add_scenarios(self.base, [scenario("F-09", targets=["web"]), scenario("F-10", targets=["web"])],
                               reason="Champ vu après ouverture", origin="F-01@web")
        other = self.root / "autre"
        campaign.init(other, "Autre", "build-2", "local", "Données synthétiques", [{"id": "web"}])
        (self.root / "bruit").mkdir()
        (self.root / "bruit" / "campaign.json").write_text("{")
        found = self.view()
        self.assertEqual(found["late"], [{"reason": "Champ vu après ouverture", "origin": "F-01@web", "at": found["late"][0]["at"],
                                          "scenarios": ["F-09", "F-10"], "features": ["Inscription"]}])
        self.assertEqual(self.case("F-09@web")["related"], ["F-01@web"])
        self.assertEqual([(item["title"], item["current"], item["href"]) for item in found["campaigns"]],
                         [("Autre", False, ""), ("Atelier", True, "")])
        dashboard.build(other)
        dashboard.build(self.base)
        self.assertEqual([item["href"] for item in self.view()["campaigns"]],
                         ["../../autre/dashboard/index.html", "../../campagne/dashboard/index.html"])

    def test_running_case_shows_its_step(self):
        self.plan(scenario("F-01", targets=["web"]))
        campaign.record_start(self.base, "F-01@web")
        campaign.append_event(self.base, {"type": "step", "case": "F-01@web", "index": 2, "total": 2, "title": "Valider"})
        running = self.view()["running"]
        self.assertEqual((running[0]["id"], running[0]["attempt"], running[0]["progress"]["index"], running[0]["progress"]["title"]),
                         ("F-01@web", 1, 2, "Valider"))


class BuildTest(CampaignCase):
    def test_each_case_keeps_one_stable_page_and_text_cannot_become_markup(self):
        hostile = '</script><script>alert(1)</script>"><img src=x>'
        self.plan(scenario("F-01", targets=["web", "ios"], title=hostile))
        index, _ = dashboard.build(self.base)
        out = index.parent
        self.assertEqual(sorted(path.name for path in (out / "cas").iterdir()), ["F-01--ios.html", "F-01--web.html"])
        before = (out / "cas" / "F-01--web.html").read_text()
        self.assertNotIn("<script>alert", before)
        self.assertNotIn("<img src=x>", before)
        self.assertIn('data-case="F-01@web"', before)
        self.assertNotIn("frame-ancestors", before)
        self.assertIn("default-src 'none'", before)
        self.assertIn("font-src 'self'", before)
        data = (out / "data.js").read_text()
        self.assertNotIn("</script", data)
        self.assertEqual(json.loads(data[len("window.ARGUS_DATA = "):-2])["cases"][0]["title"], hostile)
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("a.webm"))
        dashboard.build(self.base)
        self.assertEqual((out / "cas" / "F-01--web.html").read_text(), before)
        shipped = "".join((out / name).read_text() for name in ("index.html", "dashboard.js", "dashboard.css"))
        shipped = shipped.replace("http://www.w3.org/2000/svg", "")
        self.assertFalse([scheme for scheme in ("http://", "https://", "//cdn", "file:///") if scheme in shipped])
        self.assertEqual((out / "JetBrainsMono-latin.woff2").read_bytes()[:4], b"wOF2")
        self.assertIn("SIL Open Font License", (out / "JetBrainsMono-OFL.txt").read_text())


class ServerTest(CampaignCase):
    def setUp(self):
        super().setUp()
        self.plan(scenario("F-01", targets=["web"]))
        campaign.record_result(self.base, "F-01@web", "pass", video=self.media("a.webm", WEBM + b"fin!"))
        self.server = dashboard.serve(self.base)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path, method="GET", **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        self.addCleanup(connection.close)
        connection.putrequest(method, path, skip_host=True)
        for key, value in {"Host": f"127.0.0.1:{self.server.server_address[1]}", **headers}.items():
            connection.putheader(key, value)
        connection.endheaders()
        response = connection.getresponse()
        return response.status, response.read(), dict(response.getheaders())

    def test_pages_are_served_to_this_machine_only(self):
        status, body, headers = self.get("/dashboard/index.html")
        self.assertEqual((status, headers["Cache-Control"]), (200, "no-store"))
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertNotRegex(headers["Content-Security-Policy"], r"\*|https?:|unsafe")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertIn(b'data-view="index"', body)
        self.assertEqual(self.get("/")[0], 302)
        self.assertEqual(self.get("/dashboard/index.html", Host="exemple.test")[0], 403)
        self.assertEqual(self.get("/dashboard/index.html", Host="127.0.0.1.exemple.test:80")[0], 403)
        self.assertEqual(self.get("/dashboard/cas/F-01--web.html")[0], 200)
        self.assertEqual(self.get("/dashboard/index.html", method="HEAD")[:2], (200, b""))

    def test_nothing_but_dashboard_media_and_reports_leaves_the_folder(self):
        (self.root / "secret.txt").write_text("hors campagne")
        (self.base / "media" / "lien.txt").symlink_to(self.root / "secret.txt")
        for path in ("/campaign.json", "/events.jsonl", "/plan.json", "/.gitignore", "/dashboard/../events.jsonl", "/media/../plan.json",
                     "/media/lien.txt", "/../secret.txt", "/dashboard/%2e%2e/events.jsonl", "/dashboard/absent.html", "/notes.pdf"):
            self.assertEqual(self.get(path)[0], 404, path)
        (self.base / "rapport.pdf").write_bytes(b"%PDF-1.7")
        self.assertEqual(self.get("/rapport.pdf")[:2], (200, b"%PDF-1.7"))

    def test_video_is_served_by_ranges(self):
        video = "/" + dashboard.view(self.base)["cases"][0]["attempts"][0]["video"]
        size = len(WEBM) + 4
        status, body, headers = self.get(video)
        self.assertEqual((status, len(body), headers["Content-Type"], headers["Accept-Ranges"]), (200, size, "video/webm", "bytes"))
        status, body, headers = self.get(video, Range="bytes=0-3")
        self.assertEqual((status, body, headers["Content-Range"]), (206, WEBM[:4], f"bytes 0-3/{size}"))
        self.assertEqual(self.get(video, Range="bytes=-4")[:2], (206, b"fin!"))
        self.assertEqual(self.get(video, Range=f"bytes={size - 4}-")[:2], (206, b"fin!"))
        self.assertEqual(self.get(video, Range="bytes=2-999999")[2]["Content-Range"], f"bytes 2-{size - 1}/{size}")
        status, _, headers = self.get(video, Range=f"bytes={size}-")
        self.assertEqual((status, headers["Content-Range"]), (416, f"bytes */{size}"))

    def test_data_follows_the_journal_without_restart(self):
        def data():
            return json.loads(self.get("/dashboard/data.js")[1].decode()[len("window.ARGUS_DATA = "):-2])

        first = data()
        self.assertEqual((first["totals"]["passed"], data()["revision"]), (1, first["revision"]))
        campaign.add_scenarios(self.base, [scenario("F-02", targets=["web"])], reason="Vu pendant la campagne")
        campaign.record_start(self.base, "F-02@web")
        second = data()
        self.assertNotEqual(second["revision"], first["revision"])
        self.assertEqual((second["totals"]["running"], second["campaign"]["late"]), (1, 1))
        self.assertEqual(self.get("/dashboard/cas/F-02--web.html")[0], 200)


if __name__ == "__main__":
    import unittest
    unittest.main()
