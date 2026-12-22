// Walks every screen, tab and section for every tier and reports anything broken. Slow, so only with CRAWL=1.
// CRAWL_BUTTONS=1 also presses each safe button, one at a time, as the super admin.
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { writeFileSync } from 'node:fs';

const PASSWORDS: Record<string, string> = JSON.parse(process.env.E2E_PASSWORDS ?? '{}');
const LABEL: Record<string, string> = { super_admin: 'Super admin', growth_lead: 'Growth lead', sdr_rep: 'Sales rep', auditor: 'Auditor' };
// Never pressed: they leave the app, reach outside it, or destroy the data the walk needs.
const UNSAFE = /sign out|log ?out|delete|remove|clear|reset|send|dispatch|call|sync|scan|scrape|launch|open in|export|download|csv|run|search|find|examine|audit|hunt|test|connect|stop|halt|resume|change password|save password|look|refresh all|generate/i;

interface Problem { role: string; view: string; kind: string; detail: string }

async function signIn(page: Page, role: string) {
  await page.goto('/');
  await page.getByLabel('Tier').click();
  await page.getByRole('option', { name: LABEL[role] }).click();
  await page.getByLabel('Password', { exact: true }).fill(PASSWORDS[role]);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
}

function watch(page: Page, where: () => { role: string; view: string }, out: Problem[]) {
  const add = (kind: string, detail: string) => out.push({ ...where(), kind, detail: detail.slice(0, 200) });
  page.on('pageerror', (e) => add('crash', e.message));
  page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) add('console', m.text()); });
  page.on('response', (r) => {
    const u = new URL(r.url());
    if (u.pathname.startsWith('/api/') && r.status() >= 400) add(r.status() >= 500 ? 'server-error' : 'refused', `${r.status()} ${r.request().method()} ${u.pathname}`);
  });
}

const settle = async (page: Page) => {
  await page.waitForTimeout(250);   // let a lazily loaded screen start fetching
  await page.waitForLoadState('networkidle', { timeout: 4000 }).catch(() => {});
  await expect(page.locator('main .animate-pulse.h-16')).toHaveCount(0, { timeout: 4000 }).catch(() => {});
  await page.waitForTimeout(450);
};

/** Names of every main screen, sub-tab and settings section this tier can reach, as click paths. */
async function views(page: Page): Promise<string[][]> {
  const nav = page.getByRole('navigation', { name: 'Main' });
  const mains = (await nav.getByRole('button').allInnerTexts()).map((t) => t.split('\n')[0].trim()).filter(Boolean);
  const paths: string[][] = [];
  for (const m of mains) {
    paths.push([`nav:${m}`]);
    await go(page, [`nav:${m}`]);
    const sections = page.getByRole('navigation', { name: 'Settings sections' });
    if (await sections.count()) {
      for (const s of await sections.getByRole('button').allInnerTexts()) paths.push([`nav:${m}`, `section:${s.split('\n')[0].trim()}`]);
      continue;
    }
    const tabs = (await page.locator('main [role="tab"]').allInnerTexts()).map((t) => t.split('\n')[0].trim()).filter(Boolean);
    for (const t of tabs) {
      paths.push([`nav:${m}`, `tab:${t}`]);
      await go(page, [`nav:${m}`, `tab:${t}`]);
      const inner = (await page.locator('main [role="tab"]').allInnerTexts()).map((x) => x.split('\n')[0].trim()).filter((x) => x && !tabs.includes(x));
      for (const i of inner) paths.push([`nav:${m}`, `tab:${t}`, `tab:${i}`]);
    }
  }
  return paths;
}

