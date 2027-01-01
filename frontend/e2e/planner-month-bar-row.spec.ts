/**
 * E2E — Barra de mes: título y flechas en la misma fila (bloque 31.1).
 *
 * Pruebas adversariales desde `openspec/changes/interfaz-planner/tasks.md`
 * (bloque 31) y `specs/planner-workspace/spec.md`, con datos simulados:
 * - A 375×812 en Mes, Semana, Día y Agenda, tanto en diciembre como en
 *   septiembre (el título más largo): título y flechas en la misma fila,
 *   título entero sin recortar ni partirse en varias líneas, sin desbordar
 *   ni solaparse, y flechas y «Hoy» de al menos 44 px.
 * - A 768×1024 y 1440×900 en las cuatro vistas (con septiembre): título y
 *   flechas también en la misma fila, sin recortes ni desbordes.
 */

import { test, expect, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const BROWSER_TZ = 'Europe/Madrid';

const POST_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';

const POSTS = [
  {
    id: 3101,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Desayuno de laksa en el mercado matinal de Kuching',
    media_url: 'https://example.com/p3101.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-15T11:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
  },
  {
    id: 3102,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Preparando la campaña de septiembre en el estudio',
    media_url: 'https://example.com/p3102.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-09-16T11:00:00+08:00',
    publication_date: null,
    created_at: '2026-09-10T10:00:00+08:00',
    is_ai_generated: false,
  },
];

interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

interface MonthBarMeasurement {
  bar: Rect;
  title: {
    text: string;
    rect: Rect;
    scrollWidth: number;
    clientWidth: number;
    scrollHeight: number;
    clientHeight: number;
    lineHeight: number;
  };
  nav: Rect;
  prev: Rect;
  today: Rect;
  next: Rect;
  seg: Rect;
  docScrollWidth: number;
}

function centerY(r: Rect): number {
  return r.top + r.height / 2;
}

function rectsOverlap(a: Rect, b: Rect, tol = 1): boolean {
  return (
    a.right - tol > b.left &&
    b.right - tol > a.left &&
    a.bottom - tol > b.top &&
    b.bottom - tol > a.top
  );
}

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

async function openPlanner(page: Page, nowIso: string): Promise<void> {
  await freezeDateWithProxy(page, nowIso);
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
      return route.fulfill({ contentType: 'image/svg+xml', body: POST_SVG });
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
    route.fulfill({ contentType: 'image/svg+xml', body: POST_SVG }),
  );

  await page.goto('/planner');
  await expect(page.getByRole('heading', { level: 1, name: 'Planner' })).toBeVisible();
  await expect(page.locator('.pmb-label')).toBeVisible();
}

async function measureMonthBar(page: Page): Promise<MonthBarMeasurement> {
  return page.evaluate(() => {
    const toRect = (el: Element): Rect => {
      const r = el.getBoundingClientRect();
      return {
        left: r.left,
        top: r.top,
        right: r.right,
        bottom: r.bottom,
        width: r.width,
        height: r.height,
      };
    };

    const bar = document.querySelector('.pmb');
    const title = document.querySelector('.pmb-label');
    const nav = document.querySelector('.pmb-nav');
    const prev = document.querySelector('.pmb-nav button[aria-label="Anterior"]');
    const today = document.querySelector('.pmb-nav button.pmb-today');
    const next = document.querySelector('.pmb-nav button[aria-label="Siguiente"]');
    const seg = document.querySelector('.pmb-seg');

    if (!bar || !title || !nav || !prev || !today || !next || !seg) {
      throw new Error('Faltan elementos de PlannerMonthBar en el DOM');
    }

    const cs = getComputedStyle(title);
    const fontSize = parseFloat(cs.fontSize) || 16;
    const rawLh = parseFloat(cs.lineHeight);
    const lineHeight = Number.isFinite(rawLh) ? rawLh : fontSize * 1.2;

    return {
      bar: toRect(bar),
      title: {
        text: (title.textContent ?? '').trim(),
        rect: toRect(title),
        scrollWidth: title.scrollWidth,
        clientWidth: title.clientWidth,
        scrollHeight: title.scrollHeight,
        clientHeight: title.clientHeight,
        lineHeight,
      },
      nav: toRect(nav),
      prev: toRect(prev),
      today: toRect(today),
      next: toRect(next),
      seg: toRect(seg),
      docScrollWidth: document.documentElement.scrollWidth,
    };
  });
}

