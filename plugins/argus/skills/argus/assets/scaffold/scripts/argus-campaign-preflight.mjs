/**
 * argus-campaign-preflight.mjs : avant toute exécution de campagne, vérifier que l'application répond.
 *
 * Sans réponse, rien n'est lancé et aucun résultat n'est écrit : le dossier de campagne garde seulement
 * `activity.json`, que le tableau de bord lit pour dire que l'application ne répond pas.
 * Réglages : ARGUS_REACH_TRIES (3), ARGUS_REACH_TIMEOUT_S (10).
 */
import { renameSync, writeFileSync } from 'node:fs';
import path from 'node:path';

/** Écrit l'activité en cours du dossier de campagne, d'un seul geste. */
export function note(folder, activity) {
  if (!folder) return;
  const file = path.join(folder, 'activity.json');
  writeFileSync(`${file}.tmp`, `${JSON.stringify({ ...activity, updated_at: new Date().toISOString() })}\n`, 'utf8');
  renameSync(`${file}.tmp`, file);
}

/** Toute réponse HTTP compte comme une réponse ; seul le silence est un arrêt. Rend null ou l'arrêt constaté. */
export async function reach(url) {
  const tries = Number(process.env.ARGUS_REACH_TRIES ?? 3);
  const seconds = Number(process.env.ARGUS_REACH_TIMEOUT_S ?? 10);
  let detail = '';
  for (let attempt = 1; attempt <= tries; attempt += 1) {
    try {
      await fetch(url, { redirect: 'manual', signal: AbortSignal.timeout(seconds * 1000) });
      return null;
    } catch (error) {
      detail = String(error.cause?.code ?? error.name ?? error);
      if (attempt < tries) await new Promise((done) => { setTimeout(done, 500); });
    }
  }
  return { url, tries, timeout_s: seconds, at: new Date().toISOString(), detail };
}

export default async function preflight(config) {
  const folder = process.env.ARGUS_CAMPAIGN;
  const url = config.projects.map((project) => project.use.baseURL).find(Boolean);
  if (!folder || !url) return;
  const error = await reach(url);
  note(folder, { kind: 'run', status: error ? 'failed' : 'running', base_url: url, started_at: new Date().toISOString(), ...(error ? { error } : {}) });
  if (error) throw new Error(`[argus] ${url} ne répond pas après ${error.tries} essai(s) de ${error.timeout_s} s : rien n'est exécuté.`);
}
