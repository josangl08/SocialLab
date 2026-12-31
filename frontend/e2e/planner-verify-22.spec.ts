/**
 * E2E — Zonas táctiles de 44 px de «Tema» en Stories y «Abrir menú» (bloque 22.2b, W3 y S3).
 *
 * Comprueba en Chromium con datos simulados (spec `planner-workspace`, «Tamaños según la pantalla»):
 * - A 375×812 y 768×1024, el botón «Abrir menú» (.mobile-topbar__toggle) mide ≥ 44 px de alto.
 * - A 375×812 y 768×1024, el campo «Tema» de Stories (.sv-in) mide ≥ 44 px de alto tanto
 *   en el estado vacío como al pulsar «Cambiar tema» sobre una secuencia existente.
 */

import { test, expect, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-29T10:00:00+08:00';

const TILE_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="568"><rect width="320" height="568" fill="#4b6cb7"/></svg>';

const SEQUENCE = {
  id: 301,
  user_id: 'u1',
  instagram_account_id: 1,
  content: 'Primera pantalla de ejemplo.',
  media_url: 'https://example.com/s301-1.jpg',
  post_type: 'STORIES',
  content_format: 'story',
  status: 'draft',
  scheduled_at: null,
  created_at: '2026-12-29T08:00:00+08:00',
  content_structure: {
    topic: 'Mercado dominical',
    frames: [
      {
        index: 1,
        role: 'hook',
        text: 'Primera pantalla de ejemplo.',
        sticker: null,
        media_type: 'image',
        rendered_url: 'https://example.com/s301-1.jpg',
        state: 'pending',
      },
      {
        index: 2,
        role: 'cta',
        text: 'Segunda pantalla.',
        sticker: null,
        media_type: 'image',
        rendered_url: 'https://example.com/s301-2.jpg',
        state: 'pending',
      },
    ],
  },
};

const WEEK = [
  { date: '2026-12-28', label: 'lun 28', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-29', label: 'mar 29', published: 0, scheduled: 0, missing: 0, is_today: true },
  { date: '2026-12-30', label: 'mié 30', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-31', label: 'jue 31', published: 0, scheduled: 0, missing: 0 },
  { date: '2027-01-01', label: 'vie 1', published: 0, scheduled: 0, missing: 0 },
  { date: '2027-01-02', label: 'sáb 2', published: 0, scheduled: 0, missing: 0 },
  { date: '2027-01-03', label: 'dom 3', published: 0, scheduled: 0, missing: 0 },
];

async function freezeDate(page: Page, iso: string) {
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

async function mockApi(page: Page, sequences: unknown[]) {
  await page.route(`${API}/**`, async (route: Route) => {
    const p = new URL(route.request().url()).pathname;
    if (p === '/instagram/accounts') {
      return route.fulfill({
        json: [
          {
            id: 1,
            username: 'demo.account',
            primary_timezone: ACCOUNT_TZ,
            detected_timezone: ACCOUNT_TZ,
            telegram_chat_id: '999',
            drive_folder_id: 'drv-1',
          },
        ],
      });
    }
    if (p === '/api/stories') {
      return route.fulfill({ json: { active: [], sequences, week: WEEK } });
    }
    if (p === '/api/agent/campaign') return route.fulfill({ json: null });
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });
  await page.route('https://example.com/**', route =>
    route.fulfill({ contentType: 'image/svg+xml', body: TILE_SVG }),
  );
}

test.use({ timezoneId: ACCOUNT_TZ });

for (const viewport of [
  { width: 375, height: 812 },
  { width: 768, height: 1024 },
]) {
  test.describe(`Zonas táctiles 44 px — ${viewport.width}×${viewport.height}`, () => {
    test.use({ viewport });

    test('«Abrir menú» mide ≥ 44 px de alto', async ({ page }) => {
      await freezeDate(page, NOW_ISO);
      await page.addInitScript(() => localStorage.setItem('authToken', 'mock-jwt-token'));
      await mockApi(page, []);

      await page.goto('/planner');
      const menuBtn = page.getByRole('button', { name: 'Abrir menú' });
      await expect(menuBtn).toBeVisible();
      const menuBox = await menuBtn.boundingBox();
      expect(menuBox, 'Abrir menú debe tener caja visible').not.toBeNull();
      expect(menuBox?.height ?? 0, `Abrir menú a ${viewport.width}px`).toBeGreaterThanOrEqual(44);
    });

    test('el campo «Tema» en Stories vacío mide ≥ 44 px de alto', async ({ page }) => {
      await freezeDate(page, NOW_ISO);
      await page.addInitScript(() => localStorage.setItem('authToken', 'mock-jwt-token'));
      await mockApi(page, []);

      await page.goto('/planner');
      await page.getByRole('tab', { name: 'Stories' }).click();
      const emptyTopic = page.getByLabel('Tema');
      await expect(emptyTopic).toBeVisible();
      const emptyTopicBox = await emptyTopic.boundingBox();
      expect(emptyTopicBox, 'Tema vacío debe tener caja visible').not.toBeNull();
      expect(emptyTopicBox?.height ?? 0, `Tema vacío a ${viewport.width}px`).toBeGreaterThanOrEqual(44);
    });

    test('el campo «Tema» al pulsar «Cambiar tema» en una secuencia mide ≥ 44 px de alto', async ({ page }) => {
      await freezeDate(page, NOW_ISO);
      await page.addInitScript(() => localStorage.setItem('authToken', 'mock-jwt-token'));
      await mockApi(page, [SEQUENCE]);

      await page.goto('/planner');
      await page.getByRole('tab', { name: 'Stories' }).click();
      await page.getByRole('button', { name: 'Cambiar tema' }).click();
      const topicInput = page.getByLabel('Tema');
      await expect(topicInput).toBeVisible();
      const topicBox = await topicInput.boundingBox();
      expect(topicBox, 'Tema de secuencia debe tener caja visible').not.toBeNull();
      expect(topicBox?.height ?? 0, `Tema de secuencia a ${viewport.width}px`).toBeGreaterThanOrEqual(44);
    });
  });
}