async function assertMonthBarInRow(
  page: Page,
  options: {
    viewportWidth: number;
    expectedTitle: string;
    requireTouchTarget: boolean;
    contextLabel: string;
  },
): Promise<void> {
  const { viewportWidth, expectedTitle, requireTouchTarget, contextLabel } = options;

  await expect(page.locator('.pmb-label')).toHaveText(expectedTitle);

  const m = await measureMonthBar(page);
  const issues: string[] = [];

  // 1. Título y flechas en la misma fila, sin solaparse
  const verticallyAligned =
    m.title.rect.top < m.nav.bottom &&
    m.nav.top < m.title.rect.bottom &&
    Math.abs(centerY(m.title.rect) - centerY(m.nav)) <= 6;
  if (!verticallyAligned) {
    issues.push(
      `título (top=${m.title.rect.top.toFixed(1)}, bottom=${m.title.rect.bottom.toFixed(1)}) ` +
        `y flechas (top=${m.nav.top.toFixed(1)}, bottom=${m.nav.bottom.toFixed(1)}) no están en la misma fila`,
    );
  }
  if (m.title.rect.right > m.nav.left + 1) {
    issues.push(
      `el título (right=${m.title.rect.right.toFixed(1)}) se solapa con las flechas (left=${m.nav.left.toFixed(1)})`,
    );
  }

  // Las tres teclas de navegación (Anterior, Hoy, Siguiente) en la misma fila sin solaparse
  if (m.prev.right > m.today.left + 1 || m.today.right > m.next.left + 1) {
    issues.push('las flechas y «Hoy» se solapan horizontalmente');
  }
  if (
    Math.abs(centerY(m.prev) - centerY(m.today)) > 4 ||
    Math.abs(centerY(m.today) - centerY(m.next)) > 4
  ) {
    issues.push('las flechas y «Hoy» no están alineadas en la misma fila');
  }

  // 2. Título entero en una sola línea, sin recortar
  if (m.title.rect.height > m.title.lineHeight * 1.5) {
    issues.push(
      `el título «${m.title.text}» se parte en varias líneas ` +
        `(height=${m.title.rect.height.toFixed(1)}, lineHeight=${m.title.lineHeight.toFixed(1)})`,
    );
  }
  if (m.title.scrollWidth > m.title.clientWidth + 1) {
    issues.push(
      `el título «${m.title.text}» se recorta horizontalmente ` +
        `(scrollWidth=${m.title.scrollWidth}, clientWidth=${m.title.clientWidth})`,
    );
  }
  if (m.title.scrollHeight > m.title.clientHeight + 1) {
    issues.push(
      `el título «${m.title.text}» se recorta verticalmente ` +
        `(scrollHeight=${m.title.scrollHeight}, clientHeight=${m.title.clientHeight})`,
    );
  }

  // 3. Sin desbordar ni solaparse con el selector de vista
  if (m.title.rect.left < m.bar.left - 1 || m.title.rect.right > m.bar.right + 1) {
    issues.push(
      `el título desborda .pmb (title=[${m.title.rect.left.toFixed(1)}, ${m.title.rect.right.toFixed(1)}], ` +
        `bar=[${m.bar.left.toFixed(1)}, ${m.bar.right.toFixed(1)}])`,
    );
  }
  if (m.nav.left < m.bar.left - 1 || m.nav.right > m.bar.right + 1) {
    issues.push(
      `las flechas desbordan .pmb (nav=[${m.nav.left.toFixed(1)}, ${m.nav.right.toFixed(1)}], ` +
        `bar=[${m.bar.left.toFixed(1)}, ${m.bar.right.toFixed(1)}])`,
    );
  }
  if (m.bar.right > viewportWidth + 1) {
    issues.push(`la barra .pmb desborda el viewport (right=${m.bar.right.toFixed(1)} > ${viewportWidth})`);
  }
  if (m.docScrollWidth > viewportWidth + 1) {
    issues.push(`desborde horizontal de página (scrollWidth=${m.docScrollWidth} > ${viewportWidth})`);
  }
  if (rectsOverlap(m.title.rect, m.seg) || rectsOverlap(m.nav, m.seg)) {
    issues.push('el título o las flechas se solapan con el selector de vista');
  }

  // 4. Flechas y «Hoy» de al menos 44 px (ancho y alto) en móvil y tableta
  if (requireTouchTarget) {
    const controls: { name: string; rect: Rect }[] = [
      { name: 'Anterior', rect: m.prev },
      { name: 'Hoy', rect: m.today },
      { name: 'Siguiente', rect: m.next },
    ];
    for (const c of controls) {
      if (c.rect.width < 44 || c.rect.height < 44) {
        issues.push(
          `«${c.name}» mide ${c.rect.width.toFixed(1)}×${c.rect.height.toFixed(1)} px (< 44×44 px)`,
        );
      }
    }
  }

  expect(issues, `${contextLabel} (${expectedTitle})`).toEqual([]);
}

