/**
 * E2E — Títulos completos en Día y Agenda (bloque 27.2).
 *
 * Pruebas adversariales desde `docs/diseno/referencias/interfaz-planner.html`
 * y `openspec/changes/interfaz-planner/tasks.md` (bloque 27.2), con textos de más
 * de 40 caracteres:
 * (a) En Día a 768 y 1440 px el título se ve entero si cabe; solo se recorta,
 *     con elipsis, cuando no hay sitio (también a 375 px).
 * (b) En Agenda a 375, 768 y 1440 px el título se parte en líneas, 3 como máximo,
 *     con elipsis si no cabe, sin desbordar ni tapar la hora, la miniatura ni el estado.
 */

import { test, expect, type Locator, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const BROWSER_TZ = 'Europe/Madrid';
const NOW_ISO = '2026-12-15T10:00:00+08:00';

const PORTRAIT_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';

// > 40 caracteres (61): cabe entero en Día a 768 y 1440 px; no cabe en una línea a 375 px.
const MEDIUM_TITLE = 'Desayuno de laksa recién hecho en el mercado central de Satok';

// No cabe en una línea en Día ni en 3 líneas en Agenda, ni siquiera a 1440 px.
const LONG_SENTENCE =
  'Guía completa paso a paso de los mejores puestos de café de especialidad, masa madre y desayuno tradicional para recorrer el barrio antiguo el domingo por la mañana sin prisas ni colas y elegir las mesas del fondo junto al río';
const LONG_TITLE = `${LONG_SENTENCE}. ${LONG_SENTENCE}`;

const POSTS = [
  {
    id: 2701,
    user_id: 'u1',
    instagram_account_id: 1,
    content: MEDIUM_TITLE,
    media_url: 'https://example.com/p2701.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-15T11:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
  },
  {
    id: 2702,
    user_id: 'u1',
    instagram_account_id: 1,
    content: LONG_TITLE,
    media_url: 'https://example.com/p2702.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'draft',
    scheduled_at: '2026-12-15T15:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:05:00+08:00',
    is_ai_generated: true,
  },
];

async function freezeDateWithProxy(page: Page, iso: string): Promise<void> {
  await page.addInitScript((fixedIso: string) => {
    const fixed = new Date(fixedIso).getTime();
    const RealDate = window.Date;
    window.Date = new Proxy(RealDate, {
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
    }) as DateConstructor;
  }, iso);
}

async function openPlanner(page: Page): Promise<void> {
  await freezeDateWithProxy(page, NOW_ISO);
  await page.addInitScript(() => {
    localStorage.setItem('authToken', 'mock-jwt-token');
    localStorage.setItem('selectedAccountId', '1');
  });
  await page.route(/^https:\/\/fonts\./, route => route.abort());

  await page.route(`${API}/**`, async (route: Route) => {
    const p = new URL(route.request().url()).pathname;

    if (p === '/instagram/accounts') {
      return route.fulfill({
        json: [
          {
            id: 1,
            username: 'casa.kuching',
            primary_timezone: ACCOUNT_TZ,
            secondary_timezone: BROWSER_TZ,
            telegram_chat_id: '987654',
            drive_folder_id: 'drv-1',
            is_active: true,
          },
        ],
      });
    }
    if (p === '/api/posts') {
      return route.fulfill({ json: POSTS });
    }
    if (/^\/api\/posts\/\d+\/thumbnail$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: PORTRAIT_SVG });
    }
    if (p === '/api/agent/campaign') {
      return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
    }
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });

  await page.route('https://example.com/**', route =>
    route.fulfill({ contentType: 'image/svg+xml', body: PORTRAIT_SVG }),
  );

  await page.goto('/planner');
  await expect(page.getByRole('heading', { level: 1, name: 'Planner' })).toBeVisible();
}

interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

function rectsOverlap(a: Rect, b: Rect, tol = 1): boolean {
  return (
    a.right - tol > b.left &&
    b.right - tol > a.left &&
    a.bottom - tol > b.top &&
    b.bottom - tol > a.top
  );
}

