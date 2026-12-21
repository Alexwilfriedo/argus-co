import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { test, expect, type Locator, type Page, type Request, type TestInfo } from '@playwright/test';
import { argus } from '../argus.config';

/**
 * argus : campaign.spec.ts
 *
 * Exécute les scénarios du plan de campagne (ARGUS_CAMPAIGN=<dossier>) qui portent des étapes `run`.
 * Un test par scénario et par cible, intitulé « [IDENTIFIANT] titre » : le rapporteur de campagne
 * s'en sert pour rattacher résultat, vidéo et captures au cas prévu. Sans ARGUS_CAMPAIGN, ce
 * fichier ne déclare aucun test.
 */

type Step = Record<string, any>;
type Scenario = { id: string; title: string; role?: string; targets: string[]; run?: Step[]; steps: string[] };
type Submission = { clientBlocked: boolean; invalid: string[]; writes: Array<{ method: string; status: number }> };

const DIR = process.env.ARGUS_CAMPAIGN;
const read = (name: string) => JSON.parse(readFileSync(path.join(DIR!, name), 'utf8'));
const campaign = DIR ? read('campaign.json') : { targets: [] };
const scenarios: Scenario[] = DIR ? read('plan.json').scenarios.filter((s: Scenario) => s.run?.length) : [];
if (DIR && !campaign.frozen) {
  throw new Error('Argus : figer le plan (campaign.py freeze) avant toute exécution.');
}
const ERRORS = process.env.ARGUS_ERROR_SELECTOR ?? '[role="alert"], [aria-invalid="true"], .error, .erreur, .invalid-feedback';

const field = (page: Page, name: string): Locator => page.locator(`[name="${name}"]`);
const formOf = (page: Page, id: string): Locator =>
  /^formulaire-\d+$/.test(id) ? page.locator('form').nth(Number(id.split('-')[1]) - 1)
    : id ? page.locator(`form[id="${id}"], form[name="${id}"]`).first() : page.locator('form').first();
const control = (scope: Page | Locator, label: string): Locator =>
  scope.getByRole('button', { name: label }).or(scope.getByRole('link', { name: label })).first();

/** Rang de l'étape en cours : un worker n'exécute qu'un test à la fois. */
let current = 0;
function note(info: TestInfo, text: string) {
  info.annotations.push({ type: 'argus-observed', description: `${current}|${text}` });
}

async function submit(page: Page, step: Step, info: TestInfo): Promise<Submission> {
  const form = formOf(page, step.submit);
  const requests: Request[] = [];
  const listen = (request: Request) => { if (!['GET', 'HEAD'].includes(request.method())) requests.push(request); };
  page.on('request', listen);
  if (step.bypassClient) {
    await form.evaluate((node: HTMLFormElement) => {
      node.noValidate = true;
      for (const el of Array.from(node.elements)) {
        for (const name of ['required', 'min', 'max', 'step', 'pattern', 'minlength', 'maxlength']) el.removeAttribute(name);
      }
    });
  }
  const invalid: string[] = step.bypassClient ? [] : await form.evaluate((node: HTMLFormElement) =>
    Array.from(node.elements).filter((el: any) => el.willValidate && !el.checkValidity()).map((el: any) => el.name));
  await form.locator('[type=submit], button:not([type])').first().click();
  await page.waitForLoadState('networkidle').catch(() => undefined);
  if (step.times > 1) {
    // Double soumission : la même requête d'écriture arrive une seconde fois au serveur (double appui, renvoi réseau).
    const first = requests[0];
    if (!first) throw new Error('Double soumission impossible : aucune requête d’écriture n’a été émise.');
    const replay = await page.request.fetch(first.url(), { method: first.method(), headers: await first.allHeaders(),
      data: first.postDataBuffer() ?? undefined, maxRedirects: 0 });
    note(info, `Requête d’écriture rejouée à l’identique : HTTP ${replay.status()}.`);
  }
  page.off('request', listen);
  const writes = [];
  for (const request of requests) {
    const response = await request.response().catch(() => null);
    writes.push({ method: request.method(), status: response?.status() ?? 0 });
  }
  return { clientBlocked: invalid.length > 0 && writes.length === 0, invalid, writes };
}

