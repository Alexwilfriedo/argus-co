"""Derive form scenarios from an inventory: each one checks a visible effect, not a display."""
import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import re
import sys

TEXT = {"text", "search", "textarea", "password", "tel", "url", "email"}


def slug(value):
    return re.sub(r"[^A-Z0-9]+", "-", str(value).upper()).strip("-") or "X"


def sample(field, code="aa"):
    """A valid synthetic value for the field, or the example the inventory gives; `code` keeps e-mails distinct."""
    if field.get("example") not in (None, ""):
        return str(field["example"])
    kind = field.get("type", "text")
    if kind in {"select", "radio"}:
        return (field.get("options") or [""])[0]
    if kind in {"number", "range"}:
        return str(field.get("min") or field.get("max") or 1)
    if kind == "date":
        return field.get("min") or field.get("max") or "2030-01-15"
    fixed = {"email": f"qa.argus.{code}@example.test", "tel": "0700000000", "url": "https://example.test/qa",
             "time": "10:30", "password": "Qa-argus-2030!", "checkbox": "on"}
    text = fixed.get(kind, "qa argus")
    text = text.ljust(int(field.get("minlength") or 0), "a")
    return text[:int(field["maxlength"])] if field.get("maxlength") else text


def can_be_empty(field):
    """False for a list without an empty choice or a radio group: the user cannot leave it empty."""
    return field.get("blank") is not False and field.get("type") != "radio"


def shift(field, bound, delta):
    """The value just inside or outside a numeric or date bound."""
    raw = field[bound]
    if field.get("type") == "date":
        return (date.fromisoformat(raw) + timedelta(days=delta)).isoformat()
    step = float(field.get("step") or 1) if field.get("step") not in (None, "any") else 1
    value = float(raw) + delta * step
    return str(int(value)) if value == int(value) else str(value)


def say(step):
    """A step as the reader of the plan sees it."""
    key = next(iter(step))
    value = step.get("value", "")
    return {
        "goto": lambda: f"Ouvrir {step['goto']}",
        "fill": lambda: f"Saisir « {value} » dans {step['fill']}" if value != "" else f"Laisser {step['fill']} vide",
        "select": lambda: f"Choisir « {value} » pour {step['select']}",
        "check": lambda: f"Cocher {step['check']}" + (f" « {value} »" if value else ""),
        "uncheck": lambda: f"Décocher {step['uncheck']}",
        "click": lambda: f"Activer « {step['click']} »",
        "clickIn": lambda: f"Sur la ligne « {step['clickIn']} », activer « {step['label']} »",
        "submit": lambda: ("Soumettre deux fois de suite" if step.get("times", 1) > 1 else "Soumettre le formulaire")
        + (" en neutralisant la validation du navigateur" if step.get("bypassClient") else ""),
        "expect": lambda: "Constater l’acceptation, sans message d’erreur" if step["expect"] == "accepted"
        else "Constater le refus et son message d’erreur",
        "expectText": lambda: f"Vérifier que « {step['expectText']} » est affiché",
        "expectNoText": lambda: f"Vérifier que « {step['expectNoText']} » est absent",
        "expectVisible": lambda: f"Vérifier que le champ {step['expectVisible']} est affiché",
        "expectHidden": lambda: f"Vérifier que le champ {step['expectHidden']} est masqué",
        "expectValue": lambda: f"Vérifier que {step['expectValue']} contient « {value} »",
        "expectCount": lambda: f"Vérifier que « {step['expectCount']} » apparaît {step['count']} fois",
        "reload": lambda: "Recharger la page",
        "shot": lambda: f"Capturer l’écran ({step['shot']})",
    }[key]()


