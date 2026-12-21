#!/usr/bin/env node
/**
 * argus-explore.mjs : inventaire non destructif d'une application web, avant le plan de campagne.
 *
 * Parcourt les écrans du périmètre en lecture seule (toute requête autre que GET/HEAD est bloquée),
 * relève écrans, actions, formulaires, champs, contraintes et champs conditionnels, par rôle.
 * Sortie : un inventaire JSON, à compléter puis à enregistrer avec `campaign.py inventory`.
 *
 *   node scripts/argus-explore.mjs --base http://127.0.0.1:3000 --out inventaire.json \
 *     [--role gestionnaire=playwright/.auth/gestionnaire.json] [--start /chemin] [--max-pages 40] [--depth 3]
 *     [--campaign DOSSIER]  le tableau de bord de la campagne suit alors l'exploration, ou son arrêt
 */
import { writeFileSync } from 'node:fs';
import { chromium } from '@playwright/test';
import { note, reach } from './argus-campaign-preflight.mjs';

const args = { role: [], start: [] };
for (let i = 2; i < process.argv.length; i += 2) {
  const key = process.argv[i].replace(/^--/, '');
  if (Array.isArray(args[key])) args[key].push(process.argv[i + 1]);
  else args[key] = process.argv[i + 1];
}
if (!args.base || !args.out) {
  console.error('Usage : argus-explore.mjs --base URL --out FICHIER [--role NOM=ETAT.json] [--start CHEMIN] [--max-pages N] [--depth N] [--campaign DOSSIER]');
  process.exit(2);
}
const origin = new URL(args.base).origin;
const maxPages = Number(args['max-pages'] ?? 40);
const maxDepth = Number(args.depth ?? 3);
const maxOptions = Number(args.options ?? 6);
const SENSITIVE = /log\s?out|sign\s?out|d[ée]connexion|delete|supprim|remove|destroy|purge|reset|export/i;
const roles = args.role.length ? args.role.map((value) => value.split('=')) : [['anonyme', '']];

/** Gabarit d'URL : deux fiches du même écran ne comptent qu'une fois. */
const template = (pathname) => pathname.replace(/\/(\d+|[0-9a-f]{8}-[0-9a-f-]{27,})(?=\/|$)/gi, '/:id');
const slug = (text) => text.toLowerCase().normalize('NFD').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'accueil';

/** Exécuté dans la page : état observable des formulaires, sans rien soumettre. */
function readForms() {
  const text = (node) => (node?.innerText ?? node?.textContent ?? '').trim().replace(/\s+/g, ' ');
  return [...document.forms].map((form, index) => {
    const fields = new Map();
    for (const el of form.elements) {
      if (!el.name || ['submit', 'button', 'reset', 'hidden', 'fieldset'].includes(el.type)) continue;
      const known = fields.get(el.name);
      const visible = !!(el.offsetParent || el.getClientRects().length);
      if (known) {
        if (el.type === 'radio') known.options.push(el.value);
        known.visible ||= visible;
        continue;
      }
      const type = { 'select-one': 'select', 'select-multiple': 'select' }[el.type] ?? el.type;
      const number = (name) => (el.getAttribute(name) === null ? undefined : el.getAttribute(name));
      fields.set(el.name, {
        name: el.name,
        label: text(el.labels?.[0]) || el.getAttribute('aria-label') || el.placeholder || '',
        type,
        required: el.required,
        visible,
        disabled: el.disabled,
        min: number('min'), max: number('max'), step: number('step'),
        minlength: number('minlength'), maxlength: number('maxlength'), pattern: number('pattern'),
        hint: (el.getAttribute('aria-describedby') ?? '').split(/\s+/).map((id) => text(document.getElementById(id))).filter(Boolean).join(' '),
        options: type === 'select' ? [...el.options].map((o) => o.value).filter(Boolean) : el.type === 'radio' ? [el.value] : undefined,
        // Une liste sans choix vide ne peut pas être laissée vide : aucun scénario « vide » n'en découle.
        blank: type === 'select' ? [...el.options].some((o) => !o.value) : undefined,
      });
    }
    const cancel = [...form.querySelectorAll('a, button[type=button], button[type=reset]')].map(text)
      .find((label) => /annul|cancel|retour|abandon/i.test(label));
    return {
      id: form.id || form.getAttribute('name') || `formulaire-${index + 1}`,
      method: (form.getAttribute('method') ?? 'get').toLowerCase(),
      action: form.getAttribute('action') ?? '',
      submit: text(form.querySelector('[type=submit], button:not([type])')) || 'Valider',
      cancel: cancel ?? '',
      fields: [...fields.values()],
    };
  });
}

