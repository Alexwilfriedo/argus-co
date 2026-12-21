/**
 * argus-campaign-reporter.mjs : rapporteur Playwright qui tient la campagne à jour pendant le run.
 *
 * Actif quand ARGUS_CAMPAIGN désigne un dossier de campagne au plan figé. Pour chaque test intitulé
 * « [IDENTIFIANT] … » prévu sur la cible du projet, il écrit dans events.jsonl le début puis le
 * résultat de la tentative, et copie la vidéo et les captures dans media/ : un run suivant ne peut
 * plus les effacer. Même contrat d'événements que `campaign.py start` et `campaign.py result`.
 */
import { appendFileSync, copyFileSync, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const stamp = (date = new Date()) => date.toISOString().replace(/\.\d+Z$/, 'Z');
const STATUS = { passed: 'pass', failed: 'fail', timedOut: 'fail', interrupted: 'blocked', skipped: 'skip' };
// eslint-disable-next-line no-control-regex
const plain = (text) => String(text ?? '').replace(/\x1b\[[0-9;]*m/g, '');

export default class ArgusCampaignReporter {
  constructor() {
    this.dir = process.env.ARGUS_CAMPAIGN ? path.resolve(process.env.ARGUS_CAMPAIGN) : '';
    this.attempts = new Map();
    this.cases = new Set();
    this.steps = new Map();
    this.rank = new WeakMap();
  }

  onBegin() {
    if (!this.dir) return;
    const campaign = JSON.parse(readFileSync(path.join(this.dir, 'campaign.json'), 'utf8'));
    if (!campaign.frozen || campaign.closed) {
      console.error('[argus] campagne sans plan figé ou déjà close : aucun résultat ne sera enregistré.');
      this.dir = '';
      return;
    }
    this.targets = campaign.targets;
    for (const scenario of JSON.parse(readFileSync(path.join(this.dir, 'plan.json'), 'utf8')).scenarios) {
      for (const target of scenario.targets) this.cases.add(`${scenario.id}@${target}`);
      this.steps.set(scenario.id, scenario.steps ?? []);
    }
    const journal = path.join(this.dir, 'events.jsonl');
    for (const line of existsSync(journal) ? readFileSync(journal, 'utf8').split('\n') : []) {
      try {
        const event = JSON.parse(line);
        if (event.type === 'result') this.attempts.set(event.case, (this.attempts.get(event.case) ?? 0) + 1);
      } catch { /* ligne illisible : campaign.py la signale */ }
    }
  }

  /** Cas prévu au plan pour ce test et ce projet, sinon chaîne vide. */
  caseOf(test) {
    if (!this.dir) return '';
    const id = /^\[([A-Za-z0-9][A-Za-z0-9._-]*)\]/.exec(test.title)?.[1];
    const project = test.parent.project()?.name;
    const target = this.targets.find((candidate) => (candidate.project ?? candidate.id) === project);
    const found = id && target ? `${id}@${target.id}` : '';
    return this.cases.has(found) ? found : '';
  }

  write(event) {
    appendFileSync(path.join(this.dir, 'events.jsonl'), `${JSON.stringify({ at: stamp(), ...event })}\n`, 'utf8');
  }

  store(found, source, label, body) {
    const folder = path.join(this.dir, 'media', found.replace('@', '--'), String((this.attempts.get(found) ?? 0) + 1));
    const extension = source ? path.extname(source).toLowerCase() : '.png';
    if (source && (!existsSync(source) || !statSync(source).size)) return '';
    mkdirSync(folder, { recursive: true });
    const base = label.replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-|-$/g, '') || 'preuve';
    let name = `${base}${extension}`;
    for (let serial = 2; existsSync(path.join(folder, name)); serial += 1) name = `${base}-${serial}${extension}`;
    if (source) copyFileSync(source, path.join(folder, name));
    else writeFileSync(path.join(folder, name), body);
    return path.relative(this.dir, path.join(folder, name)).split(path.sep).join('/');
  }

  onTestBegin(test) {
    const found = this.caseOf(test);
    if (found) this.write({ type: 'start', case: found });
  }

  /** Étape en cours, pour le suivi en direct. */
  onStepBegin(test, result, step) {
    const found = step.category === 'test.step' && !step.parent ? this.caseOf(test) : '';
    if (!found) return;
    const index = (this.rank.get(result) ?? 0) + 1;
    this.rank.set(result, index);
    const total = this.steps.get(found.split('@')[0]).length;
    this.write({ type: 'step', case: found, index, total: Math.max(total, index), title: step.title });
  }

  /** Étapes de la tentative : statut, durée, position dans la vidéo, observation relevée par l'exécuteur. */
  stepsOf(found, test, result) {
    const notes = new Map();
    for (const annotation of test.annotations.filter((a) => a.type === 'argus-observed')) {
      const [, index, text] = /^(\d+)\|(.*)$/s.exec(annotation.description ?? '') ?? [];
      if (index) notes.set(Number(index), [notes.get(Number(index)), text].filter(Boolean).join(' '));
    }
    const done = result.steps.filter((step) => step.category === 'test.step').map((step, i) => ({
      title: step.title, status: step.error ? 'fail' : 'pass', duration_ms: Math.round(step.duration),
      offset_ms: Math.max(0, step.startTime.getTime() - result.startTime.getTime()),
      observed: notes.get(i + 1) ?? '', error: plain(step.error?.message).split('\n')[0].slice(0, 400) }));
    const planned = this.steps.get(found.split('@')[0]);
    return [...done, ...planned.slice(done.length).map((title) => ({ title, status: 'not_run' }))];
  }

  onTestEnd(test, result) {
    const found = this.caseOf(test);
    if (!found) return;
    const blocked = test.annotations.find((a) => a.type === 'argus-blocked')?.description;
    if (result.status === 'skipped' && !blocked && !this.attempts.has(found) && !result.startTime) return;
    const status = blocked ? 'blocked' : STATUS[result.status] ?? 'blocked';
    const ended = new Date(result.startTime.getTime() + result.duration);
    let video = '';
    let videoSource = '';
    const shots = [];
    for (const attachment of result.attachments) {
      const image = attachment.contentType?.startsWith('image/');
      if (attachment.name === 'video' && attachment.path) {
        videoSource = attachment.path;
        video = this.store(found, attachment.path, 'video');
      } else if (image && (attachment.path || attachment.body)) {
        const stored = this.store(found, attachment.path, attachment.name, attachment.body);
        const at = attachment.path && existsSync(attachment.path) ? stamp(statSync(attachment.path).mtime) : stamp(ended);
        shots.push({ path: stored, label: attachment.name === 'screenshot' ? 'Écran au moment de l’échec' : attachment.name, at, source: attachment.path ?? '' });
      }
    }
    const observed = test.annotations.filter((a) => a.type === 'argus-observed')
      .map((a) => String(a.description).replace(/^\d+\|/, '')).join(' ');
    const reason = blocked ?? (result.status === 'interrupted' ? 'Exécution interrompue avant résultat.'
      : result.status === 'skipped' ? 'Test ignoré par le moteur.' : '');
    this.write({ type: 'result', case: found, status, observed, reason,
      error: plain(result.errors.map((e) => e.message).filter(Boolean).join('\n\n')).slice(0, 4000),
      duration_ms: Math.round(result.duration), started: stamp(result.startTime), video, video_source: videoSource, shots,
      steps: this.stepsOf(found, test, result) });
    this.attempts.set(found, (this.attempts.get(found) ?? 0) + 1);
  }

  printsToStdio() {
    return false;
  }
}
