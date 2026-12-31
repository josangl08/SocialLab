/**
 * E2E — Bloque de campaña legible (AD-21, `docs/diseno/referencias/campana-legible.html` variante D).
 *
 * Comprueba reglas y medidas a 375, 768 y 1440 px en diciembre (`[Story] …`),
 * enero (dict guardado `{'focus': '…', 'matrix_role': '…'}`), sin aprobar,
 * aprobada y sin rol.
 */

import { expect, test, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-29T10:00:00+08:00';

const ROLE_TOKENS = [
  '--sl-role-proof',
  '--sl-role-teach',
  '--sl-role-opinion',
  '--sl-role-offer',
  '--sl-role-story',
  '--sl-role-learning',
  '--sl-role-reflection',
] as const;

const DEC_CAMPAIGN = {
  id: 'camp-dec-2026',
  account_id: 1,
  month_date: '2026-12-01',
  strategy_mode: 'personal_storyline',
  title: 'Active December',
  description: 'A continuous monthly narrative blending life as a professional footballer with aerial photography.',
  milestones: [],
  weekly_focus: {
    '1': '[Story] Finding the daily balance between football and aerial photography.',
    '2': '[Learning] The biggest lesson drone flying has taught me about seeing the bigger picture.',
    '3': '[Reflection] Looking back at the travel moments this year that truly recharged me.',
    '4': '[Story] Traveling with both football boots and heavy drone gear.',
  },
  status: 'approved',
  generated_by: 'hermes',
};

const JAN_CAMPAIGN = {
  id: 'camp-jan-2027',
  account_id: 1,
  month_date: '2027-01-01',
  strategy_mode: 'personal_storyline',
  title: 'New Year, New Frame',
  description: 'Cuatro semanas que arrancan el año con entrenamiento, drone y Sabah FC.',
  milestones: [],
  weekly_focus: {
    '1': "{'focus': 'Back to pre-season training at 6 a.m. on the pitch.', 'matrix_role': 'story'}",
    '2': "{'focus': 'What the first drone flights taught me about wind and light.', 'matrix_role': 'learning'}",
    '3': "{'focus': 'A first month in numbers: minutes played and shots selected.', 'matrix_role': 'proof'}",
    '4': "{'focus': 'The people and places that shaped last year.', 'matrix_role': 'reflection'}",
  },
  status: 'approved',
  generated_by: 'hermes',
};

const NOROLE_CAMPAIGN = {
  ...DEC_CAMPAIGN,
  id: 'camp-norole',
  weekly_focus: {
    '1': 'Equilibrio diario en diciembre.',
    '2': 'Lo que enseña el dron.',
    '3': 'Recuerdos de viaje.',
    '4': 'Cierre del año.',
  },
};

async function freezeDateWithProxy(page: Page, iso: string) {
  await page.addInitScript((fixedIso: string) => {
    const fixed = new Date(fixedIso).getTime();
    const RealDate = window.Date;
    const DateProxy = new Proxy(RealDate, {
      construct(target, args, newTarget) {
        if (args.length === 0) return Reflect.construct(target, [fixed], newTarget);
        return Reflect.construct(target, args, newTarget);
      },
      apply() {
        return new RealDate(fixed).toString();
      },
      get(target, prop, receiver) {
        if (prop === 'now') return () => fixed;
        return Reflect.get(target, prop, receiver);
      },
    });
    window.Date = DateProxy as DateConstructor;
  }, iso);
}

async function openPlanner(
  page: Page,
  campaignByMonth: Record<string, Record<string, unknown>>,
) {
  let state: Record<string, Record<string, unknown>> = { ...campaignByMonth };
  await freezeDateWithProxy(page, NOW_ISO);
  await page.addInitScript(() => localStorage.setItem('authToken', 'mock-jwt-token'));
  await page.route(`${API}/**`, async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    if (p === '/instagram/accounts') {
      return route.fulfill({
        json: [{ id: 1, username: 'demo.account', primary_timezone: TZ, detected_timezone: TZ }],
      });
    }
    if (p === '/api/agent/campaign') {
      const m = url.searchParams.get('month_date') ?? '2026-12-01';
      return route.fulfill({ json: state[m] ?? null });
    }
    if (/^\/api\/agent\/campaign\/[^/]+\/approve$/.test(p)) {
      const id = p.split('/')[4];
      for (const key of Object.keys(state)) {
        if (state[key]?.id === id) state = { ...state, [key]: { ...state[key], status: 'approved' } };
      }
      return route.fulfill({ json: { status: 'approved' } });
    }
    if (/^\/api\/agent\/campaign\/[^/]+\/reject$/.test(p)) {
      const id = p.split('/')[4];
      for (const key of Object.keys(state)) {
        if (state[key]?.id === id) state = { ...state, [key]: { ...state[key], status: 'rejected' } };
      }
      return route.fulfill({ json: { status: 'rejected' } });
    }
    if (p === '/api/posts') return route.fulfill({ json: [] });
    if (p === '/api/stories') return route.fulfill({ json: { active: [], sequences: [], week: [] } });
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });
  await page.goto('/planner');
  await expect(page.getByRole('region', { name: 'Campaña del mes' })).toBeVisible();
}