async function selectView(page: Page, viewLabel: 'Mes' | 'Semana' | 'Día' | 'Agenda'): Promise<void> {
  const btn = page.locator('.pmb-seg').getByRole('button', { name: viewLabel, exact: true });
  await btn.click();
  await expect(btn).toHaveAttribute('aria-pressed', 'true');
}

test.use({ timezoneId: BROWSER_TZ });

const DECEMBER_VIEWS: { view: 'Mes' | 'Semana' | 'Día' | 'Agenda'; title: string }[] = [
  { view: 'Mes', title: 'Diciembre 2026' },
  { view: 'Semana', title: '14 dic – 20 dic' },
  { view: 'Día', title: 'Mar 15 dic' },
  { view: 'Agenda', title: '15 dic – 13 ene' },
];

const SEPTEMBER_VIEWS: { view: 'Mes' | 'Semana' | 'Día' | 'Agenda'; title: string }[] = [
  { view: 'Mes', title: 'Septiembre 2026' },
  { view: 'Semana', title: '14 sep – 20 sep' },
  { view: 'Día', title: 'Mié 16 sep' },
  { view: 'Agenda', title: '16 sep – 15 oct' },
];

test.describe('31.1 Barra de mes a 375 px: título y flechas en la misma fila', () => {
  test('375×812 — diciembre 2026: Mes, Semana, Día y Agenda mantienen título y flechas en una fila con controles ≥ 44 px', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page, '2026-12-15T10:00:00+08:00');

    for (const { view, title } of DECEMBER_VIEWS) {
      await selectView(page, view);
      await assertMonthBarInRow(page, {
        viewportWidth: 375,
        expectedTitle: title,
        requireTouchTarget: true,
        contextLabel: `375 px · diciembre · ${view}`,
      });
    }
  });

  test('375×812 — septiembre 2026 (título más largo): Mes, Semana, Día y Agenda mantienen título y flechas en una fila con controles ≥ 44 px', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page, '2026-09-16T10:00:00+08:00');

    for (const { view, title } of SEPTEMBER_VIEWS) {
      await selectView(page, view);
      await assertMonthBarInRow(page, {
        viewportWidth: 375,
        expectedTitle: title,
        requireTouchTarget: true,
        contextLabel: `375 px · septiembre · ${view}`,
      });
    }
  });
});

test.describe('31.1 Barra de mes a 768 y 1440 px: título y flechas en la misma fila', () => {
  const desktopAndTablet = [
    { name: '768×1024', width: 768, height: 1024, requireTouchTarget: true },
    { name: '1440×900', width: 1440, height: 900, requireTouchTarget: false },
  ] as const;

  for (const vp of desktopAndTablet) {
    test(`${vp.name} — septiembre 2026: Mes, Semana, Día y Agenda mantienen título y flechas en la misma fila`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openPlanner(page, '2026-09-16T10:00:00+08:00');

      for (const { view, title } of SEPTEMBER_VIEWS) {
        await selectView(page, view);
        await assertMonthBarInRow(page, {
          viewportWidth: vp.width,
          expectedTitle: title,
          requireTouchTarget: vp.requireTouchTarget,
          contextLabel: `${vp.name} · septiembre · ${view}`,
        });
      }
    });
  }
});
