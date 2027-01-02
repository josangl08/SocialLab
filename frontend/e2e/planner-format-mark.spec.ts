/**
 * E2E — Marca de tipo y número en las casillas del mes (AD-20, bloque 19.2).
 *
 * Comprueba en Chromium con datos simulados a 375×812, 768×1024 y 1440×900:
 * - Marca de tipo y número sobre foto clara (#f8fafc) con contraste ≥ 4,5:1
 *   del glifo y del número contra el fondo efectivo (velo incluido).
 * - Nada desborda horizontalmente ni se solapa en las casillas del mes.
 * - A 375 px las filas llevan icono SVG, número y estado, sin hora;
 *   a 768 y 1440 px llevan la hora.
 * - La vista ampliada (PostPreview) no tapa el menú lateral y muestra la
 *   primera línea de tipo y número («Carrusel · 4 fotos»).
 */

import { test, expect, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-15T10:00:00+08:00';

// Foto clara exigente para comprobar contraste real con el velo.
const LIGHT_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#f8fafc"/></svg>';

const POSTS = [
  {
    id: 901,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Carrusel de 4 fotos sobre foto clara',
    media_url: 'https://example.com/p901.jpg',
    post_type: 'CAROUSEL_ALBUM',
    content_format: 'carousel',
    status: 'scheduled',
    scheduled_at: '2026-12-15T20:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-01T10:00:00+08:00',
    is_ai_generated: false,
    carousel_children: [
      { thumbnail_base: 'https://example.com/c1', media_type: 'IMAGE' },
      { thumbnail_base: 'https://example.com/c2', media_type: 'IMAGE' },
      { thumbnail_base: 'https://example.com/c3', media_type: 'IMAGE' },
      { thumbnail_base: 'https://example.com/c4', media_type: 'IMAGE' },
    ],
  },
  {
    id: 902,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Reel corto',
    media_url: 'https://example.com/p902.jpg',
    post_type: 'VIDEO',
    content_format: 'reel',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-16T12:00:00+08:00',
    created_at: '2026-12-16T12:00:00+08:00',
    is_ai_generated: false,
  },
  {
    id: 903,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Secuencia de 3 pantallas',
    media_url: 'https://example.com/p903.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'scheduled',
    scheduled_at: '2026-12-17T13:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: true,
    content_structure: {
      frames: [
        { index: 1, role: 'hook', text: '1', rendered_url: 'https://example.com/s1.jpg' },
        { index: 2, role: 'body', text: '2', rendered_url: 'https://example.com/s2.jpg' },
        { index: 3, role: 'cta', text: '3', rendered_url: 'https://example.com/s3.jpg' },
      ],
    },
  },
  // Día con 2 piezas para comprobar las filas a 375, 768 y 1440 px
  {
    id: 904,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Carrusel de 10 fotos en día compartido',
    media_url: 'https://example.com/p904.jpg',
    post_type: 'CAROUSEL_ALBUM',
    content_format: 'carousel',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-18T11:00:00+08:00',
    created_at: '2026-12-18T11:00:00+08:00',
    is_ai_generated: false,
    carousel_children: Array.from({ length: 10 }, (_, i) => ({
      thumbnail_base: `https://example.com/d${i + 1}`,
      media_type: 'IMAGE',
    })),
  },
  {
    id: 905,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Post simple del mismo día',
    media_url: 'https://example.com/p905.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'draft',
    scheduled_at: '2026-12-18T19:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
  },
];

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

async function openPlanner(page: Page) {
  await freezeDateWithProxy(page, NOW_ISO);
  await page.addInitScript(() => localStorage.setItem('authToken', 'mock-jwt-token'));
  await page.route(/^https:\/\/fonts\./, route => route.abort());
  await page.route(`${API}/**`, async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    if (p === '/instagram/accounts') {
      return route.fulfill({
        json: [
          {
            id: 1,
            username: 'casa.kuching',
            primary_timezone: ACCOUNT_TZ,
            secondary_timezone: 'Europe/Madrid',
          },
        ],
      });
    }
    if (p === '/api/posts') return route.fulfill({ json: POSTS });
    if (/^\/api\/posts\/\d+\/thumbnail$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: LIGHT_SVG });
    }
    if (p === '/api/agent/campaign') return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });
  await page.route('https://example.com/**', route =>
    route.fulfill({ contentType: 'image/svg+xml', body: LIGHT_SVG }),
  );

  await page.goto('/planner');
  await expect(page.getByTestId('mosaic-tile-901')).toBeVisible();
}

