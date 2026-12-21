#!/usr/bin/env node
/**
 * Application factice « Atelier » : inscriptions avec formulaire dynamique, pour éprouver Argus.
 * Données synthétiques en mémoire, écoute sur 127.0.0.1 seulement. Aucun lien avec un produit réel.
 *
 *   PORT=4310 DEMO_DEFECTS=edit,double node tests/demo/atelier.mjs
 *
 * Défauts volontaires : `edit` (la modification de l'e-mail est confirmée à l'écran mais jamais
 * enregistrée), `double` (une demande rejouée crée un second enregistrement).
 */
import { randomUUID } from 'node:crypto';
import http from 'node:http';

const port = Number(process.env.PORT ?? 4310);
const defects = new Set((process.env.DEMO_DEFECTS ?? '').split(',').filter(Boolean));
const records = new Map();
const tokens = new Set();
let serial = 0;

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const page = (title, body) => `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>${esc(title)} · Atelier</title>
<style>body{font:16px/1.5 system-ui;margin:2rem auto;max-width:46rem;padding:0 1rem}label{display:block;margin:.6rem 0}
input,select{font:inherit;padding:.3rem}[role=alert]{color:#a23127;border-left:4px solid;padding-left:.6rem}td,th{padding:.3rem .8rem;text-align:left}</style></head>
<body><nav><a href="/">Accueil</a> · <a href="/inscriptions">Inscriptions</a> · <a href="/inscriptions/nouvelle">Nouvelle inscription</a> ·
<a href="/gestion">Gestion</a> · <a href="/gestion/statistiques">Statistiques</a></nav><h1>${esc(title)}</h1>${body}</body></html>`;

function validate(v) {
  const errors = [];
  const whole = (value, min, max) => /^\d+$/.test(value ?? '') && Number(value) >= min && Number(value) <= max;
  if (!v.nom || v.nom.trim().length < 2 || v.nom.length > 40) errors.push('Le nom compte entre 2 et 40 caractères.');
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.email ?? '')) errors.push('Saisir une adresse e-mail valide.');
  if (!['adulte', 'enfant', 'association'].includes(v.profil)) errors.push('Choisir un profil.');
  if (v.profil === 'enfant' && !whole(v.age, 6, 17)) errors.push('L’âge de l’enfant est compris entre 6 et 17 ans.');
  if (v.profil === 'association') {
    if (!v.association || v.association.trim().length < 2) errors.push('Indiquer le nom de l’association.');
    if (!whole(v.participants, 2, 12)) errors.push('Une association inscrit de 2 à 12 participants.');
  }
  if (v.jour) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(v.jour) || v.jour < '2030-03-01' || v.jour > '2030-03-30') errors.push('Le jour est choisi du 1er au 30 mars 2030.');
    else if (new Date(`${v.jour}T12:00:00Z`).getUTCDay() === 0) errors.push('L’atelier est fermé le dimanche.');
  }
  if (v.accord !== 'on') errors.push('Accepter le règlement de l’atelier.');
  return errors;
}

function form(id, action, v = {}, errors = []) {
  const token = randomUUID();
  tokens.add(token);
  const option = (value, label) => `<option value="${value}"${v.profil === value ? ' selected' : ''}>${label}</option>`;
  return `${errors.map((e) => `<p role="alert">${esc(e)}</p>`).join('')}
<form id="${id}" method="post" action="${action}"><input type="hidden" name="jeton" value="${token}">
<label>Nom <input name="nom" required minlength="2" maxlength="40" value="${esc(v.nom)}"></label>
<label>E-mail <input name="email" type="email" required value="${esc(v.email)}"></label>
<label>Profil <select name="profil" required><option value="">Choisir</option>${option('adulte', 'Adulte')}${option('enfant', 'Enfant')}${option('association', 'Association')}</select></label>
<div data-si="enfant" hidden><label>Âge de l’enfant <input name="age" type="number" min="6" max="17" value="${esc(v.age)}"></label></div>
<div data-si="association" hidden><label>Nom de l’association <input name="association" maxlength="60" value="${esc(v.association)}"></label>
<label>Nombre de participants <input name="participants" type="number" min="2" max="12" value="${esc(v.participants)}"></label></div>
<label>Jour souhaité <input name="jour" type="date" min="2030-03-01" max="2030-03-30" aria-describedby="aide-jour" value="${esc(v.jour)}"></label>
<p id="aide-jour">L’atelier est fermé le dimanche.</p>
<label><input name="accord" type="checkbox" required${v.accord === 'on' ? ' checked' : ''}> J’accepte le règlement de l’atelier</label>
<button type="submit">Enregistrer</button> <a href="/inscriptions">Annuler</a></form>
<script>const profil=document.querySelector('[name=profil]');function liens(){for(const bloc of document.querySelectorAll('[data-si]')){
const actif=bloc.dataset.si===profil.value;bloc.hidden=!actif;for(const champ of bloc.querySelectorAll('input')){champ.disabled=!actif;champ.required=actif;}}}
profil.addEventListener('change',liens);liens();</script>`;
}

