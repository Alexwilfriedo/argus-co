"""Form scenarios derived from an inventory cover more than the display of the form."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

from test_campaign import campaign
from test_report import SKILL

spec = importlib.util.spec_from_file_location("forms", SKILL / "scripts" / "forms.py")
forms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(forms)


def inventory(**oracles):
    fields = [
        {"name": "nom", "type": "text", "required": True, "visible": True, "maxlength": "40", "minlength": "2"},
        {"name": "email", "type": "email", "required": True, "visible": True},
        {"name": "profil", "type": "select", "required": True, "visible": True, "options": ["adulte", "enfant", "groupe"]},
        {"name": "age", "type": "number", "required": True, "visible": False, "min": "6", "max": "17"},
        {"name": "jour", "type": "date", "visible": True, "min": "2030-03-01", "max": "2030-03-31"},
        {"name": "code", "type": "text", "visible": True, "pattern": "[A-Z]{3}", "example": "ABC"},
        {"name": "infolettre", "type": "checkbox", "visible": True},
        {"name": "accord", "type": "checkbox", "required": True, "visible": True},
    ]
    form = {"id": "inscription", "method": "post", "cancel": "Annuler", "fields": fields, "oracles": oracles,
            "dependencies": [{"when": {"field": "profil", "value": "enfant"}, "shows": ["age"], "hides": ["code"], "requires": ["age"]}]}
    return {"screens": [{"id": "nouvelle", "url": "/inscriptions/nouvelle", "title": "Inscription", "roles": ["visiteur"],
                         "forms": [form]}]}


class DeriveTest(unittest.TestCase):
    def derive(self, **oracles):
        scenarios, self.notes = forms.derive(inventory(**oracles), ["web"])
        return {scenario["id"]: scenario for scenario in scenarios}

    def setUp(self):
        self.plan = self.derive(reread="/inscriptions", marker="nom",
                                edit={"label": "Modifier", "field": "email", "value": "qa.modifie@example.test"})

    def test_every_technique_is_planned_with_stable_ids(self):
        expected = {"VALIDE", "VIDE-NOM", "VIDE-EMAIL", "VIDE-PROFIL", "VIDE-ACCORD", "FORMAT-EMAIL", "MOTIF-CODE",
                    "LONGUEUR-NOM-MAX", "LONGUEUR-NOM-SUR-MAX", "LONGUEUR-NOM-SOUS-MIN", "BORNE-JOUR-MIN",
                    "BORNE-JOUR-SOUS-MIN", "BORNE-JOUR-MAX", "BORNE-JOUR-SUR-MAX", "CHOIX-PROFIL-GROUPE",
                    "COND-PROFIL-ENFANT", "COND-PROFIL-ENFANT-VIDE-AGE", "SERVEUR-VIDE-EMAIL", "CORRECTION", "DOUBLE",
                    "RECHARGEMENT", "ANNULATION", "MODIFICATION-EMAIL", "MODIFICATION-REFUS-EMAIL"}
        self.assertEqual({key[len("FRM-INSCRIPTION-"):] for key in self.plan}, expected)
        self.assertEqual(list(self.plan), list(self.derive(reread="/inscriptions", marker="nom", edit={
            "label": "Modifier", "field": "email", "value": "qa.modifie@example.test"})))
        markers = [s["data"]["nom"] for s in self.plan.values() if s["data"].get("nom", "").startswith("Qa Argus")]
        self.assertEqual(len(markers), len(set(markers)))

    def test_refusal_checks_absence_after_reload(self):
        run = self.plan["FRM-INSCRIPTION-VIDE-EMAIL"]["run"]
        marker = self.plan["FRM-INSCRIPTION-VIDE-EMAIL"]["data"]["nom"]
        self.assertIn({"fill": "email", "value": ""}, run)
        self.assertEqual(run[-4:], [{"expect": "refused"}, {"goto": "/inscriptions"}, {"reload": True},
                                    {"expectNoText": marker}])
        self.assertIn({"uncheck": "accord"}, self.plan["FRM-INSCRIPTION-VIDE-ACCORD"]["run"])
        self.assertNotIn({"check": "infolettre"}, run)

    def test_acceptance_rereads_the_record_after_reload(self):
        scenario = self.plan["FRM-INSCRIPTION-VALIDE"]
        marker = scenario["data"]["nom"]
        self.assertEqual(scenario["run"][-4:], [{"expect": "accepted"}, {"goto": "/inscriptions"}, {"reload": True},
                                                {"expectText": marker}])
        self.assertEqual(scenario["severity"], "critical")
        self.assertIn("Recharger la page", scenario["steps"])
        self.assertEqual(len(scenario["steps"]), len(scenario["run"]))
        self.assertEqual(scenario["fields"], ["accord", "code", "email", "infolettre", "jour", "nom", "profil"])

    def test_bounds_use_the_values_on_each_side(self):
        value = lambda key, field: next(s["value"] for s in self.plan[f"FRM-INSCRIPTION-{key}"]["run"] if s.get("fill") == field)
        self.assertEqual([value(f"BORNE-JOUR-{k}", "jour") for k in ("SOUS-MIN", "MIN", "MAX", "SUR-MAX")],
                         ["2030-02-28", "2030-03-01", "2030-03-31", "2030-04-01"])
        self.assertEqual(len(value("LONGUEUR-NOM-SUR-MAX", "nom")), 41)
        self.assertEqual(len(value("LONGUEUR-NOM-SOUS-MIN", "nom")), 1)
        self.assertEqual(self.plan["FRM-INSCRIPTION-LONGUEUR-NOM-SOUS-MIN"]["run"][-1], {"expect": "refused"})
        self.assertEqual(value("FORMAT-EMAIL", "email"), "qa.argus@")
        self.assertEqual(forms.shift({"type": "number", "max": "17"}, "max", 1), "18")
        self.assertEqual(forms.shift({"type": "number", "min": "0.5", "step": "0.5"}, "min", -1), "0")

    def test_conditional_fields_are_shown_filled_and_required(self):
        run = self.plan["FRM-INSCRIPTION-COND-PROFIL-ENFANT"]["run"]
        self.assertIn({"expectVisible": "age"}, run)
        self.assertIn({"expectHidden": "code"}, run)
        self.assertNotIn("code", [step.get("fill") for step in run])
        self.assertLess(run.index({"select": "profil", "value": "enfant"}), run.index({"fill": "age", "value": "6"}))
        empty = self.plan["FRM-INSCRIPTION-COND-PROFIL-ENFANT-VIDE-AGE"]["run"]
        self.assertIn({"fill": "age", "value": ""}, empty)
        self.assertIn({"expect": "refused"}, empty)

    def test_server_correction_double_submit_and_edit(self):
        self.assertIn({"submit": "inscription", "bypassClient": True}, self.plan["FRM-INSCRIPTION-SERVEUR-VIDE-EMAIL"]["run"])
        correction = self.plan["FRM-INSCRIPTION-CORRECTION"]["run"]
        self.assertEqual([s["expect"] for s in correction if "expect" in s], ["refused", "accepted"])
        self.assertIn({"expectValue": "nom", "value": self.plan["FRM-INSCRIPTION-CORRECTION"]["data"]["nom"]}, correction)
        double = self.plan["FRM-INSCRIPTION-DOUBLE"]["run"]
        self.assertIn({"submit": "inscription", "times": 2}, double)
        self.assertEqual(double[-1]["count"], 1)
        self.assertIn({"click": "Annuler"}, self.plan["FRM-INSCRIPTION-ANNULATION"]["run"])
        edit = self.plan["FRM-INSCRIPTION-MODIFICATION-EMAIL"]["run"]
        self.assertEqual(edit[-2:], [{"reload": True}, {"expectValue": "email", "value": "qa.modifie@example.test"}])
        refused = self.plan["FRM-INSCRIPTION-MODIFICATION-REFUS-EMAIL"]["run"]
        created = next(step["value"] for step in refused if step.get("fill") == "email")
        self.assertRegex(created, r"^qa\.argus\.[a-z]{2}@example\.test$")
        self.assertEqual(refused[-1], {"expectValue": "email", "value": created})
        own = next(step["value"] for step in refused if step.get("fill") == "nom")
        self.assertEqual({step["clickIn"] for step in refused if "clickIn" in step}, {own})
        emails = {next(s["value"] for s in plan["run"] if s.get("fill") == "email") for plan in self.plan.values()}
        self.assertGreater(len(emails), 15)
        long = self.plan["FRM-INSCRIPTION-LONGUEUR-NOM-SUR-MAX"]["run"]
        self.assertIn({"fill": "nom", "value": "a" * 41, "raw": True}, long)
        self.assertEqual(long[-1], {"expectNoText": "a" * 41})

    def test_missing_reread_screen_is_a_stated_gap(self):
        plan = self.derive()
        self.assertNotIn("FRM-INSCRIPTION-MODIFICATION-EMAIL", plan)
        self.assertNotIn("FRM-INSCRIPTION-ANNULATION", {k for k, s in plan.items() if s["run"][-1].get("expectNoText")})
        self.assertTrue(all("reste à vérifier" in scenario["hypothesis"] for scenario in plan.values()))
        self.assertIn("relecture non renseigné", " ".join(self.notes))
        self.assertIn("Règles métier non observables", self.notes[-1])
        skipped = inventory(reread="/inscriptions", marker="nom", success="Inscription enregistrée")
        skipped["screens"][0]["forms"].append({"id": "connexion", "skip": "identifiants non fournis", "fields": [{"name": "x"}]})
        scenarios, notes = forms.derive(skipped, ["web"])
        self.assertFalse([s for s in scenarios if s["form"] == "connexion"])
        self.assertIn("connexion · hors périmètre : identifiants non fournis", notes)
        self.assertIn({"expectText": "Inscription enregistrée"}, scenarios[0]["run"])
        skipped["screens"][0]["forms"][0]["fields"][2]["blank"] = False
        self.assertNotIn("FRM-INSCRIPTION-VIDE-PROFIL", [s["id"] for s in forms.derive(skipped, ["web"])[0]])

    def test_derived_plan_enters_the_campaign_and_measures_field_coverage(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "inventaire.json").write_text(json.dumps(inventory(reread="/inscriptions", marker="nom")))
            base = root / "campagne"
            campaign.init(base, "Atelier", "b1", "local", "Synthétique", [{"id": "web", "label": "Web"}])
            with contextlib.redirect_stdout(io.StringIO()):
                forms.main([str(root / "inventaire.json"), str(root / "plan.json"), "--target", "web"])
                campaign.main(["inventory", str(base), str(root / "inventaire.json")])
                campaign.main(["plan-add", str(base), str(root / "plan.json")])
            campaign.freeze(base)
            state = campaign.load_state(base)
        form = state["forms"][0]
        self.assertEqual((form["fields"], form["planned_fields"], form["uncovered"]), (8, 8, []))
        self.assertEqual(state["totals"]["planned"], state["totals"]["cases"])


if __name__ == "__main__":
    unittest.main()