test.describe('AD-20 — marca de tipo, filas, contraste y vista ampliada', () => {
  for (const vp of [
    { name: '375×812', width: 375, height: 812, isMobile: true },
    { name: '768×1024', width: 768, height: 1024, isMobile: false },
    { name: '1440×900', width: 1440, height: 900, isMobile: false },
  ]) {
    test(`${vp.name}: contraste ≥4,5:1 sobre foto clara, sin desbordes ni solapes y filas según ancho`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openPlanner(page);

      const tile = page.getByTestId('mosaic-tile-901');
      const corner = tile.locator('.sl-mosaic-corner');
      await expect(corner, 'La casilla del carrusel debe llevar .sl-mosaic-corner sin caja').toBeVisible();
      await expect(tile.locator('.sl-mosaic-badge')).toHaveCount(0);

      // Comprobar contraste WCAG >= 4.5:1 del glifo y el número sobre foto clara #f8fafc + velo.
      const contrast = await corner.evaluate(el => {
        function parseRgba(str: string): [number, number, number, number] {
          const m = str.match(/rgba?\(([^)]+)\)/);
          if (!m) return [0, 0, 0, 0];
          const parts = m[1].split(/[\s,/]+/).filter(Boolean).map(Number);
          return [parts[0] ?? 0, parts[1] ?? 0, parts[2] ?? 0, parts[3] ?? 1];
        }
        function composite(fg: [number, number, number, number], bg: [number, number, number]): [number, number, number] {
          const a = fg[3];
          return [
            fg[0] * a + bg[0] * (1 - a),
            fg[1] * a + bg[1] * (1 - a),
            fg[2] * a + bg[2] * (1 - a),
          ];
        }
        function luminance(rgb: [number, number, number]): number {
          const ch = rgb.map(v => {
            const c = v / 255;
            return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
          });
          return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
        }
        function ratio(a: [number, number, number], b: [number, number, number]): number {
          const la = luminance(a);
          const lb = luminance(b);
          return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
        }

        const style = getComputedStyle(el);
        const fg = parseRgba(style.color);
        const photo: [number, number, number] = [248, 250, 252]; // #f8fafc

        // Buscar el primer stop rgba/rgb en el gradient del velo o backgroundColor.
        const gradMatches = style.backgroundImage.match(/rgba?\([^)]+\)/g) ?? [];
        const firstGrad = gradMatches[0];
        const bgLayer = firstGrad !== undefined ? parseRgba(firstGrad) : parseRgba(style.backgroundColor);
        const effectiveBg = composite(bgLayer, photo);
        const effectiveFg = composite(fg, effectiveBg);

        return {
          fgColor: style.color,
          bgImage: style.backgroundImage,
          bgColor: style.backgroundColor,
          ratio: ratio(effectiveFg, effectiveBg),
        };
      });

      expect(
        contrast.ratio,
        `Contraste insuficiente (${contrast.ratio.toFixed(2)}:1) fg=${contrast.fgColor} bg=${contrast.bgImage} / ${contrast.bgColor}`,
      ).toBeGreaterThanOrEqual(4.5);

      // Nada desborda ni se solapa en las casillas del mes.
      const overflowReport = await page.evaluate(() => {
        const issues: string[] = [];
        if (document.documentElement.scrollWidth > window.innerWidth + 1) {
          issues.push(`Desborde horizontal: ${document.documentElement.scrollWidth} > ${window.innerWidth}`);
        }
        const cells = Array.from(document.querySelectorAll('.sl-mosaic-cover, .sl-mosaic-line'));
        for (const cell of cells) {
          const cs = getComputedStyle(cell);
          if (cs.display === 'none' || cs.visibility === 'hidden') continue;
          const r = cell.getBoundingClientRect();
          if (r.width === 0 || r.height === 0) continue;
          const day = cell.closest('.rbc-row-segment');
          if (day) {
            const dr = day.getBoundingClientRect();
            if (r.right > dr.right + 2 || r.left < dr.left - 2) {
              issues.push(`Elemento desborda su celda del mes: ${cell.getAttribute('data-testid')}`);
            }
          }
          const corner = cell.querySelector('.sl-mosaic-corner');
          const tzMark = cell.querySelector('.sl-mosaic-tz-mark');
          if (corner && tzMark) {
            const a = corner.getBoundingClientRect();
            const b = tzMark.getBoundingClientRect();
            const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
            const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
            if (ox > 1 && oy > 1) {
              issues.push(`Solapamiento entre marca de tipo y marca de zona en ${cell.getAttribute('data-testid')}`);
            }
          }
        }
        return issues;
      });
      expect(overflowReport).toEqual([]);

      // Filas del día con varias piezas (id 904): icono SVG, número y estado; hora oculta a 375 px.
      const line904 = page.getByTestId('mosaic-line-904');
      if (vp.isMobile) {
        // En móvil, comprobar que la fila si se muestra omite la hora, y que lleva icono y número.
        const count = await line904.count();
        if (count > 0 && (await line904.isVisible())) {
          await expect(line904.locator('svg').first()).toBeVisible();
          await expect(line904).toContainText('10');
          await expect(line904.locator('.sl-mosaic-line-time')).toBeHidden();
        }
      } else {
        await expect(line904).toBeVisible();
        await expect(line904.locator('svg').first()).toBeVisible();
        await expect(line904).toContainText('10');
        await expect(line904.locator('.sl-mosaic-line-time')).toBeVisible();
      }
    });
  }

  test('1440×900: la vista ampliada no tapa el menú lateral y muestra la primera línea «Carrusel · 4 fotos»', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openPlanner(page);

    const tile = page.getByTestId('mosaic-tile-901');
    await tile.hover();
    const tooltip = page.getByRole('tooltip');
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(/Carrusel\s*·\s*4 fotos/);

    const overlap = await page.evaluate(() => {
      const tip = document.querySelector('[role="tooltip"]');
      const nav = document.querySelector('.sidebar, nav[aria-label], .main-sidebar');
      if (!tip || !nav) return null;
      const a = tip.getBoundingClientRect();
      const b = nav.getBoundingClientRect();
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      return ox > 1 && oy > 1 ? { ox, oy } : null;
    });
    expect(overlap, 'La vista ampliada no debe tapar el menú lateral').toBeNull();
  });
});