test.use({ timezoneId: TZ });

test.describe('Tokens de rol en index.css (AD-21)', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('define los siete tokens --sl-role-* en :root', async ({ page }) => {
    await openPlanner(page, { '2026-12-01': DEC_CAMPAIGN });
    const values = await page.evaluate((tokens) => {
      const cs = getComputedStyle(document.documentElement);
      return Object.fromEntries(tokens.map(t => [t, cs.getPropertyValue(t).trim()]));
    }, [...ROLE_TOKENS]);

    for (const token of ROLE_TOKENS) {
      expect(values[token], `Falta el token ${token} en :root`).not.toBe('');
    }
  });
});

for (const width of [1440, 768] as const) {
  test.describe(`Bloque de campaña legible — tarjetas (${width}px)`, () => {
    test.use({ viewport: { width, height: 900 } });

    test('diciembre y enero muestran etiquetas de rol sin corchetes ni dict y cuadrícula según ancho', async ({ page }) => {
      await openPlanner(page, {
        '2026-12-01': DEC_CAMPAIGN,
        '2027-01-01': JAN_CAMPAIGN,
      });

      const region = page.getByRole('region', { name: 'Campaña del mes' });
      await expect(region.getByRole('heading', { level: 2, name: /Campaña de diciembre/i })).toBeVisible();

      const checkCommon = async () => {
        const text = await region.innerText();
        expect(text).not.toMatch(/\[Story\]|\[Learning\]|\[Reflection\]|matrix_role|['"]focus['"]|\{|\}/i);
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth,
        );
        expect(overflow).toBeLessThanOrEqual(1);
      };
      await checkCommon();

      // Cuadrícula: 4 columnas a 1440 px, 2 a 768 px
      const gridCols = await region.evaluate(el => {
        const grids = Array.from(el.querySelectorAll('*')).filter(node => {
          const cs = getComputedStyle(node);
          return cs.display === 'grid' && node.children.length === 4 && cs.visibility !== 'hidden';
        });
        const visibleGrid = grids.find(g => g.getBoundingClientRect().width > 0);
        if (!visibleGrid) return 0;
        return getComputedStyle(visibleGrid).gridTemplateColumns.trim().split(/\s+/).length;
      });
      expect(gridCols).toBe(width >= 1024 ? 4 : 2);

      // Etiquetas de rol visibles en diciembre con SVG y semana actual marcada
      await expect(region.getByText('Historia').first()).toBeVisible();
      await expect(region.getByText('Aprendizaje').first()).toBeVisible();
      await expect(region.getByText('Reflexión').first()).toBeVisible();
      await expect(region.getByText('Esta semana')).toBeVisible();

      // Pasar a enero (dict guardado): mismas etiquetas limpias
      await page.getByRole('button', { name: /Mes siguiente|Siguiente/i }).click();
      await expect(region.getByRole('heading', { level: 2, name: /Campaña de enero/i })).toBeVisible();
      await checkCommon();
      await expect(region.getByText('Historia').first()).toBeVisible();
      await expect(region.getByText('Aprendizaje').first()).toBeVisible();
      await expect(region.getByText('Prueba').first()).toBeVisible();
      await expect(region.getByText('Reflexión').first()).toBeVisible();
    });

    test('sin aprobar muestra decisiones debajo y «Editar en Estrategia» no cambia de sitio al aprobar', async ({ page }) => {
      await openPlanner(page, {
        '2026-12-01': { ...DEC_CAMPAIGN, status: 'pending_approval' },
      });

      const region = page.getByRole('region', { name: 'Campaña del mes' });
      const editLink = region.getByRole('link', { name: 'Editar en Estrategia' });
      const approveBtn = region.getByRole('button', { name: 'Aprobar campaña' });
      const rejectBtn = region.getByRole('button', { name: 'Rechazar campaña' });

      await expect(region.getByText('Por revisar')).toBeVisible();
      await expect(editLink).toBeVisible();
      await expect(approveBtn).toBeVisible();
      await expect(rejectBtn).toBeVisible();

      const editBefore = await editLink.boundingBox();
      const approveBox = await approveBtn.boundingBox();
      const rejectBox = await rejectBtn.boundingBox();
      expect(approveBox?.height ?? 0).toBeGreaterThanOrEqual(44);
      expect(rejectBox?.height ?? 0).toBeGreaterThanOrEqual(44);
      // Los botones de decisión van debajo de la línea de estado y «Editar en Estrategia»
      expect((approveBox?.y ?? 0)).toBeGreaterThan((editBefore?.y ?? 0) + (editBefore?.height ?? 0) - 2);

      await approveBtn.click();
      await expect(region.getByText('Aprobada')).toBeVisible();
      await expect(approveBtn).toBeHidden();
      await expect(rejectBtn).toBeHidden();

      const editAfter = await editLink.boundingBox();
      expect(Math.abs((editAfter?.y ?? 0) - (editBefore?.y ?? 0))).toBeLessThanOrEqual(4);
    });
  });
}

test.describe('Bloque de campaña legible — móvil tira + semana abierta (375px)', () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test('sin aprobar a 375 px: sin «Ver el mes entero», decisiones visibles debajo a 44 px y tira interactiva', async ({ page }) => {
    await openPlanner(page, {
      '2026-12-01': { ...DEC_CAMPAIGN, status: 'pending_approval' },
    });

    const region = page.getByRole('region', { name: 'Campaña del mes' });
    await expect(region.getByText('Ver el mes entero')).toHaveCount(0);

    const statusChip = region.getByText('Por revisar');
    const editLink = region.getByRole('link', { name: 'Editar en Estrategia' });
    const rejectBtn = region.getByRole('button', { name: 'Rechazar campaña' });
    const approveBtn = region.getByRole('button', { name: 'Aprobar campaña' });

    await expect(statusChip).toBeVisible();
    await expect(editLink).toBeVisible();
    await expect(rejectBtn).toBeVisible();
    await expect(approveBtn).toBeVisible();

    const editBox = await editLink.boundingBox();
    const rejectBox = await rejectBtn.boundingBox();
    const approveBox = await approveBtn.boundingBox();
    expect(editBox?.height ?? 0).toBeGreaterThanOrEqual(44);
    expect(rejectBox?.height ?? 0).toBeGreaterThanOrEqual(44);
    expect(approveBox?.height ?? 0).toBeGreaterThanOrEqual(44);
    expect(approveBox?.y ?? 0).toBeGreaterThan((editBox?.y ?? 0) + (editBox?.height ?? 0) - 2);

    // Tira de 4 segmentos con la semana actual (4) abierta
    const tablist = region.getByRole('tablist', { name: /Semanas de diciembre/i });
    const tabs = tablist.getByRole('tab');
    await expect(tabs).toHaveCount(4);
    await expect(tabs.nth(3)).toHaveAttribute('aria-selected', 'true');

    // Al elegir semana 2 se actualiza el panel de detalle con el rol y el texto limpio
    await tabs.nth(1).click();
    await expect(tabs.nth(1)).toHaveAttribute('aria-selected', 'true');
    const panel = region.getByRole('tabpanel');
    await expect(panel.getByText('Aprendizaje')).toBeVisible();
    await expect(panel).toContainText('The biggest lesson drone flying has taught me');
    expect(await region.innerText()).not.toMatch(/\[Story\]|\[Learning\]|\[Reflection\]/);

    // Aprobar oculta los dos botones y mantiene «Editar en Estrategia»
    await approveBtn.click();
    await expect(region.getByText('Aprobada')).toBeVisible();
    await expect(rejectBtn).toBeHidden();
    await expect(approveBtn).toBeHidden();
    await expect(editLink).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });

  test('sin rol a 375 px no pinta etiquetas de rol en la tira ni en el detalle', async ({ page }) => {
    await openPlanner(page, { '2026-12-01': NOROLE_CAMPAIGN });
    const region = page.getByRole('region', { name: 'Campaña del mes' });
    await expect(region.getByRole('tabpanel')).toContainText('Cierre del año.');
    for (const label of ['Prueba', 'Enseña', 'Opinión', 'Oferta', 'Historia', 'Aprendizaje', 'Reflexión']) {
      await expect(region.getByText(label)).toHaveCount(0);
    }
  });
});
