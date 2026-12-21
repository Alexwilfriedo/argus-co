#!/usr/bin/env node
/**
 * Application factice « Prêts » : prêt de matériel, rendue par le serveur, sans script côté navigateur.
 * Indépendante de l'application Atelier. Un refus y est renvoyé en HTTP 200 avec une liste d'erreurs :
 * le statut HTTP ne dit donc rien du résultat métier. Données synthétiques en mémoire, 127.0.0.1 seulement.
 *
 *   PORT=4320 node tests/demo/prets.mjs
 */
import http from 'node:http';

const port = Number(process.env.PORT ?? 4320);
const loans = [];
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const page = (title, body) => `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>${esc(title)} · Prêts</title>
<style>body{font:16px/1.5 system-ui;margin:2rem auto;max-width:40rem;padding:0 1rem}label{display:block;margin:.6rem 0}.erreur{color:#a23127}</style></head>
<body><nav><a href="/">Accueil</a> · <a href="/prets">Prêts en cours</a> · <a href="/prets/nouveau">Demander un prêt</a></nav>
<h1>${esc(title)}</h1>${body}</body></html>`;

function form(v = {}, errors = []) {
  const option = (value) => `<option${v.objet === value ? ' selected' : ''}>${value}</option>`;
  return `${errors.length ? `<ul class="erreur">${errors.map((e) => `<li>${esc(e)}</li>`).join('')}</ul>` : ''}
<form name="pret" method="post" action="/prets">
<label>Emprunteur <input name="emprunteur" required maxlength="30" value="${esc(v.emprunteur)}"></label>
<label>Objet <select name="objet" required>${option('projecteur')}${option('sono')}${option('tables')}</select></label>
<label>Quantité <input name="quantite" type="number" min="1" max="5" required value="${esc(v.quantite)}"></label>
<label>Début du prêt <input name="debut" type="date" required value="${esc(v.debut)}"></label>
<label>Retour prévu <input name="fin" type="date" required aria-describedby="aide-fin" value="${esc(v.fin)}"></label>
<p id="aide-fin">La date de retour suit strictement la date de début.</p>
<button type="submit">Demander</button> <a href="/prets">Annuler</a></form>`;
}

function validate(v) {
  const errors = [];
  const day = /^\d{4}-\d{2}-\d{2}$/;
  if (!v.emprunteur?.trim() || v.emprunteur.length > 30) errors.push('L’emprunteur est requis, 30 caractères au plus.');
  if (!['projecteur', 'sono', 'tables'].includes(v.objet)) errors.push('Choisir un objet du catalogue.');
  if (!/^[1-5]$/.test(v.quantite ?? '')) errors.push('La quantité va de 1 à 5.');
  if (!day.test(v.debut ?? '') || !day.test(v.fin ?? '')) errors.push('Les deux dates sont requises.');
  else if (v.fin <= v.debut) errors.push('Le retour doit suivre le début du prêt.');
  return errors;
}

const server = http.createServer(async (request, response) => {
  const send = (status, html, headers = {}) => {
    response.writeHead(status, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', ...headers });
    response.end(html);
  };
  const route = `${request.method} ${new URL(request.url, 'http://127.0.0.1').pathname}`;
  if (route === 'GET /') return send(200, page('Prêt de matériel', '<p>Matériel associatif prêté sur demande.</p>'));
  if (route === 'GET /prets/nouveau') return send(200, page('Demander un prêt', form()));
  if (route === 'GET /prets') {
    const items = loans.map((l) => `<li>${esc(l.emprunteur)} · ${esc(l.objet)} × ${esc(l.quantite)} · du ${esc(l.debut)} au ${esc(l.fin)}</li>`).join('');
    return send(200, page('Prêts en cours', `<ul>${items}</ul><p>${loans.length} prêt(s)</p>`));
  }
  if (route === 'POST /prets') {
    let raw = '';
    for await (const chunk of request) raw += chunk;
    const values = Object.fromEntries(new URLSearchParams(raw));
    const errors = validate(values);
    if (errors.length) return send(200, page('Demander un prêt', form(values, errors)));
    const key = JSON.stringify(values);
    if (!loans.some((l) => l.key === key)) loans.push({ ...values, key });
    return send(303, '', { location: '/prets' });
  }
  return send(404, page('Page introuvable', '<p>Cette page n’existe pas.</p>'));
});

server.listen(port, '127.0.0.1', () => console.log(`Prêts factices sur http://127.0.0.1:${port}`));