class FormPlan:
    """Scenarios of one form. `oracles` say where a record is read back and which field marks it."""

    def __init__(self, screen, form, role, targets):
        self.screen, self.form, self.role, self.targets = screen, form, role, targets
        self.oracles = form.get("oracles", {})
        self.fields = {field["name"]: field for field in form.get("fields", [])}
        self.base = [f for f in self.fields.values() if f.get("visible", True) and not f.get("disabled")]
        self.marker = self.oracles.get("marker", "")
        self.reread = self.oracles.get("reread", "")
        self.prefix = f"FRM-{slug(form.get('id', 'formulaire'))}"
        self.scenarios, self.code = [], "aa"

    def sample(self, field):
        return sample(field, self.code)

    def mark(self):
        number = len(self.scenarios)
        self.code = "abcdefghijklmnopqrstuvwxyz"[number // 26 % 26] + "abcdefghijklmnopqrstuvwxyz"[number % 26]
        return self.oracles.get("marker_template", "Qa Argus {code}").format(code=self.code)

    def enter(self, field, value):
        kind = field.get("type", "text")
        if kind == "select":
            return {"select": field["name"], "value": value}
        if kind == "radio":
            return {"check": field["name"], "value": value}
        if kind == "checkbox":
            return {"check": field["name"]} if value else {"uncheck": field["name"]}
        return {"fill": field["name"], "value": value}

    def fill(self, marker, overrides=None, extra=()):
        """Open the screen and enter a valid value in every field shown by default, then the branch fields."""
        overrides = overrides or {}
        steps = [{"goto": self.screen["url"]}]
        hidden = {name for dep in self.form.get("dependencies", []) for name in dep.get("hides", [])
                  if overrides.get(dep["when"]["field"]) == dep["when"]["value"]}
        for field in [*self.base, *extra]:
            if field["name"] in hidden:
                continue
            if field["name"] in overrides:
                value = overrides[field["name"]]
            elif field["name"] == self.marker:
                value = marker
            elif field.get("type") == "checkbox" and not field.get("required"):
                continue
            else:
                value = self.sample(field)
            steps.append(self.enter(field, value))
        return steps

    def submit(self, **options):
        return {"submit": self.form.get("id", ""), **options}

    def kept(self, marker, count=None):
        """Read the record back on its listing screen, after a reload."""
        if not self.reread or not self.marker:
            return []
        last = {"expectText": marker} if count is None else {"expectCount": marker, "count": count}
        return [{"goto": self.reread}, {"reload": True}, last]

    def absent(self, marker):
        return [{"goto": self.reread}, {"reload": True}, {"expectNoText": marker}] if self.reread and self.marker else []

    def add(self, key, title, technique, run, expected, fields, severity="major", hypothesis=""):
        if not (self.reread and self.marker):
            hypothesis = (hypothesis + " " if hypothesis else "") + \
                "Écran de relecture ou champ repère non renseigné : l’effet persistant reste à vérifier."
        self.scenarios.append({
            "id": f"{self.prefix}-{key}", "title": title, "feature": self.form.get("feature") or self.screen.get("title") or self.screen["id"],
            "role": self.role, "targets": self.targets, "severity": severity, "technique": technique,
            "form": self.form.get("id", ""), "fields": sorted(fields), "screen": self.screen["id"],
            "preconditions": [f"Rôle {self.role} connecté ou accessible", f"Écran {self.screen['url']} atteignable",
                              "Environnement synthétique autorisé en écriture"],
            "data": {step.get("fill") or step.get("select") or step.get("check"): step.get("value", "coché")
                     for step in run if any(k in step for k in ("fill", "select", "check"))},
            "steps": [say(step) for step in run], "run": run, "expected": expected,
            "source": f"Inventaire · formulaire {self.form.get('id', '')}", "hypothesis": hypothesis})

    def refusal(self, key, title, technique, field, value, extra=(), prelude=(), hypothesis="", bypass=False):
        """A refused submission; `bypass` sets the value past the browser so that the server has to refuse it."""
        marker = self.mark()
        overrides = {**dict(prelude), field["name"]: value}
        # When the refused value sits in the marker field it is the only trace to look for, if distinctive enough.
        probe = marker if field["name"] != self.marker else value if len(str(value)) >= 8 else ""
        run = [*self.fill(marker, overrides, extra), self.submit(**({"bypassClient": True} if bypass else {})),
               {"expect": "refused"}, *(self.absent(probe) if probe else [])]
        for step in run if bypass else []:
            if step.get("fill") == field["name"]:
                step["raw"] = True
        self.add(key, title, technique, run,
                 "Le formulaire est refusé avec un message, et aucun enregistrement n’apparaît à la relecture.",
                 {field["name"], *dict(prelude)}, hypothesis=hypothesis)

    def acceptance(self, key, title, technique, overrides, fields, extra=(), severity="major", hypothesis=""):
        marker = self.mark()
        shown = [{"expectText": self.oracles["success"]}] if self.oracles.get("success") else []
        self.add(key, title, technique, [*self.fill(marker, overrides, extra), self.submit(), {"expect": "accepted"},
                                         *shown, *self.kept(marker)],
                 "Le formulaire est accepté et l’enregistrement est relu après rechargement.", fields,
                 severity=severity, hypothesis=hypothesis)

    def derive(self):
        names = {field["name"] for field in self.base}
        self.acceptance("VALIDE", "Création avec des valeurs valides", "Création valide et relecture", {}, names, severity="critical")
        for field in self.base:
            name, key, kind = field["name"], slug(field["name"]), field.get("type", "text")
            if field.get("required") and can_be_empty(field):
                empty = False if kind == "checkbox" else ""
                self.refusal(f"VIDE-{key}", f"Champ obligatoire {name} laissé vide", "Valeur vide", field, empty)
            wrong = {"email": "qa.argus@", "url": "pas une url"}.get(kind)
            if kind == "number" and field.get("step") in (None, "1"):
                wrong = "1.5" if not field.get("min") else str(float(field["min"]) + 0.5)
            if wrong:
                self.refusal(f"FORMAT-{key}", f"Format invalide pour {name}", "Format invalide", field, wrong)
            if field.get("pattern"):
                self.refusal(f"MOTIF-{key}", f"Valeur hors motif pour {name}", "Format invalide", field, "§§§",
                             hypothesis=f"« §§§ » est supposé hors du motif {field['pattern']}.")
            if kind in {"number", "range", "date"}:
                for bound, inside, outside in (("min", "MIN", "SOUS-MIN"), ("max", "MAX", "SUR-MAX")):
                    if field.get(bound) in (None, ""):
                        continue
                    delta = -1 if bound == "min" else 1
                    self.acceptance(f"BORNE-{key}-{inside}", f"{name} à sa borne {bound} ({field[bound]})", "Borne acceptée",
                                    {name: str(field[bound])}, {name})
                    self.refusal(f"BORNE-{key}-{outside}", f"{name} juste hors de sa borne {bound}", "Borne refusée",
                                 field, shift(field, bound, delta))
            if kind in TEXT and field.get("maxlength"):
                size = int(field["maxlength"])
                self.acceptance(f"LONGUEUR-{key}-MAX", f"{name} à sa longueur maximale ({size})", "Borne acceptée",
                                {name: self.sample(field).ljust(size, "a")[:size]} if name != self.marker else {}, {name})
                self.refusal(f"LONGUEUR-{key}-SUR-MAX", f"{name} au-delà de {size} caractères, côté serveur", "Erreur serveur",
                             field, "a" * (size + 1), bypass=True)
            if kind in TEXT and field.get("minlength") and int(field["minlength"]) > 1:
                self.refusal(f"LONGUEUR-{key}-SOUS-MIN", f"{name} sous sa longueur minimale", "Borne refusée", field,
                             "a" * (int(field["minlength"]) - 1))
            if kind == "select" and len(field.get("options") or []) > 1:
                last = field["options"][-1]
                if not any(d["when"] == {"field": name, "value": last} for d in self.form.get("dependencies", [])):
                    self.acceptance(f"CHOIX-{key}-{slug(last)}", f"{name} avec le choix « {last} »", "Sélecteur", {name: last}, {name})
        for dep in self.form.get("dependencies", []):
            trigger, value = dep["when"]["field"], dep["when"]["value"]
            key = f"COND-{slug(trigger)}-{slug(value)}"
            shown = [self.fields[name] for name in dep.get("shows", []) if name in self.fields]
            marker = self.mark()
            visible = [{"expectVisible": name} for name in dep.get("shows", [])] + [{"expectHidden": name} for name in dep.get("hides", [])]
            first = self.fill(marker, {trigger: value})
            self.add(key, f"Champs liés à {trigger} = « {value} »", "Champs liés et conditionnels",
                     [*first, *visible, *[self.enter(f, self.sample(f)) for f in shown], self.submit(), {"expect": "accepted"}, *self.kept(marker)],
                     "Les champs liés s’affichent ou se masquent, puis l’enregistrement est relu après rechargement.",
                     {trigger, *dep.get("shows", []), *dep.get("hides", [])}, severity="critical")
            for name in dep.get("requires", []):
                if name in self.fields:
                    others = [f for f in shown if f["name"] != name]
                    self.refusal(f"{key}-VIDE-{slug(name)}", f"{name} vide alors que {trigger} = « {value} » l’exige",
                                 "Champs liés et conditionnels", self.fields[name], "", extra=[*others, self.fields[name]],
                                 prelude=[(trigger, value)])
        required = next((f for f in self.base if f.get("required") and f["name"] != self.marker
                         and f.get("type") != "checkbox" and can_be_empty(f)), None)
        if required:
            marker, name = self.mark(), required["name"]
            self.add(f"SERVEUR-VIDE-{slug(name)}", f"Contrôle côté serveur de {name}", "Erreur serveur",
                     [*self.fill(marker, {name: ""}), self.submit(bypassClient=True), {"expect": "refused"}, *self.absent(marker)],
                     "Sans validation du navigateur, le serveur refuse la demande et rien n’est enregistré.", {name}, severity="critical")
            marker = self.mark()
            keep = [{"expectValue": self.marker, "value": marker}] if self.marker else []
            self.add("CORRECTION", "Correction après un refus", "Correction",
                     [*self.fill(marker, {name: ""}), self.submit(), {"expect": "refused"}, *keep, self.enter(required, self.sample(required)),
                      self.submit(), {"expect": "accepted"}, *self.kept(marker)],
                     "Après refus la saisie est conservée ; une fois corrigé, l’enregistrement est relu après rechargement.", {name})
        marker = self.mark()
        self.add("DOUBLE", "Double soumission", "Double soumission",
                 [*self.fill(marker), self.submit(times=2), *self.kept(marker, 1)],
                 "Deux validations rapprochées ne créent qu’un seul enregistrement.", names, severity="critical")
        marker = self.mark()
        self.add("RECHARGEMENT", "Rechargement après validation", "Navigation et relecture",
                 [*self.fill(marker), self.submit(), {"expect": "accepted"}, {"reload": True}, *self.kept(marker, 1)],
                 "Recharger la page de résultat ne crée pas de doublon.", names, severity="critical")
        marker = self.mark()
        leave = [{"click": self.form["cancel"]}] if self.form.get("cancel") else [{"goto": self.reread or "/"}]
        self.add("ANNULATION" if self.form.get("cancel") else "ABANDON", "Saisie abandonnée avant validation", "Annulation",
                 [*self.fill(marker), *leave, *self.absent(marker)], "Quitter sans valider n’enregistre rien.", names, severity="minor")
        edit = self.oracles.get("edit")
        if edit and self.reread and self.marker and edit.get("field") in self.fields:
            field, marker = self.fields[edit["field"]], self.mark()

            def reopen(row):
                return [{"goto": self.reread}, {"clickIn": row, "label": edit.get("label", "Modifier")}]
            create = [*self.fill(marker), self.submit(), {"expect": "accepted"}]
            self.add(f"MODIFICATION-{slug(field['name'])}", f"Modification de {field['name']} et relecture", "Modification",
                     [*create, *reopen(marker), self.enter(field, edit["value"]), {"submit": edit.get("form", "")},
                      {"expect": "accepted"}, *reopen(marker), {"reload": True}, {"expectValue": field["name"], "value": edit["value"]}],
                     "La nouvelle valeur est relue après rechargement, pas seulement affichée après validation.",
                     {field["name"]}, severity="critical")
            if field.get("required"):
                marker = self.mark()
                create = [*self.fill(marker), self.submit(), {"expect": "accepted"}]
                self.add(f"MODIFICATION-REFUS-{slug(field['name'])}", f"Modification refusée de {field['name']}", "Modification",
                         [*create, *reopen(marker), self.enter(field, ""), {"submit": edit.get("form", "")}, {"expect": "refused"},
                          *reopen(marker), {"reload": True}, {"expectValue": field["name"], "value": self.sample(field)}],
                         "La modification invalide est refusée et l’ancienne valeur est relue après rechargement.", {field["name"]})
        return self.scenarios


def derive(inventory, targets, role=None):
    """All form scenarios of the inventory, with the gaps that keep some effects unverified."""
    scenarios, notes = [], []
    for screen in inventory.get("screens", []):
        for form in screen.get("forms", []):
            if form.get("skip") or not form.get("fields"):
                notes.extend([f"{form.get('id')} · hors périmètre : {form['skip']}"] if form.get("skip") else [])
                continue
            actor = role or form.get("role") or (screen.get("roles") or ["anonyme"])[0]
            scenarios.extend(FormPlan(screen, form, actor, targets).derive())
            for field in form["fields"]:
                if field.get("type") == "file":
                    notes.append(f"{form.get('id')} · champ fichier {field['name']} : scénarios à écrire à la main.")
            if not form.get("oracles", {}).get("reread"):
                notes.append(f"{form.get('id')} · écran de relecture non renseigné : persistance non vérifiée par les scénarios dérivés.")
    notes.append("Règles métier non observables (unicité, quotas, droits, calculs) : à ajouter depuis leurs sources.")
    return scenarios, notes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--target", action="append", required=True)
    parser.add_argument("--role")
    args = parser.parse_args(argv)
    try:
        scenarios, notes = derive(json.loads(args.inventory.read_text(encoding="utf-8")), args.target, args.role)
        args.output.write_text(json.dumps({"scenarios": scenarios}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"Scénarios de formulaires · {error}\n")
    print(f"{len(scenarios)} scénario(s) dérivé(s) → {args.output}")
    for note in notes:
        print(f"À compléter · {note}")


if __name__ == "__main__":
    main(sys.argv[1:])