function readScreen() {
  const text = (node) => (node?.innerText ?? '').trim().replace(/\s+/g, ' ');
  return {
    title: document.title,
    headings: [...document.querySelectorAll('h1, h2')].map(text).filter(Boolean).slice(0, 8),
    links: [...document.querySelectorAll('a[href]')].map((a) => ({ label: text(a) || a.getAttribute('aria-label') || '', href: a.href })),
    buttons: [...document.querySelectorAll('button, [role=button], input[type=submit]')].map((b) => text(b) || b.value || '').filter(Boolean),
    orphans: [...document.querySelectorAll('input, select, textarea')].filter((el) => !el.form && el.type !== 'hidden').length,
  };
}

/** Champs qui apparaissent, disparaissent ou deviennent requis selon la valeur d'un champ de choix. */
async function dependencies(page, url, form) {
  const found = [];
  const state = (forms) => new Map((forms.find((f) => f.id === form.id)?.fields ?? []).map((f) => [f.name, f]));
  const base = state([form]);
  for (const field of form.fields.filter((f) => f.visible && ['select', 'radio', 'checkbox'].includes(f.type))) {
    const values = field.type === 'checkbox' ? ['on'] : (field.options ?? []).slice(0, maxOptions);
    for (const value of values) {
      await page.goto(url, { waitUntil: 'domcontentloaded' });
      const locator = page.locator(`form [name="${field.name}"]`);
      try {
        if (field.type === 'select') await locator.selectOption(value);
        else if (field.type === 'radio') await page.locator(`form [name="${field.name}"][value="${value}"]`).check();
        else await locator.first().check();
      } catch {
        continue;
      }
      const after = state(await page.evaluate(readForms));
      const diff = { shows: [], hides: [], requires: [] };
      for (const [name, now] of after) {
        const before = base.get(name);
        if (now.visible && !before?.visible) diff.shows.push(name);
        if (!now.visible && before?.visible) diff.hides.push(name);
        if (now.required && now.visible && !(before?.required && before.visible)) diff.requires.push(name);
        if (!before) {
          // Champ inséré dans le DOM par le choix : il entre à l'inventaire comme masqué par défaut.
          const hidden = { ...now, visible: false };
          form.fields.push(hidden);
          base.set(name, hidden);
        }
      }
      if (diff.shows.length || diff.hides.length || diff.requires.length) {
        found.push({ when: { field: field.name, value }, ...diff });
      }
    }
  }
  return found;
}

const inventory = { base_url: origin, explored_at: new Date().toISOString(), roles: roles.map(([name]) => name),
  screens: [], journeys: [], rules: [], gaps: [], hypotheses: [] };
const screens = new Map();
const started = new Date().toISOString();
/** Ce que l'exploration a trouvé jusqu'ici, pour qui regarde le tableau de bord. */
const progress = (status, more = {}) => note(args.campaign, { kind: 'exploration', status, base_url: origin, started_at: started,
  screens: screens.size, forms: [...screens.values()].reduce((n, screen) => n + screen.forms.length, 0),
  roles: [...new Set([...screens.values()].flatMap((screen) => screen.roles))], ...more });
