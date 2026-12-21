# Mener une campagne suivie

Une campagne vit dans un dossier local privé, créé hors des fichiers versionnés du projet et ignoré par Git en entier. Il contient l’inventaire, le plan, le journal des tentatives, les vidéos, les captures et le tableau de bord. Rien n’en sort sans demande explicite : ni dépôt, ni service en ligne. Les écritures se font uniquement sur un environnement local ou de recette autorisé, avec des comptes et des données synthétiques.

Les commandes ci-dessous partent du projet cible, scaffold installé. `SKILL_DIR` est le dossier de ce skill, `C` le dossier de la campagne.

## 1. Ouvrir la campagne et le tableau de bord

```bash
python3 "$SKILL_DIR/scripts/campaign.py" init "$C" --title "Recette 2.4" --build "2.4.0-rc3" --env local \
  --scope "Inscription et gestion, données synthétiques" --target "web=Web Chrome=Desktop Chrome"
python3 "$SKILL_DIR/scripts/dashboard.py" serve "$C" --port 8787
```

Une cible s’écrit `identifiant=libellé=projet Playwright`. Le serveur n’écoute que sur `127.0.0.1`, se met à jour seul et se garde ouvert pendant toute la campagne. Donner son adresse à l’utilisateur dès cette étape : la même page montre l’exploration, puis le plan, puis l’exécution. `dashboard.py build "$C"` produit la même chose en fichiers, lisibles hors ligne depuis `"$C"/dashboard/index.html`.

## 2. Explorer sans rien modifier

```bash
node scripts/argus-explore.mjs --base http://127.0.0.1:3000 --out "$C"/exploration.json --campaign "$C" \
  --role gestionnaire=playwright/.auth/gestionnaire.json
```

L’exploration bloque toute requête autre que GET et HEAD. Elle relève par rôle les écrans, actions, formulaires, champs, contraintes et champs conditionnels, et note ce qu’elle n’a pas pu ouvrir. Si l’application ne répond pas, rien n’est exploré et le tableau de bord le dit.

Relire `exploration.json` et le compléter à partir du projet : fonctionnalité de chaque formulaire (`feature`), écran où relire l’effet (`oracles.reread`), champ qui sert de repère (`oracles.marker`), exemples de valeurs valides (`example`), règles documentées avec leur source, formulaires hors périmètre (`skip` et son motif), hypothèses (`hypotheses`) et lacunes (`gaps`). Puis l’enregistrer :

```bash
python3 "$SKILL_DIR/scripts/campaign.py" inventory "$C" "$C"/exploration.json
```

## 3. Bâtir le plan et le montrer avant d’exécuter

```bash
python3 "$SKILL_DIR/scripts/forms.py" "$C"/exploration.json "$C"/scenarios.json --target web --role gestionnaire
python3 "$SKILL_DIR/scripts/campaign.py" plan-add "$C" "$C"/scenarios.json
python3 "$SKILL_DIR/scripts/campaign.py" plan "$C"
```

`forms.py` dérive pour chaque formulaire les cas valides, vides, invalides, aux bornes, de format, de champs liés et conditionnels, de sélecteurs, de refus par le navigateur puis par le serveur, de correction après refus, d’annulation, de double soumission, de modification et de relecture après rechargement. Chaque scénario vérifie un effet visible : la valeur relue après navigation, ou son absence après un refus. Ajouter à la main les scénarios que les règles métier demandent (`references/test-design.md`), dans le même format : `id`, `title`, `feature`, `role`, `targets`, `severity` (`blocker`, `critical`, `major`, `minor`, `info`), `preconditions`, `data`, `steps`, `expected`, `source`, et `run` quand le scénario est automatisable.

Les étapes `run` comprises par `tests/campaign.spec.ts` : `goto`, `fill`, `select`, `check`, `uncheck`, `click`, `clickIn` avec `label`, `submit` (`times`, `bypassClient`), `expect` (`accepted` ou `refused`), `expectText`, `expectNoText`, `expectCount` avec `count`, `expectVisible`, `expectHidden`, `expectValue`, `reload`, `shot`.