async function measureTitle(loc: Locator): Promise<{
  text: string;
  rect: Rect;
  scrollWidth: number;
  clientWidth: number;
  scrollHeight: number;
  clientHeight: number;
  lineHeight: number;
  whiteSpace: string;
  overflowX: string;
  textOverflow: string;
}> {
  return loc.evaluate(el => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const fontSize = parseFloat(cs.fontSize) || 14;
    const rawLh = parseFloat(cs.lineHeight);
    const lineHeight = Number.isFinite(rawLh) ? rawLh : fontSize * 1.2;
    return {
      text: (el.textContent ?? '').trim(),
      rect: {
        left: r.left,
        top: r.top,
        right: r.right,
        bottom: r.bottom,
        width: r.width,
        height: r.height,
      },
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
      scrollHeight: el.scrollHeight,
      clientHeight: el.clientHeight,
      lineHeight,
      whiteSpace: cs.whiteSpace,
      overflowX: cs.overflowX,
      textOverflow: cs.textOverflow,
    };
  });
}

async function getRect(loc: Locator): Promise<Rect> {
  return loc.evaluate(el => {
    const r = el.getBoundingClientRect();
    return {
      left: r.left,
      top: r.top,
      right: r.right,
      bottom: r.bottom,
      width: r.width,
      height: r.height,
    };
  });
}

test.use({ timezoneId: BROWSER_TZ });

test.describe('27.2(a) Día: título completo si cabe y elipsis solo sin sitio', () => {
  for (const width of [768, 1440]) {
    test(`a ${width} px el título > 40 caracteres se ve entero si cabe y con elipsis si no cabe`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });
      await openPlanner(page);

      await page.getByRole('button', { name: 'Día', exact: true }).click();
      const events = page.locator('.sl-calendar-wrap--day .rbc-event');
      await expect(events).toHaveCount(2);

      // Pieza 1: > 40 caracteres que cabe en el ancho de Día -> se ve entero sin recortar
      const firstEvent = events.nth(0);
      const firstTitle = await measureTitle(firstEvent.locator('.sl-event-title'));
      const firstEventRect = await getRect(firstEvent);

      expect(firstTitle.text, 'El título en Día no debe cortarse a 40 caracteres').toBe(
        MEDIUM_TITLE,
      );
      expect(firstTitle.rect.width).toBeGreaterThan(0);
      expect(
        firstTitle.scrollWidth,
        `El título medio debe verse entero a ${width} px sin truncarse`,
      ).toBeLessThanOrEqual(firstTitle.clientWidth + 1);
      expect(firstTitle.rect.right).toBeLessThanOrEqual(firstEventRect.right + 1);

      // Pieza 2: título muy largo que no cabe -> se recorta con elipsis sin desbordar
      const secondEvent = events.nth(1);
      const secondTitle = await measureTitle(secondEvent.locator('.sl-event-title'));
      const secondEventRect = await getRect(secondEvent);

      expect(secondTitle.text, 'El DOM debe conservar el título completo').toBe(LONG_TITLE);
      expect(secondTitle.whiteSpace).toBe('nowrap');
      expect(secondTitle.overflowX).toBe('hidden');
      expect(secondTitle.textOverflow).toBe('ellipsis');
      expect(
        secondTitle.scrollWidth,
        `El título muy largo debe recortarse con elipsis cuando no cabe a ${width} px`,
      ).toBeGreaterThan(secondTitle.clientWidth);
      expect(secondTitle.rect.right).toBeLessThanOrEqual(secondEventRect.right + 1);
    });
  }

  test('a 375 px el título > 40 caracteres conserva el texto completo y se recorta con elipsis sin desbordar', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);

    await page.getByRole('button', { name: 'Día', exact: true }).click();
    const events = page.locator('.sl-calendar-wrap--day .rbc-event');
    await expect(events).toHaveCount(2);

    for (const [idx, expected] of [MEDIUM_TITLE, LONG_TITLE].entries()) {
      const ev = events.nth(idx);
      const title = await measureTitle(ev.locator('.sl-event-title'));
      const evRect = await getRect(ev);

      expect(title.text).toBe(expected);
      expect(title.whiteSpace).toBe('nowrap');
      expect(title.overflowX).toBe('hidden');
      expect(title.textOverflow).toBe('ellipsis');
      expect(title.scrollWidth).toBeGreaterThan(title.clientWidth);
      expect(title.rect.right).toBeLessThanOrEqual(evRect.right + 1);
    }

    const pageOverflow = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(pageOverflow).toBeLessThanOrEqual(376);
  });
});

