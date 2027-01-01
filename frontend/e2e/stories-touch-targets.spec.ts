/**
 * E2E — Zonas táctiles de 44 px en la pestaña Stories (bloque 17.8).
 *
 * Comprueba en Chromium con datos simulados (spec `planner-workspace`,
 * «Tamaños según la pantalla», y decisión 17.6):
 * - A 375×812 y 768×1024, los siete botones de 17.6 («Cambiar tema»,
 *   «Regenerar secuencia», «Programar secuencia», «Elegir de Drive»,
 *   «Subir del dispositivo», «Cambiar texto» y los de «Otras secuencias»:
 *   «Abrir», «Eliminar», «Conservar» y «Eliminar secuencia») miden ≥44 px de
 *   alto, no desbordan su contenedor ni se solapan entre sí.
 * - A 1440×900 conservan el tamaño del boceto congelado (36 px los normales
 *   y 30 px los pequeños).
 */

import { test, expect, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-29T10:00:00+08:00';

const TILE_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="568"><rect width="320" height="568" fill="#4b6cb7"/></svg>';

const SEQUENCES = [
  {
    id: 201,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Son las seis de la mañana y el mercado ya está lleno.',
    media_url: 'https://example.com/s201-1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    created_at: '2026-12-29T08:00:00+08:00',
    content_structure: {
      topic: 'el mercado de Satok un domingo',
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Son las seis de la mañana y el mercado ya está lleno.',
          sticker: null,
          media_type: 'image',
          rendered_url: 'https://example.com/s201-1.jpg',
          state: 'pending',
        },
        {
          index: 2,
          role: 'body',
          text: '¿Qué desayunas tú un domingo?',
          sticker: 'poll',
          sticker_payload: { question: 'Laksa / Kolo mee' },
          media_type: null,
          rendered_url: null,
          state: 'pending',
        },
      ],
    },
  },
  {
    id: 202,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Tres cosas que conviene saber antes de cruzar el río al atardecer con lluvia.',
    media_url: null,
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    created_at: '2026-12-27T08:00:00+08:00',
    content_structure: {
      topic: null,
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Tres cosas que conviene saber antes de cruzar el río al atardecer con lluvia.',
          sticker: null,
          media_type: null,
          rendered_url: null,
          state: 'pending',
        },
        {
          index: 2,
          role: 'cta',
          text: '¿Lo has cruzado en barca?',
          sticker: null,
          media_type: null,
          rendered_url: null,
          state: 'pending',
        },
      ],
    },
  },
];

interface TargetSpec {
  label: string;
  roleName: string | RegExp;
  desktopHeight: number;
  all?: boolean;
}

const MAIN_TARGETS: TargetSpec[] = [
  { label: 'Cambiar tema', roleName: 'Cambiar tema', desktopHeight: 36 },
  { label: 'Regenerar secuencia', roleName: 'Regenerar secuencia', desktopHeight: 36 },
  { label: 'Programar secuencia', roleName: 'Programar secuencia', desktopHeight: 36 },
  { label: 'Elegir de Drive', roleName: 'Elegir de Drive', desktopHeight: 30 },
  { label: 'Subir del dispositivo', roleName: 'Subir del dispositivo', desktopHeight: 30 },
  { label: 'Cambiar texto', roleName: 'Cambiar texto', desktopHeight: 30, all: true },
];

const OTHERS_TARGETS: TargetSpec[] = [
  { label: 'Otras secuencias → Abrir', roleName: 'Abrir', desktopHeight: 30 },
  { label: 'Otras secuencias → Eliminar', roleName: 'Eliminar', desktopHeight: 30 },
];

