# Argus for Codex

Argus is a Codex plugin for QA/QE work on web and native mobile applications. It runs Android and iOS flows with Maestro and produces PDF campaign reports. It can help Codex run
or prepare live audits, demo captures, and a deterministic `@playwright/test`
non-regression harness with visual regression, accessibility, Core Web Vitals,
links, console/network health, security checks, JSON/JUnit/HTML reports, and CI
gating.

This repository is structured as a Codex marketplace:

```text
.agents/plugins/marketplace.json
plugins/argus/
  .codex-plugin/plugin.json
  skills/argus/
    SKILL.md
    references/
    scripts/install.sh
    scripts/campaign.py
    scripts/forms.py
    scripts/dashboard.py
    assets/scaffold/
```

## Nouveautés de la 1.2

> **Déjà installé ?** Le parcours de mise à jour est décrit plus bas : [Déjà installé ?](#déjà-installé-)

Depuis la 1.1.x, Argus ne se contente plus de remettre un rapport à la fin : il mène la recette comme une campagne que l’on suit de bout en bout. Exemple sur une application d’inscription à un atelier (application factice fournie avec les tests de ce dépôt, données synthétiques) :

> « Explore l’application de recette, montre-moi ton plan, puis teste le formulaire d’inscription. »

**1. Découverte, puis plan avant toute exécution.** Argus parcourt l’application en lecture seule, relève écrans, rôles, formulaires et champs, puis propose son plan : ici 4 écrans, 2 formulaires, 27 cas. Rien n’est lancé avant que le plan soit montré. Une fois figé, le plan se conserve et une découverte tardive s’y ajoute avec son motif.

![Page « Plan » du tableau de bord : Argus a exploré l’application et propose 27 cas, rangés par fonction](docs/images/plan.png)

*Le plan proposé après l’exploration, fonction par fonction.*

**2. Formulaires vérifiés sur leur effet.** Les cas d’un formulaire sont dérivés de l’inventaire : valeurs valides, champs vides, bornes, formats, champs liés, refus du navigateur puis du serveur, double soumission, modification, relecture après rechargement. Chaque cas vérifie l’effet (la valeur relue, ou son absence après un refus), pas seulement l’affichage.

**3. Suivi en direct.** Le tableau de bord local s’ouvre dès le plan, à une adresse `http://127.0.0.1:8787` qui ne change pas (port au choix). La même page montre l’exploration, le plan, puis chaque cas qui passe par « en cours » avant de recevoir son résultat. Six états sont distingués et un succès sans vidéo lisible n’est jamais affiché en vert.

![Accueil de la campagne de démonstration : 24 cas réussis, 2 échoués, 1 bloqué, avec la couverture par fonction et par rôle](docs/images/campagne.png)

*La campagne de démonstration à sa clôture : 24 réussis, 2 échoués, 1 bloqué.*

**4. Tentatives, vidéo et captures de chaque défaut.** Chaque cas a un lien stable. On y lit les étapes et leur durée, l’attendu et l’observé, la vidéo du test avec un repère par étape, la capture prise au moment de l’échec et toutes les tentatives : une relance s’ajoute aux précédentes, le premier échec reste visible.

![Page d’un cas en échec : étapes, attendu et observé, vidéo avec ses repères et capture de l’écran au moment de l’échec](docs/images/cas-en-echec.png)

*Un défaut de l’application de démonstration : deux validations rapprochées créent deux inscriptions.*

**5. Bilan PDF.** À la clôture, la campagne produit un PDF lisible hors ligne à partir du même plan et des mêmes résultats, y compris quand des cas restent non vérifiés.

**6. Affichage adaptatif.** Le tableau de bord se lit du téléphone au grand écran, sans défilement horizontal ni mot coupé (contrôlé de 390 à 1440 px).

<img src="docs/images/telephone-cas.png" alt="Le même cas en échec sur un écran de téléphone : la vidéo passe avant les étapes" width="300">

*Le même cas sur téléphone : la preuve d’abord, les étapes ensuite.*

**7. Plus rapide.** Le PDF s’exporte avec le navigateur que Playwright a déjà installé, chaque résultat n’est lu qu’une fois et les tests se lancent sans passer par `npx`. Sur la démonstration, la campagne dure environ 13 % de moins et l’export du PDF passe de 0,7 s à 0,3 s.

Détail du parcours : [Parcours de campagne](plugins/argus/skills/argus/references/campaign.md) · [Génération du PDF](plugins/argus/skills/argus/references/pdf.md)

## Android, iOS et rapport PDF

Demander à Argus de tester un binaire local, par exemple « Vérifie le refus des périodes inversées sur Android et iOS et remets le rapport PDF ». Argus prépare les cas métier, exécute les flows Maestro sur chaque appareil et rapproche le plan des résultats observés. Un produit mixte peut réunir les résultats Playwright, Maestro et les contrôles exploratoires dans le même PDF.

[Guide Maestro](plugins/argus/skills/argus/references/mobile.md) · [Génération du PDF](plugins/argus/skills/argus/references/pdf.md)

## Campagne suivie et tableau de bord local

Demander par exemple « Explore l’application de recette, montre-moi ton plan, puis teste les formulaires ». Argus explore sans rien modifier, présente son plan avant d’exécuter, puis tient à jour un tableau de bord local : progression, couverture par fonction et par rôle, un lien stable par cas, la vidéo de chaque test exécuté, les captures de chaque problème, les tentatives et les durées. Six états sont distingués (prévu, en cours, réussi, échoué, bloqué, non exécuté) et un succès sans vidéo lisible n’est jamais affiché en vert. Le dossier de campagne reste sur la machine, ignoré par Git.

[Parcours de campagne](plugins/argus/skills/argus/references/campaign.md)

Le tableau de bord embarque la police JetBrains Mono, distribuée sous licence SIL Open Font License 1.1 (`plugins/argus/skills/argus/assets/dashboard/JetBrainsMono-OFL.txt`).

## Déjà installé ?

Les commandes `codex plugin …` se tapent dans un terminal. Elles ne demandent pas de compte.

### 1. Reconnaître son installation et sa version

```bash
codex plugin marketplace list
grep -A3 'marketplaces.personal' ~/.codex/config.toml
ls ~/.codex/plugins/cache/personal/argus/
```

La première commande montre la place de marché `personal` et son dossier. La deuxième dit d’où elle vient : `source_type = "local"` (un clone ou un dossier exporté, dont `source` donne le chemin) ou `source_type = "git"` (le dépôt GitHub). La troisième donne la version installée : c’est le nom du dossier, par exemple `1.1.1`.

### 2. Savoir quelle version on va recevoir

Une place de marché Git suit la branche par défaut du dépôt, `main`, et une place de marché locale suit le dossier tel qu’il est. Une version encore en pull request n’est dans aucun des deux : les pull requests de ce dépôt visent `develop`, et la 1.2.2 n’arrive sur `main` qu’une fois `develop` promue. Pour lire la version que porte une branche :

```bash
curl -fsS https://raw.githubusercontent.com/Alexwilfriedo/argus-co/main/plugins/argus/.codex-plugin/plugin.json | grep '"version"'
curl -fsS https://raw.githubusercontent.com/Alexwilfriedo/argus-co/develop/plugins/argus/.codex-plugin/plugin.json | grep '"version"'
```

Pour installer depuis une branche précise (`develop`, ou la branche d’une pull request à essayer), dans une installation neuve ou après `codex plugin marketplace remove personal` :

```bash
codex plugin marketplace add Alexwilfriedo/argus-co --ref <branche>
codex plugin add argus@personal
```

### 3. Mettre à jour

`codex plugin add` remplace le dossier de l’ancienne version. Terminer d’abord les fils Codex en cours : ils lisent encore ce dossier.

**Place de marché locale, depuis un clone**

```bash
git -C /path/to/argus-co pull
codex plugin add argus@personal
```

**Place de marché Git**

```bash
codex plugin marketplace upgrade personal
codex plugin add argus@personal
```

**Source locale figée (un dossier exporté, sans Git)** : poser le nouvel export dans un autre dossier, puis repointer la place de marché. Codex refuse d’ajouter `personal` une seconde fois depuis une autre source, d’où le `remove`, qui garde le plugin activé.

```bash
codex plugin marketplace remove personal
codex plugin marketplace add /path/to/nouvel-export
codex plugin add argus@personal
```

Le dossier installé est recopié en entier à chaque `codex plugin add` : une retouche personnelle se garde dans le clone (une branche à soi), pas dans `~/.codex/plugins/cache/`.

### Ce que la mise à jour ne touche pas

- **Les campagnes.** Un dossier de campagne vit dans le projet testé, pas dans Argus : plan, résultats, vidéos et captures restent en place. Le tableau de bord d’une campagne existante prend la nouvelle présentation au prochain `dashboard.py serve` ou `dashboard.py build`.
- **Le harness d’un projet déjà équipé.** `install.sh` n’écrase jamais un fichier existant. Le relancer dans le projet ajoute les fichiers de campagne et conserve `argus.config.ts` et le reste. Un `playwright.config.ts` posé en 1.1.x doit recevoir à la main les trois ajouts de campagne (vérification préalable, rapporteur, vidéo de chaque cas), que montre :

  ```bash
  diff "$SKILL_DIR/assets/scaffold/playwright.config.ts" playwright.config.ts
  ```

  `SKILL_DIR` est le dossier du skill installé.

### Vérifier, puis ouvrir un premier suivi

```bash
ls ~/.codex/plugins/cache/personal/argus/
codex debug prompt-input 'essai' | grep 'argus:argus'
```

Le dossier porte le nouveau numéro, et la seconde commande montre le skill qu’un nouveau fil chargera, version comprise, sans appeler le modèle. Ouvrir ensuite un nouveau fil Codex et demander par exemple « Explore l’application de recette, montre-moi ton plan » : Argus donne l’adresse du tableau de bord dès le plan.

### Revenir en arrière

Depuis un clone, se replacer sur l’ancienne version puis réinstaller. Avec une source figée, repointer la place de marché vers l’ancien export, comme ci-dessus.

```bash
git -C /path/to/argus-co checkout <commit ou branche de l’ancienne version>
codex plugin add argus@personal
```

## Install Locally

Clone this repository, then add the repository root as a local Codex marketplace:

```bash
codex plugin marketplace add /path/to/argus-co
codex plugin add argus@personal
```

The marketplace display name is `Argus Codex`; the marketplace identifier remains
`personal` because the Codex scaffold uses that default for local marketplaces.

## Use

Start a new Codex thread after installation, then ask Codex to use Argus, for
example:

```text
Installe Argus dans ce projet et prepare la config.
Audite cette application web avec Argus.
Transforme ces findings QA en specs Playwright.
```

Argus will first inspect the target repo and infer the stack. It asks only for
blocking run configuration such as `BASE_URL`, `ENV`, and authentication details
when they cannot be inferred safely.

## Safety

Argus is read-only by default in production. Destructive actions, persistent
form submissions, checkout/payment/transfer flows, active scans, and external
network scans require explicit authorization and a safe staging/local target.
Secrets must come from environment variables such as `QA_USER`, `QA_PASS`, or CI
secrets.

## License

MIT - see [LICENSE](LICENSE).