test.describe('27.2(b) Agenda: título en 3 líneas como máximo, sin solapes', () => {
  for (const width of [375, 768, 1440]) {
    test(`a ${width} px el título ocupa 3 líneas como máximo, con elipsis si no cabe, sin desbordar ni tapar hora, miniatura ni estado`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });
      await openPlanner(page);

      await page.getByRole('button', { name: 'Agenda', exact: true }).click();
      const rows = page.locator('.sl-calendar-wrap--agenda .rbc-agenda-table tbody tr');
      await expect(rows).toHaveCount(2);

      const expectedTitles = [MEDIUM_TITLE, LONG_TITLE];

      for (const [idx, expected] of expectedTitles.entries()) {
        const row = rows.nth(idx);
        const titleLoc = row.locator('.sl-agenda-title');
        const thumbLoc = row.locator('.sl-agenda-thumb');
        const chipLoc = row.locator('.sl-agenda-chip');
        const timeLoc = row.locator('.rbc-agenda-time-cell');
        const eventCellLoc = row.locator('.rbc-agenda-event-cell');

        const title = await measureTitle(titleLoc);
        const thumbRect = await getRect(thumbLoc);
        const chipRect = await getRect(chipLoc);
        const timeRect = await getRect(timeLoc);
        const cellRect = await getRect(eventCellLoc);
        const rowRect = await getRect(row);

        // El DOM conserva el texto; a la vista, 3 líneas como máximo con elipsis
        expect(title.text).toBe(expected);
        expect(title.whiteSpace, `Agenda a ${width} px no debe forzar nowrap`).not.toBe('nowrap');
        expect(
          await titleLoc.evaluate(el => getComputedStyle(el).getPropertyValue('-webkit-line-clamp')),
        ).toBe('3');
        expect(title.overflowX).toBe('hidden');
        expect(title.rect.height).toBeLessThanOrEqual(title.lineHeight * 3 + 2);
        expect(
          title.scrollWidth,
          `El título en Agenda a ${width} px no debe desbordar horizontalmente`,
        ).toBeLessThanOrEqual(title.clientWidth + 1);

        if (expected === LONG_TITLE) {
          // No cabe: se recorta, pero después de partirse en varias líneas
          expect(title.scrollHeight).toBeGreaterThan(title.clientHeight + 1);
          expect(title.rect.height).toBeGreaterThan(title.lineHeight * 2);
        } else if (width > 375) {
          expect(
            title.scrollHeight,
            `El título medio cabe a ${width} px y no debe recortarse`,
          ).toBeLessThanOrEqual(title.clientHeight + 1);
        }

        // No desborda la celda ni la fila
        expect(title.rect.left).toBeGreaterThanOrEqual(cellRect.left - 1);
        expect(title.rect.right).toBeLessThanOrEqual(cellRect.right + 1);
        expect(title.rect.bottom).toBeLessThanOrEqual(rowRect.bottom + 1);

        // No tapa ni la miniatura, ni el chip de estado, ni la hora
        expect(
          rectsOverlap(title.rect, thumbRect),
          `Título y miniatura se solapan en Agenda a ${width} px`,
        ).toBe(false);
        expect(
          rectsOverlap(title.rect, chipRect),
          `Título y estado se solapan en Agenda a ${width} px`,
        ).toBe(false);
        expect(
          rectsOverlap(title.rect, timeRect),
          `Título y hora se solapan en Agenda a ${width} px`,
        ).toBe(false);
      }

      const pageOverflow = await page.evaluate(() => document.documentElement.scrollWidth);
      expect(pageOverflow).toBeLessThanOrEqual(width + 1);
    });
  }
});