const OTHERS_CONFIRM_TARGETS: TargetSpec[] = [
  { label: 'Otras secuencias → Conservar', roleName: 'Conservar', desktopHeight: 30 },
  { label: 'Otras secuencias → Eliminar secuencia', roleName: 'Eliminar secuencia', desktopHeight: 30 },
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

async function openStories(page: Page) {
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
            telegram_chat_id: '987654',
          },
        ],
      });
    }
    if (p === '/api/stories') {
      return route.fulfill({ json: { active: [], sequences: SEQUENCES, week: [] } });
    }
    if (p === '/api/posts') return route.fulfill({ json: [] });
    if (p === '/api/agent/campaign') return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (p === '/api/agent/logs/latest') return route.fulfill({ json: null });
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });
  await page.route('https://example.com/**', route =>
    route.fulfill({ contentType: 'image/svg+xml', body: TILE_SVG }),
  );

  await page.goto('/planner');
  await page.getByRole('tab', { name: 'Stories' }).click();
  await expect(page.getByRole('button', { name: 'Cambiar tema' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Programar secuencia' })).toBeVisible();
}

async function expandOthers(page: Page) {
  const summary = page.getByText('Otras secuencias (1)');
  await expect(summary).toBeVisible();
  await summary.click();
  await expect(page.getByRole('button', { name: 'Abrir', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Eliminar', exact: true })).toBeVisible();
}

async function collectLayoutIssues(
  page: Page,
  targets: TargetSpec[],
  mode: { kind: 'mobile' } | { kind: 'desktop' },
): Promise<string[]> {
  const issues: string[] = [];

  for (const target of targets) {
    const loc = page.getByRole('button', { name: target.roleName, exact: true });
    const count = await loc.count();
    if (count === 0) {
      issues.push(`${target.label}: botón no encontrado`);
      continue;
    }
    const indices = target.all ? Array.from({ length: count }, (_, i) => i) : [0];
    for (const idx of indices) {
      const btn = loc.nth(idx);
      const suffix = target.all && count > 1 ? ` [#${idx + 1}]` : '';
      const visible = await btn.isVisible();
      if (!visible) {
        issues.push(`${target.label}${suffix}: botón no visible`);
        continue;
      }

      const metric = await btn.evaluate(el => {
        const r = el.getBoundingClientRect();
        const parent = el.parentElement;
        const pr = parent ? parent.getBoundingClientRect() : null;
        return {
          height: r.height,
          width: r.width,
          left: r.left,
          right: r.right,
          top: r.top,
          bottom: r.bottom,
          parentTag: parent?.tagName.toLowerCase() ?? null,
          parentLeft: pr?.left ?? null,
          parentRight: pr?.right ?? null,
          parentTop: pr?.top ?? null,
          parentBottom: pr?.bottom ?? null,
        };
      });

      if (mode.kind === 'mobile') {
        if (metric.height < 44) {
          issues.push(`${target.label}${suffix}: alto ${metric.height.toFixed(1)} px (< 44 px)`);
        }
      } else if (Math.abs(metric.height - target.desktopHeight) > 1) {
        issues.push(
          `${target.label}${suffix}: alto ${metric.height.toFixed(1)} px (esperado ${target.desktopHeight} px en escritorio)`,
        );
      }

      if (
        metric.parentLeft !== null &&
        metric.parentRight !== null &&
        (metric.left < metric.parentLeft - 1 || metric.right > metric.parentRight + 1)
      ) {
        issues.push(
          `${target.label}${suffix}: desborda horizontalmente su contenedor (${metric.left.toFixed(1)}..${metric.right.toFixed(1)} vs ${metric.parentLeft.toFixed(1)}..${metric.parentRight.toFixed(1)})`,
        );
      }
      if (
        metric.parentTop !== null &&
        metric.parentBottom !== null &&
        (metric.top < metric.parentTop - 1 || metric.bottom > metric.parentBottom + 1)
      ) {
        issues.push(
          `${target.label}${suffix}: desborda verticalmente su contenedor (${metric.top.toFixed(1)}..${metric.bottom.toFixed(1)} vs ${metric.parentTop.toFixed(1)}..${metric.parentBottom.toFixed(1)})`,
        );
      }
    }
  }

  const overlapsAndOverflow = await page.evaluate(() => {
    const root = document.querySelector('.sv');
    const issues: string[] = [];
    if (document.documentElement.scrollWidth > window.innerWidth + 1) {
      issues.push(
        `Desborde horizontal de página: scrollWidth=${document.documentElement.scrollWidth} > innerWidth=${window.innerWidth}`,
      );
    }
    if (!root) {
      issues.push('No se encontró el contenedor .sv');
      return issues;
    }

    const buttons = Array.from(root.querySelectorAll('button')).filter(btn => {
      const r = btn.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && getComputedStyle(btn).visibility !== 'hidden';
    });

    for (let i = 0; i < buttons.length; i++) {
      const a = buttons[i].getBoundingClientRect();
      for (let j = i + 1; j < buttons.length; j++) {
        const b = buttons[j].getBoundingClientRect();
        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ox > 1 && oy > 1) {
          const la = (buttons[i].textContent ?? '').replace(/\s+/g, ' ').trim();
          const lb = (buttons[j].textContent ?? '').replace(/\s+/g, ' ').trim();
          issues.push(`Solapamiento entre «${la}» y «${lb}» (${ox.toFixed(1)}×${oy.toFixed(1)} px)`);
        }
      }
    }
    return issues;
  });

  return [...issues, ...overlapsAndOverflow];
}

test.describe('Stories — zonas táctiles de 44 px en móvil y tableta', () => {
  for (const vp of [
    { name: '375×812 (móvil)', width: 375, height: 812 },
    { name: '768×1024 (tableta)', width: 768, height: 1024 },
  ]) {
    test(`${vp.name}: los siete botones miden ≥44 px, sin desbordes ni solapamientos`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openStories(page);
      await expandOthers(page);

      const issues = await collectLayoutIssues(page, [...MAIN_TARGETS, ...OTHERS_TARGETS], { kind: 'mobile' });

      // Comprobar también los botones de confirmación dentro de «Otras secuencias».
      await page.getByRole('button', { name: 'Eliminar', exact: true }).click();
      await expect(page.getByRole('button', { name: 'Eliminar secuencia', exact: true })).toBeVisible();
      const confirmIssues = await collectLayoutIssues(page, OTHERS_CONFIRM_TARGETS, { kind: 'mobile' });

      expect([...issues, ...confirmIssues]).toEqual([]);
    });
  }

  test('1440×900 (escritorio): los siete botones conservan su tamaño del boceto (36 px / 30 px)', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openStories(page);
    await expandOthers(page);

    const issues = await collectLayoutIssues(page, [...MAIN_TARGETS, ...OTHERS_TARGETS], { kind: 'desktop' });

    await page.getByRole('button', { name: 'Eliminar', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Eliminar secuencia', exact: true })).toBeVisible();
    const confirmIssues = await collectLayoutIssues(page, OTHERS_CONFIRM_TARGETS, { kind: 'desktop' });

    expect([...issues, ...confirmIssues]).toEqual([]);
  });
});