async function verdict(page: Page, step: Step, last: Submission | undefined, info: TestInfo) {
  if (!last) throw new Error('Étape expect sans soumission préalable.');
  const alerts = (await page.locator(ERRORS).filter({ visible: true }).allInnerTexts()).map((t) => t.trim()).filter(Boolean);
  const sent = last.writes.map((w) => `${w.method} HTTP ${w.status}`).join(', ') || 'aucune requête d’écriture';
  if (step.expect === 'refused') {
    const side = last.clientBlocked ? `refus du navigateur (champ ${last.invalid.join(', ')})` : `réponse du serveur (${sent})`;
    note(info, `Soumission : ${side}${alerts.length ? ` · message « ${alerts[0]} »` : ''}.`);
    expect(last.clientBlocked || alerts.length > 0, `Aucun refus visible : ni blocage du navigateur ni message d’erreur (${sent}).`).toBe(true);
  } else {
    note(info, `Soumission : ${sent}${alerts.length ? ` · message « ${alerts[0]} »` : ', sans message d’erreur'}.`);
    expect(last.clientBlocked, `Le navigateur a bloqué la soumission (champ ${last.invalid.join(', ')}).`).toBe(false);
    expect(alerts, 'Un message d’erreur est affiché alors que l’acceptation est attendue.').toEqual([]);
    expect(last.writes.some((w) => w.status > 0 && w.status < 400), `Aucune écriture acceptée par le serveur (${sent}).`).toBe(true);
  }
}

async function perform(page: Page, step: Step, state: { last?: Submission }, info: TestInfo) {
  if ('goto' in step) await page.goto(step.goto, { waitUntil: 'domcontentloaded' });
  else if ('fill' in step) {
    if (step.raw) {
      await field(page, step.fill).evaluate((el: HTMLInputElement, value: string) => {
        el.value = value;
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
      }, step.value);
    } else await field(page, step.fill).fill(step.value);
  } else if ('select' in step) await field(page, step.select).selectOption(step.value);
  else if ('check' in step) {
    await (step.value ? page.locator(`[name="${step.check}"][value="${step.value}"]`) : field(page, step.check)).check();
  } else if ('uncheck' in step) await field(page, step.uncheck).uncheck();
  else if ('click' in step) await control(page, step.click).click();
  else if ('clickIn' in step) {
    const row = page.locator('tr, li, article, [role="row"]').filter({ hasText: step.clickIn }).first();
    await control(row, step.label).click();
  } else if ('submit' in step) state.last = await submit(page, step, info);
  else if ('expect' in step) await verdict(page, step, state.last, info);
  else if ('expectText' in step) await expect(page.getByText(step.expectText).first()).toBeVisible();
  else if ('expectNoText' in step) await expect(page.getByText(step.expectNoText)).toHaveCount(0);
  else if ('expectCount' in step) await expect(page.getByText(step.expectCount)).toHaveCount(step.count);
  else if ('expectVisible' in step) await expect(field(page, step.expectVisible).first()).toBeVisible();
  else if ('expectHidden' in step) await expect(field(page, step.expectHidden).first()).toBeHidden();
  else if ('expectValue' in step) await expect(field(page, step.expectValue)).toHaveValue(step.value);
  else if ('reload' in step) await page.reload({ waitUntil: 'domcontentloaded' });
  else if ('shot' in step) await info.attach(step.shot, { body: await page.screenshot({ fullPage: true }), contentType: 'image/png' });
  else throw new Error(`Étape inconnue : ${JSON.stringify(step)}`);
}

const byRole = new Map<string, Scenario[]>();
for (const scenario of scenarios) byRole.set(scenario.role ?? '', [...(byRole.get(scenario.role ?? '') ?? []), scenario]);

for (const [role, group] of byRole) {
  const session = argus.roles.find((candidate) => candidate.name === role);
  test.describe(`campagne :: ${role || 'rôle non précisé'}`, () => {
    if (session) test.use({ storageState: session.storageState });
    for (const scenario of group) {
      test(`[${scenario.id}] ${scenario.title}`, async ({ page }, info) => {
        const target = campaign.targets.find((t: any) => (t.project ?? t.id) === info.project.name);
        test.skip(!target || !scenario.targets.includes(target.id), 'Scénario non prévu sur cette cible.');
        if (session && !existsSync(session.storageState)) {
          info.annotations.push({ type: 'argus-blocked', description: `Session du rôle ${role} indisponible (${session.storageState}).` });
          test.skip(true, 'Rôle indisponible.');
        }
        const state: { last?: Submission } = {};
        for (const [index, step] of scenario.run!.entries()) {
          current = index + 1;
          await test.step(scenario.steps[index] ?? JSON.stringify(step), () => perform(page, step, state, info));
        }
      });
    }
  });
}
