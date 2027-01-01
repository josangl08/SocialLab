/**
 * E2E — Hallazgos de la RV en vivo con datos reales (bloque 17.1b).
 *
 * Comprueba en Chromium con datos simulados:
 * - Selector de Drive con 23 fotos a 1440×900 y 375×812: sin solapamientos y con scroll.
 * - Semana a 768 px con pieza en columna estrecha: hora entera visible.
 * - Barra de «esta semana» en el bloque de campaña (2×2) a 768 px: dentro de su propia celda.
 */

import { test, expect, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-29T10:00:00+08:00';

const TILE_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';

const DRIVE_23_FILES = Array.from({ length: 23 }, (_, i) => ({
  id: `drive-file-${i + 1}`,
  name: `foto-${i + 1}.jpg`,
  mime_type: 'image/jpeg',
}));

const WEEK_POSTS = [
  {
    id: 501,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Pieza de prueba con hora estrecha',
    media_url: 'https://example.com/p501.jpg',
    post_type: 'post',
    content_format: 'post',
    status: 'scheduled',
    publication_date: null,
    scheduled_at: '2026-12-30T19:07:00+08:00',
    created_at: '2026-12-20T10:00:00+08:00',
    is_ai_generated: false,
  },
];

const CAMPAIGN = {
  id: 'camp-dec-2026',
  account_id: 1,
  month_date: '2026-12-01',
  strategy_mode: 'commercial_campaign',
  title: 'Diciembre en cocina',
  description: 'Cuatro semanas de contenido.',
  milestones: [],
  weekly_focus: {
    '1': 'Equilibrio diario',
    '2': 'Lo que enseña el dron',
    '3': 'Entre bastidores',
    '4': 'Cierre del año',
  },
  status: 'approved',
  generated_by: 'hermes',
};

const SEQUENCE = {
  id: 90,
  user_id: 'u1',
  instagram_account_id: 1,
  content: 'Secuencia',
  media_url: 'https://example.com/s1.jpg',
  post_type: 'STORIES',
  content_format: 'story',
  status: 'draft',
  scheduled_at: null,
  created_at: '2026-12-29T08:00:00+08:00',
  content_structure: {
    topic: 'Mercado',
    frames: [
      {
        index: 1,
        role: 'hook',
        text: 'Pantalla 1 con foto',
        sticker: null,
        media_type: 'image',
        rendered_url: 'https://example.com/s1.jpg',
        state: 'pending',
      },
      {
        index: 2,
        role: 'body',
        text: 'Pantalla 2 sin foto',
        sticker: null,
        media_type: null,
        rendered_url: null,
        state: 'pending',
      },
    ],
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

async function openPlanner(page: Page, posts: unknown[] = WEEK_POSTS) {
  await freezeDateWithProxy(page, NOW_ISO);
  await page.addInitScript(() => localStorage.setItem('authToken', 'mock-jwt-token'));
  await page.route(`${API}/**`, async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    if (p === '/api/posts') return route.fulfill({ json: posts });
    if (/^\/api\/posts\/\d+\/thumbnail$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: TILE_SVG });
    }
    if (p === '/api/drive/images') {
      return route.fulfill({ json: DRIVE_23_FILES });
    }
    if (/^\/api\/drive\/files\/.+\/image$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: TILE_SVG });
    }
    if (p === '/instagram/accounts') {
      return route.fulfill({
        json: [{
          id: 1,
          username: 'demo.account',
          primary_timezone: ACCOUNT_TZ,
          secondary_timezone: 'Europe/Madrid',
          detected_timezone: 'Europe/Madrid',
        }],
      });
    }
    if (p === '/api/agent/campaign') return route.fulfill({ json: CAMPAIGN });
    if (p === '/api/stories') {
      return route.fulfill({ json: { active: [], sequences: [SEQUENCE], week: [] } });
    }
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });
  await page.route('https://example.com/**', route =>
    route.fulfill({ contentType: 'image/svg+xml', body: TILE_SVG }),
  );
  await page.goto('/planner');
  await expect(page.getByRole('heading', { level: 1, name: 'Planner' })).toBeVisible();
}

async function assertDrivePickerNoOverlapAndScrolls(page: Page) {
  await page.getByRole('tab', { name: 'Stories' }).click();
  await page.getByRole('button', { name: 'Elegir de Drive' }).click();

  const dialog = page.getByRole('dialog', { name: /Foto o vídeo de la Story 2/i });
  await expect(dialog).toBeVisible();

  const tiles = dialog.locator('.sse-dfile');
  await expect(tiles).toHaveCount(23);

  const report = await dialog.evaluate(dlg => {
    const grid = dlg.querySelector('.sse-dg') as HTMLElement | null;
    if (!grid) return { ok: false, reason: 'No existe .sse-dg' };

    const items = Array.from(grid.querySelectorAll('.sse-dfile')) as HTMLElement[];
    const rects = items.map(el => el.getBoundingClientRect());
    const overlaps: Array<{ i: number; j: number; overlapX: number; overlapY: number }> = [];

    for (let i = 0; i < rects.length; i++) {
      for (let j = i + 1; j < rects.length; j++) {
        const a = rects[i];
        const b = rects[j];
        const overlapX = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const overlapY = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (overlapX > 1 && overlapY > 1) {
          overlaps.push({ i, j, overlapX: Math.round(overlapX), overlapY: Math.round(overlapY) });
        }
      }
    }

    const canScroll = grid.scrollHeight > grid.clientHeight + 1;
    const prevTop = grid.scrollTop;
    grid.scrollTop = grid.scrollHeight;
    const didScroll = grid.scrollTop > prevTop;
    grid.scrollTop = prevTop;

    const minHeight = Math.min(...rects.map(r => r.height));
    const minExpectedHeight = Math.min(...rects.map(r => r.width * 1.15));

    return {
      ok: true,
      overlaps,
      canScroll,
      didScroll,
      scrollHeight: grid.scrollHeight,
      clientHeight: grid.clientHeight,
      minHeight,
      minExpectedHeight,
    };
  });

  expect(report.ok).toBe(true);
  expect(report.overlaps, 'Ninguna ficha de Drive debe solaparse con otra').toEqual([]);
  expect(report.canScroll, 'El cuadro de Drive debe necesitar y permitir scroll con 23 fotos').toBe(true);
  expect(report.didScroll, 'El cuadro de Drive debe desplazarse al hacer scroll').toBe(true);
  expect(report.minHeight).toBeGreaterThanOrEqual(report.minExpectedHeight ?? 0);
}

