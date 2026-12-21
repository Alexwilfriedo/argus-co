"""The PDF export picks its browser in a stated order, and the report reads each piece once."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from test_report import report

FAKE = """#!/bin/sh
echo "$0" >> "{log}"
echo "bruit de $0" >&2
[ "{fails}" = yes ] && exit 1
[ "{fails}" = silently ] && exit 0
for option in "$@"; do case "$option" in --print-to-pdf=*) printf '%%PDF-1.4 fake' > "${{option#--print-to-pdf=}}";; esac; done
"""


class ExportBrowserTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.log = self.root / "used.log"
        self.cache, self.bin = self.root / "ms-playwright", self.root / "bin"
        self.cache.mkdir()
        self.bin.mkdir()
        self.env = {"PLAYWRIGHT_BROWSERS_PATH": str(self.cache), "PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.root)}

    def browser(self, path, fails=False):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(FAKE.format(log=self.log, fails={True: "yes", False: "no"}.get(fails, fails)))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def shell(self, revision, fails=False, complete=True):
        folder = self.cache / f"chromium_headless_shell-{revision}"
        binary = self.browser(folder / "chrome-headless-shell-mac-arm64" / "chrome-headless-shell", fails)
        if complete:
            (folder / "INSTALLATION_COMPLETE").write_text("")
        return binary

    def export(self, **env):
        with mock.patch.dict(os.environ, {**self.env, **env}, clear=True):
            report.export("<p>Rapport</p>", self.root / "out" / "rapport.pdf")
        return self.log.read_text().split()

    def test_newest_complete_playwright_shell_is_preferred(self):
        self.browser(self.bin / "chromium")
        self.shell(1100)
        newest = self.shell(1300)
        self.shell(1400, complete=False)
        self.assertEqual(self.export(), [str(newest)])
        self.assertTrue((self.root / "out" / "rapport.pdf").read_bytes().startswith(b"%PDF-"))

    def test_explicit_choice_wins_and_is_never_replaced(self):
        self.shell(1300)
        chosen = self.browser(self.root / "mon-chrome")
        self.assertEqual(self.export(ARGUS_CHROME=str(chosen)), [str(chosen)])
        broken = self.browser(self.root / "casse", fails=True)
        with self.assertRaises(Exception):
            self.export(ARGUS_CHROME=str(broken))
        self.assertEqual(self.log.read_text().split()[-1], str(broken))
        with self.assertRaisesRegex(ValueError, "ARGUS_CHROME"):
            self.export(ARGUS_CHROME=str(self.root / "absent"))

    def test_system_browser_takes_over_when_the_shell_is_missing_or_fails(self):
        system = self.browser(self.bin / "chromium")
        self.assertEqual(self.export(), [str(system)])
        failing = self.shell(1300, fails=True)
        self.assertEqual(self.export()[1:], [str(failing), str(system)])
        self.assertTrue((self.root / "out" / "rapport.pdf").read_bytes().startswith(b"%PDF-"))

    def said(self, **env):
        """A real process, so that what a browser writes straight to the terminal is seen as the user would see it."""
        code = ("import importlib.util, sys; from pathlib import Path; "
                "spec = importlib.util.spec_from_file_location('report', sys.argv[1]); "
                "module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); "
                "module.export('<p>Rapport</p>', Path(sys.argv[2]))")
        done = subprocess.run([sys.executable, "-c", code, report.__file__, str(self.root / "out" / "rapport.pdf")],
                              env={**self.env, "PYTHONDONTWRITEBYTECODE": "1", **env}, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def test_browser_chatter_is_shown_only_for_a_browser_that_fails(self):
        system = self.browser(self.bin / "chromium")
        self.assertEqual(self.said(), (0, ""))
        failing = self.shell(1300, fails=True)
        code, text = self.said()
        self.assertEqual(code, 0)
        self.assertIn(f"bruit de {failing}", text)
        self.assertNotIn(f"bruit de {system}", text)
        code, text = self.said(ARGUS_CHROME=str(failing))
        self.assertNotEqual(code, 0)
        self.assertIn(f"bruit de {failing}", text)
        empty = self.browser(self.root / "sans-pdf", fails="silently")
        code, text = self.said(ARGUS_CHROME=str(empty))
        self.assertNotEqual(code, 0)
        self.assertIn(f"bruit de {empty}", text)

    def test_shell_that_cannot_be_executed_is_skipped(self):
        system = self.browser(self.bin / "chromium")
        locked = self.shell(1300)
        locked.chmod(0o644)
        self.assertEqual(self.export(), [str(system)])

    def test_browsers_path_set_to_zero_or_unset_does_not_break_the_lookup(self):
        system = self.browser(self.bin / "chromium")
        self.assertEqual(self.export(PLAYWRIGHT_BROWSERS_PATH="0"), [str(system)])
        with mock.patch.dict(os.environ, {"PATH": self.env["PATH"], "HOME": str(self.root)}, clear=True):
            report.export("<p>Rapport</p>", self.root / "out" / "defaut.pdf")
        self.assertEqual(self.log.read_text().split()[-1], str(system))


class SingleReadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def counted(self, campaign):
        reads, resolves = [], []
        read_bytes, read_text, resolve = Path.read_bytes, Path.read_text, Path.resolve

        def spy(original, seen):
            def call(path, *args, **kwargs):
                seen.append(path.name)
                return original(path, *args, **kwargs)
            return call

        with mock.patch.object(Path, "read_bytes", spy(read_bytes, reads)), mock.patch.object(Path, "read_text", spy(read_text, reads)), \
                mock.patch.object(Path, "resolve", spy(resolve, resolves)), \
                mock.patch.object(report.ET, "parse", side_effect=AssertionError("second read of the JUnit file")):
            html = report.build_html(campaign, self.base)
        return html, reads, resolves

    def test_each_execution_piece_is_read_once(self):
        (self.base / "mobile").mkdir()
        (self.base / "mobile" / "exit-code.txt").write_text("0")
        (self.base / "mobile" / "junit.xml").write_text('<testsuites><testsuite><testcase name="Période"/></testsuite></testsuites>')
        (self.base / "results.json").write_text(json.dumps({"config": {}, "suites": [{"title": "a.spec.ts", "specs": [
            {"title": "Accueil", "tests": [{"projectName": "chromium", "status": "expected", "results": [{"status": "passed"}]}]}]}]}))
        html, reads, _ = self.counted({"title": "T", "scope": "S", "build": "B", "targets": [
            {"label": "Android", "planned": ["Période"], "maestro": "mobile"},
            {"label": "Web", "planned": ["chromium › a.spec.ts › Accueil"], "playwright": "results.json"}]})
        self.assertIn("Parcours vérifiés", html)
        self.assertEqual((reads.count("junit.xml"), reads.count("results.json")), (1, 1))

    def test_campaign_folder_is_resolved_once_whatever_the_number_of_proofs(self):
        names = [f"Contrôle {n}" for n in range(6)]
        for n in range(6):
            (self.base / f"preuve-{n}.txt").write_text("vu")
        html, _, resolves = self.counted({"title": "T", "scope": "S", "build": "B", "targets": [{"label": "Web", "planned": names, "observations": [
            {"name": name, "status": "pass", "evidence": f"preuve-{n}.txt"} for n, name in enumerate(names)]}]})
        self.assertIn("6 / 6", html)
        self.assertEqual(resolves.count(self.base.name), 1)


    def test_proofs_outside_the_campaign_folder_are_still_refused(self):
        inside = self.base / "campagne"
        inside.mkdir()
        (self.base / "dehors.txt").write_text("vu")
        (self.base / "dehors.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (inside / "preuve.txt").write_text("vu")
        link = self.base / "lien"
        link.symlink_to(inside, target_is_directory=True)

        def render(evidence, **note):
            return report.build_html({"title": "T", "scope": "S", "build": "B", "targets": [{
                "label": "Web", "planned": ["Contrôle"], "notes": {"Contrôle": note} if note else {},
                "observations": [{"name": "Contrôle", "status": "pass", "evidence": evidence}]}]}, link)

        self.assertIn("1 / 1", render("preuve.txt"))
        outside = render("../dehors.txt")
        self.assertIn("Pièce justificative absente ou vide", outside)
        self.assertIn("0 / 1", outside)
        (inside / "dedans.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        self.assertIn("data:image/png", render("preuve.txt", screenshot="dedans.png"))
        self.assertNotIn("data:image/png", render("preuve.txt", screenshot="../dehors.png"))

if __name__ == "__main__":
    unittest.main()