const silent = await reach(origin);
if (silent) {
  progress('failed', { error: silent });
  console.error(`[argus] ${origin} ne répond pas après ${silent.tries} essai(s) de ${silent.timeout_s} s : rien n'est exploré.`);
  process.exit(1);
}
progress('running', { current: 'ouverture du navigateur' });
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.once(signal, () => { progress('failed', { error: { url: origin, at: new Date().toISOString(), detail: 'exploration interrompue' } }); process.exit(130); });
}
const browser = await chromium.launch();
try {
  for (const [role, storageState] of roles) {
    const context = await browser.newContext(storageState ? { storageState } : {});
    const blocked = new Set();
    await context.route('**/*', (route) => {
      const request = route.request();
      if (['GET', 'HEAD'].includes(request.method())) return route.continue();
      blocked.add(`${request.method()} ${new URL(request.url()).pathname}`);
      return route.abort();
    });
    const page = await context.newPage();
    const queue = (args.start.length ? args.start : ['/']).map((path) => ({ url: new URL(path, origin).href, depth: 0, from: '' }));
    const seen = new Set();
    let visited = 0;
    while (queue.length) {
      const { url, depth, from } = queue.shift();
      const key = template(new URL(url).pathname);
      if (seen.has(key)) continue;
      seen.add(key);
      if (visited >= maxPages) {
        inventory.gaps.push(`Non exploré, budget de ${maxPages} écrans atteint (${role}) : ${key}`);
        continue;
      }
      visited += 1;
      progress('running', { current: `écran ${key} (${role})` });
      const response = await page.goto(url, { waitUntil: 'domcontentloaded' }).catch(() => null);
      const status = response?.status() ?? 0;
      const landed = template(new URL(page.url()).pathname);
      if (!response || status >= 400 || landed !== key) {
        const reason = !response ? 'pas de réponse' : status >= 400 ? `HTTP ${status}` : `redirigé vers ${landed}`;
        inventory.gaps.push(`Zone inaccessible pour le rôle ${role} : ${key} (${reason})`);
        if (!response || status >= 400) continue;
      }
      const seenScreen = await page.evaluate(readScreen);
      const forms = await page.evaluate(readForms);
      const id = slug(landed);
      let screen = screens.get(landed);
      if (!screen) {
        screen = { id, url: landed, title: seenScreen.title, headings: seenScreen.headings, roles: [], state: `HTTP ${status}`,
          actions: [], forms };
        screens.set(landed, screen);
        for (const form of forms) {
          progress('running', { current: `formulaire « ${form.id} »` });
          form.dependencies = await dependencies(page, page.url(), form);
          for (const field of form.fields) {
            const limits = ['required', 'min', 'max', 'step', 'minlength', 'maxlength', 'pattern']
              .filter((name) => field[name] !== undefined && field[name] !== false).map((name) => (name === 'required' ? 'obligatoire' : `${name} ${field[name]}`));
            if (limits.length || field.hint) {
              inventory.rules.push({ screen: id, form: form.id, field: field.name, rule: [...limits, field.hint].filter(Boolean).join(' · '), source: 'Attributs et aide du champ observés' });
            }
          }
        }
        if (seenScreen.orphans) inventory.hypotheses.push(`${id} : ${seenScreen.orphans} champ(s) hors balise form, à inventorier à la main.`);
      }
      if (!screen.roles.includes(role)) screen.roles.push(role);
      if (from) inventory.journeys.push({ from, to: id, role });
      for (const label of seenScreen.buttons) {
        if (!screen.actions.some((a) => a.label === label)) screen.actions.push({ kind: 'bouton', label });
      }
      for (const link of seenScreen.links) {
        let target;
        try { target = new URL(link.href); } catch { continue; }
        if (target.origin !== origin) continue;
        if (!screen.actions.some((a) => a.href === target.pathname)) screen.actions.push({ kind: 'lien', label: link.label, href: target.pathname });
        if (SENSITIVE.test(`${link.label} ${target.pathname}`)) {
          const note = `Lien non suivi pendant l'exploration (action sensible) : ${link.label || target.pathname} sur ${id}`;
          if (!inventory.gaps.includes(note)) inventory.gaps.push(note);
        } else if (depth < maxDepth) {
          queue.push({ url: target.origin + target.pathname + target.search, depth: depth + 1, from: id });
        }
      }
    }
    for (const write of blocked) inventory.gaps.push(`Écriture bloquée pendant l'exploration (${role}) : ${write}`);
    await context.close();
  }
} finally {
  await browser.close();
}
inventory.screens = [...screens.values()];
inventory.journeys = inventory.journeys.filter((j, i, all) => all.findIndex((o) => o.from === j.from && o.to === j.to && o.role === j.role) === i);
inventory.hypotheses.push("L'inventaire décrit ce qui a été observé dans le budget donné : il ne prouve pas l'absence d'autres écrans, états ou règles.");
writeFileSync(args.out, `${JSON.stringify(inventory, null, 2)}\n`, 'utf8');
progress('done');
const formCount = inventory.screens.reduce((n, s) => n + s.forms.length, 0);
console.log(`[argus] inventaire : ${inventory.screens.length} écran(s), ${formCount} formulaire(s), ${inventory.gaps.length} lacune(s) → ${args.out}`);