`plan` affiche le plan en Markdown : identifiants stables, préconditions, données, étapes, effets attendus, cibles, hypothèses, zones inaccessibles et lacunes. Le présenter à l’utilisateur, avec la page « Plan » du tableau de bord, et attendre son accord sur le périmètre avant toute exécution. Le plan ne prétend pas à l’exhaustivité : il dit ce qui a été vu dans le budget donné.

```bash
python3 "$SKILL_DIR/scripts/campaign.py" freeze "$C"
```

Le gel conserve le plan initial et son empreinte. Une découverte faite ensuite s’ajoute avec son motif et son origine, sans étape d’approbation : `plan-add "$C" "$C"/ajouts.json --reason "Champ vu après ouverture" --origin "FRM-INSCRIPTION-VALIDE@web"`. Le tableau de bord la range sous « Découvert en route ».

## 4. Exécuter et suivre

```bash
ARGUS_CAMPAIGN="$C" $(command -v node_modules/.bin/playwright || echo npx playwright) test tests/campaign.spec.ts
```

Cette forme lance le Playwright installé dans le projet sans passer par `npx`, plus lent au démarrage, et retombe sur `npx playwright` s’il n’y est pas. C’est aussi celle que le tableau de bord propose à copier.

Avant de lancer quoi que ce soit, l’adresse de l’application est contactée (`ARGUS_REACH_TRIES`, 3 essais ; `ARGUS_REACH_TIMEOUT_S`, 10 s). Sans réponse, rien n’est exécuté, aucun résultat n’est écrit et le tableau de bord affiche l’arrêt. Sinon chaque cas, c’est-à-dire un scénario sur une cible, passe par « en cours » puis reçoit son résultat, sa durée, sa vidéo et ses captures, copiées dans le dossier de campagne. Une relance s’ajoute aux tentatives précédentes : le premier échec reste visible et un succès qui suit un échec est dit instable.

Six états : prévu, en cours, réussi, échoué, bloqué, non exécuté. Un succès sans vidéo lisible est rendu « bloqué, succès non prouvé ». Une vidéo ou une capture manquante est nommée, jamais remplacée. Pour relancer un cas ou les seuls échecs, utiliser la commande que le tableau de bord propose à copier : elle vise les identifiants exacts.

Contrôle manuel ou exploratoire, avec sa preuve :

```bash
python3 "$SKILL_DIR/scripts/campaign.py" start "$C" "REGLE-PERIODE@web"
python3 "$SKILL_DIR/scripts/campaign.py" result "$C" "REGLE-PERIODE@web" --status fail --observed "La période inversée est acceptée." \
  --video preuve.webm --shot relecture.png="Liste relue après rechargement"
```

Un cas bloqué ou non exécuté demande son motif (`--reason`). Pour Android et iOS, nommer chaque flow Maestro avec l’identifiant du scénario, lancer `scripts/mobile.sh` (`references/mobile.md`), puis `campaign.py ingest-maestro "$C" DOSSIER_DU_RUN --target android` : résultats, vidéos et captures du run rejoignent la même campagne.

## 5. Clore et remettre

```bash
python3 "$SKILL_DIR/scripts/campaign.py" close "$C"
python3 "$SKILL_DIR/scripts/campaign.py" pdf-manifest "$C"
python3 "$SKILL_DIR/scripts/report.py" "$C"/pdf-manifest.json "$C"/rapport.pdf
```

À la clôture, les cas jamais lancés deviennent « non exécutés ». Le PDF garde le format de `references/pdf.md` et apparaît dans le tableau de bord. Avant remise, ouvrir le tableau de bord, lire au moins une vidéo et une capture par constat, vérifier que les compteurs concordent avec le plan, et nommer ce qui reste bloqué, non exécuté ou sans preuve. `campaign.py state "$C"` donne les mêmes chiffres en JSON.

Les vidéos et captures montrent l’application telle qu’elle est : les relire et les expurger avant tout partage. Le dossier de campagne ne se commite pas et ne s’envoie nulle part sans demande explicite de l’utilisateur.