const summary = (r) => `<dl><dt>Nom</dt><dd>${esc(r.nom)}</dd><dt>E-mail</dt><dd>${esc(r.email)}</dd><dt>Profil</dt><dd>${esc(r.profil)}</dd></dl>`;

async function body(request) {
  let raw = '';
  for await (const chunk of request) raw += chunk;
  return Object.fromEntries(new URLSearchParams(raw));
}

const server = http.createServer(async (request, response) => {
  const url = new URL(request.url, 'http://127.0.0.1');
  const send = (status, html, headers = {}) => {
    response.writeHead(status, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', ...headers });
    response.end(html);
  };
  const route = `${request.method} ${url.pathname}`;
  const edit = /^\/inscriptions\/(\d+)(\/modifier|\/confirmation)?$/.exec(url.pathname);
  const record = edit ? records.get(Number(edit[1])) : null;
  if (route === 'GET /') return send(200, page('Atelier de quartier', '<p>Inscriptions aux ateliers de mars 2030.</p>'));
  if (route === 'GET /inscriptions') {
    const rows = [...records.values()].map((r) => `<tr><td>${esc(r.nom)}</td><td>${esc(r.email)}</td><td>${esc(r.profil)}</td>
<td>${esc(r.jour || '-')}</td><td><a href="/inscriptions/${r.id}/modifier">Modifier</a></td></tr>`).join('');
    return send(200, page('Inscriptions', `<table><tr><th>Nom</th><th>E-mail</th><th>Profil</th><th>Jour</th><th></th></tr>${rows}</table>
<p>${records.size} inscription(s)</p>`));
  }
  if (route === 'GET /inscriptions/nouvelle') return send(200, page('Nouvelle inscription', form('inscription', '/inscriptions')));
  if (route === 'GET /gestion') return send(302, '', { location: '/connexion' });
  if (route === 'GET /gestion/statistiques') return send(403, page('Accès refusé', '<p role="alert">Réservé au gestionnaire.</p>'));
  if (route === 'GET /connexion') {
    return send(200, page('Connexion', `<form id="connexion" method="post" action="/connexion"><label>Identifiant <input name="identifiant" required></label>
<label>Mot de passe <input name="secret" type="password" required></label><button type="submit">Se connecter</button></form>`));
  }
  if (route === 'POST /connexion') return send(401, page('Connexion', '<p role="alert">Identifiants inconnus.</p>'));
  if (record && request.method === 'GET') {
    if (edit[2] === '/modifier') return send(200, page('Modifier une inscription', form('modification', `/inscriptions/${record.id}`, record)));
    return send(200, page('Inscription enregistrée', summary(record)));
  }
  if (route === 'POST /inscriptions' || (record && request.method === 'POST' && !edit[2])) {
    const values = await body(request);
    if (!defects.has('double') && !tokens.delete(values.jeton)) {
      return send(409, page('Demande déjà traitée', '<p role="alert">Cette demande a déjà été traitée.</p>'));
    }
    const errors = validate(values);
    if (errors.length) {
      return send(422, page(record ? 'Modifier une inscription' : 'Nouvelle inscription',
        form(record ? 'modification' : 'inscription', url.pathname, values, errors)));
    }
    if (!record) {
      serial += 1;
      records.set(serial, { ...values, id: serial });
      return send(303, '', { location: `/inscriptions/${serial}/confirmation` });
    }
    // Défaut volontaire `edit` : l'écran confirme la nouvelle adresse, l'enregistrement garde l'ancienne.
    const stored = defects.has('edit') ? { ...values, email: record.email } : values;
    records.set(record.id, { ...stored, id: record.id });
    return send(200, page('Modification enregistrée', summary(values)));
  }
  return send(404, page('Page introuvable', '<p>Cette page n’existe pas.</p>'));
});

server.listen(port, '127.0.0.1', () => console.log(`Atelier factice sur http://127.0.0.1:${port} · défauts : ${[...defects].join(', ') || 'aucun'}`));