test.describe('RV fixes — Selector de Drive con 23 fotos', () => {
  test('1440×900: ninguna ficha se solapa y el cuadro hace scroll', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openPlanner(page);
    await assertDrivePickerNoOverlapAndScrolls(page);
  });

  test('375×812: ninguna ficha se solapa y el cuadro hace scroll', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);
    await assertDrivePickerNoOverlapAndScrolls(page);
  });
});

test.describe('RV fixes — Semana y barra de campaña a 768 px', () => {
  test.use({ viewport: { width: 768, height: 1024 }, timezoneId: 'Europe/Madrid' });

  test('Semana a 768 px con pieza en columna estrecha enseña la hora entera (12:07)', async ({ page }) => {
    await openPlanner(page);
    await page.getByRole('button', { name: 'Semana', exact: true }).click();

    const tzLine = page.locator('.sl-event-tz').first();
    await expect(tzLine).toBeVisible();
    await expect(tzLine).toContainText('12:07');

    const measurement = await tzLine.evaluate(el => {
      const style = getComputedStyle(el);
      const rect = el.getBoundingClientRect();
      const textNode = Array.from(el.childNodes).find(
        node => node.nodeType === Node.TEXT_NODE && (node.textContent ?? '').includes('12:07'),
      );
      const range = document.createRange();
      let timeRect: DOMRect | null = null;
      if (textNode && textNode.textContent) {
        const start = textNode.textContent.indexOf('12:07');
        range.setStart(textNode, start);
        range.setEnd(textNode, start + '12:07'.length);
        timeRect = range.getBoundingClientRect();
      }
      const eventBox = el.closest('.rbc-event')?.getBoundingClientRect() ?? rect;
      return {
        text: el.textContent?.trim() ?? '',
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
        overflow: style.overflow,
        textOverflow: style.textOverflow,
        timeRight: timeRect ? timeRect.right : null,
        elRight: rect.right,
        eventRight: eventBox.right,
        lineWrapped: timeRect ? timeRect.height > parseFloat(style.lineHeight) * 1.5 : false,
      };
    });

    expect(measurement.scrollWidth, `La hora sale cortada: "${measurement.text}"`).toBeLessThanOrEqual(
      measurement.clientWidth + 1,
    );
    expect(measurement.timeRight, 'Debe encontrarse el texto 12:07').not.toBeNull();
    expect(measurement.timeRight as number).toBeLessThanOrEqual(measurement.elRight + 1);
    expect(measurement.timeRight as number).toBeLessThanOrEqual(measurement.eventRight + 1);
  });

  test('la barra de «esta semana» a 768 px queda dentro de su propia celda', async ({ page }) => {
    await openPlanner(page);

    const weeks = page.locator('.mcb-weeks:not(.mcb-weeks--skel)');
    await expect(weeks).toBeVisible();
    const cols = await weeks.evaluate(el => getComputedStyle(el).gridTemplateColumns.trim().split(/\s+/).length);
    expect(cols).toBe(2);

    const currentCell = weeks.locator('.mcb-wk--now');
    await expect(currentCell).toHaveCount(1);

    const layout = await currentCell.evaluate(cell => {
      const cs = getComputedStyle(cell);
      const rect = cell.getBoundingClientRect();
      const borderTopWidth = parseFloat(cs.borderTopWidth);
      const barTop = rect.top;
      const barBottom = rect.top + (Number.isFinite(borderTopWidth) ? borderTopWidth : 0);

      // En 2×2, la celda 4 (22–31 dic) está debajo de la celda 2 (8–14 dic).
      const all = Array.from(cell.parentElement?.querySelectorAll('.mcb-wk') ?? []);
      const idx = all.indexOf(cell);
      const above = idx >= 2 ? all[idx - 2].getBoundingClientRect() : null;

      return {
        idx,
        borderTopWidth,
        boxShadow: cs.boxShadow,
        barTop,
        barBottom,
        cellTop: rect.top,
        cellBottom: rect.bottom,
        aboveBottom: above ? above.bottom : null,
      };
    });

    expect(layout.borderTopWidth).toBeGreaterThanOrEqual(3);
    expect(layout.boxShadow).not.toBe('none');
    expect(layout.barTop, 'La marca de esta semana no debe salirse por arriba de su celda').toBeGreaterThanOrEqual(
      layout.cellTop,
    );
    expect(layout.barBottom, 'La marca de esta semana debe caber dentro de su celda').toBeLessThanOrEqual(
      layout.cellBottom,
    );
    if (layout.aboveBottom !== null) {
      expect(layout.barTop, 'La marca no debe invadir ni pegarse sobre la celda superior').toBeGreaterThan(
        layout.aboveBottom,
      );
    }
  });
});