const exact = (name: string) => new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s*\d+$/, '')}(\\s*\\d+)?$`);

async function go(page: Page, path: string[]) {
  for (const step of path) {
    const [kind, name] = [step.slice(0, step.indexOf(':')), step.slice(step.indexOf(':') + 1)];
    const target = kind === 'nav'
      ? page.getByRole('navigation', { name: 'Main' }).getByRole('button', { name: new RegExp(`^${name}`) })
      : kind === 'section'
        ? page.getByRole('navigation', { name: 'Settings sections' }).getByRole('button', { name })
        : page.locator('main [role="tab"]').filter({ hasText: exact(name) });
    await target.first().click({ timeout: 5000 });
    await settle(page);
  }
}

const report = (file: string, data: unknown) => writeFileSync(`${process.env.CRAWL_OUT ?? 'test-results'}/${file}`, JSON.stringify(data, null, 1));

for (const role of Object.keys(LABEL)) {
  test(`every screen opens cleanly for ${LABEL[role]}`, async ({ page }) => {
    test.skip(!process.env.CRAWL && !process.env.CRAWL_BUTTONS, 'slow full walk: set CRAWL=1');
    test.setTimeout(600_000);
    const problems: Problem[] = [];
    let view = 'sign-in';
    watch(page, () => ({ role, view }), problems);
    await signIn(page, role);
    const paths = await views(page);
    for (const path of paths) {
      view = path.map((p) => p.split(':')[1]).join(' > ');
      try { await go(page, path); } catch (e) { problems.push({ role, view, kind: 'unreachable', detail: String(e).slice(0, 150) }); continue; }
      const found = await page.evaluate(() => {
        const out: string[] = [];
        if (document.documentElement.scrollWidth > window.innerWidth + 1) out.push('overflow: the page scrolls sideways');
        const text = document.querySelector('main')?.textContent ?? '';
        if (/Something went wrong|encountered an error/i.test(text)) out.push('error-panel: an error panel is showing');
        if (/\bundefined\b|\bNaN\b|\[object Object\]/.test(text)) out.push('bad-text: ' + (text.match(/.{0,40}(undefined|NaN|\[object Object\]).{0,20}/)?.[0] ?? ''));
        return out;
      });
      for (const f of found) problems.push({ role, view, kind: f.split(':')[0], detail: f });
      const axe = await new AxeBuilder({ page }).include('main').withTags(['wcag2a', 'wcag2aa']).analyze();
      for (const v of axe.violations.filter((x) => x.impact === 'serious' || x.impact === 'critical'))
        problems.push({ role, view, kind: 'accessibility', detail: `${v.id} (${v.nodes.length}): ${v.nodes[0]?.html.slice(0, 120)}` });
    }
    report(`crawl-${role}.json`, { views: paths.map((p) => p.map((x) => x.split(':')[1]).join(' > ')), problems });
    expect(problems, JSON.stringify(problems.slice(0, 5))).toEqual([]);
  });
}

test('every safe button can be pressed', async ({ page, context }) => {
  test.skip(!process.env.CRAWL_BUTTONS, 'set CRAWL_BUTTONS=1');
  test.setTimeout(1_800_000);
  await context.route((u) => !['127.0.0.1', 'localhost'].includes(u.hostname), (r) => r.abort());
  await page.addInitScript(() => { window.open = () => null; });
  const problems: Problem[] = [];
  const skipped: string[] = [];
  let pressed = 0;
  let view = '';
  watch(page, () => ({ role: 'super_admin', view }), problems);
  page.on('dialog', (d) => d.dismiss());
  page.on('popup', (p) => p.close());
  await signIn(page, 'super_admin');
  const paths = await views(page);
  const started = Date.now();
  for (const path of paths) {
    const base = path.map((p) => p.split(':')[1]).join(' > ');
    if (Date.now() - started > 1_600_000) { skipped.push(`${base}: not reached, out of time`); continue; }
    const buttons = () => page.locator('main button:visible:not([role="tab"]):not([role="option"]):not([disabled])');
    const open = async () => { await page.goto('/'); await settle(page); await go(page, path); };
    try { await open(); } catch { continue; }
    const names = await buttons().evaluateAll((els) => els.map((e) => (e.getAttribute('aria-label') || (e as HTMLElement).innerText || e.getAttribute('title') || '').trim().replace(/\s+/g, ' ')));
    for (let i = 0; i < Math.min(names.length, 30); i++) {
      const name = names[i];
      view = `${base} > [${name.slice(0, 50)}]`;
      if (!name) { problems.push({ role: 'super_admin', view, kind: 'unnamed-button', detail: `button number ${i + 1} has no name` }); continue; }
      if (UNSAFE.test(name)) { skipped.push(view); continue; }
      try {
        await open();
        await buttons().nth(i).click({ timeout: 3000 });
        pressed++;
        await page.waitForTimeout(250);
      } catch (e) { problems.push({ role: 'super_admin', view, kind: 'cannot-click', detail: String(e).split('\n')[0].slice(0, 160) }); }
    }
    report('crawl-buttons.json', { pressed, skipped, problems });
  }
  report('crawl-buttons.json', { pressed, skipped, problems });
});
