/**
 * E2E — Botones de campaña («Rechazar campaña» y «Aprobar campaña») a 360 px (bloque 32.1b).
 *
 * Pruebas adversariales desde `openspec/changes/interfaz-planner/tasks.md`
 * (bloque 32) y `specs/monthly-campaign-strategy/spec.md`, con datos simulados
 * y Plus Jakarta Sans cargada desde fichero local (`backend/assets/fonts/PlusJakartaSans[wght].ttf`,
 * licencia OFL en `backend/assets/fonts/OFL.txt`):
 * - A 360×800: «Rechazar campaña» y «Aprobar campaña» en la misma fila,
 *   sin solaparse, sin recortar el texto ni desbordar, y de al menos 44 px de alto.
 * - A 375×812, 768×1024 y 1440×900: se mantienen las mismas garantías sin regresión.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect, type Page, type Route } from '@playwright/test';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const API = 'http://localhost:8000';
const TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-15T10:00:00+08:00';
const PLUS_JAKARTA_FONT_PATH = path.resolve(__dirname, '../../backend/assets/fonts/PlusJakartaSans[wght].ttf');

let plusJakartaDataUrlCache: string | null = null;

function getPlusJakartaDataUrl(): string {
  if (!plusJakartaDataUrlCache) {
    const b64 = fs.readFileSync(PLUS_JAKARTA_FONT_PATH).toString('base64');
    plusJakartaDataUrlCache = `data:font/ttf;base64,${b64}`;
  }
  return plusJakartaDataUrlCache;
}

const DRAFT_CAMPAIGN = {
  id: 'camp-dec-2026',
  account_id: 12,
  month_date: '2026-12-01',
  strategy_mode: 'commercial_campaign',
  title: 'Reservas para enero',
  description: 'Enseñar cómo es dormir aquí y abrir las reservas del nuevo año.',
  status: 'pending_approval',
  generated_by: 'hermes',
  milestones: [],
  weekly_focus: {
    '1': '[Story] Así empieza el mes en Kuching',
    '2': '[Proof] Una noche en la casa junto al río',
    '3': '[Offer] Qué incluye la reserva directa',
    '4': '[Reflection] Últimas habitaciones disponibles',
  },
  shot_list: {
    '1': [{ format: 'post', brief: '1 foto del patio al amanecer' }],
  },
};

interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

interface ButtonMeasurement {
  text: string;
  rect: Rect;
  scrollWidth: number;
  clientWidth: number;
  scrollHeight: number;
  clientHeight: number;
}

interface CampaignButtonsMeasurement {
  mcb: Rect;
  reject: ButtonMeasurement;
  approve: ButtonMeasurement;
  docScrollWidth: number;
}

function centerY(r: Rect): number {
  return r.top + r.height / 2;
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

async function loadLocalPlusJakarta(page: Page): Promise<void> {
  const dataUrl = getPlusJakartaDataUrl();
  await page.addStyleTag({
    content: `@font-face {
      font-family: 'Plus Jakarta Sans';
      font-style: normal;
      font-weight: 200 800;
      font-display: block;
      src: url('${dataUrl}') format('truetype');
    }`,
  });
  await page.evaluate(async () => {
    await Promise.all([
      document.fonts.load("400 14px 'Plus Jakarta Sans'"),
      document.fonts.load("600 14px 'Plus Jakarta Sans'"),
      document.fonts.load("700 16px 'Plus Jakarta Sans'"),
    ]);
    await document.fonts.ready;
    const loaded = Array.from(document.fonts).some(
      f => f.family.replace(/['"]/g, '') === 'Plus Jakarta Sans' && f.status === 'loaded',
    );
    if (!loaded) {
      throw new Error('Plus Jakarta Sans no se cargó desde el fichero local');
    }
  });
}

async function openPlannerWithDraftCampaign(page: Page): Promise<{ getApproveCount: () => number }> {
  let campaignState: Record<string, unknown> = structuredClone(DRAFT_CAMPAIGN);
  let approveCount = 0;

  await freezeDateWithProxy(page, NOW_ISO);
  await page.addInitScript(() => {
    localStorage.setItem('authToken', 'mock-jwt-token');
    localStorage.setItem('selectedAccountId', '12');
  });
  await page.route(/^https:\/\/fonts\./, route => route.abort());

  await page.route(`${API}/**`, async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    const method = route.request().method();

    if (p === '/instagram/accounts') {
      return route.fulfill({
        json: [
          {
            id: 12,
            username: 'casa.kuching',
            account_name: 'Casa Kuching',
            primary_timezone: TZ,
            secondary_timezone: 'Europe/Madrid',
            telegram_chat_id: '987654',
            drive_folder_id: 'drv-1',
            is_active: true,
          },
        ],
      });
    }
    if (p === '/api/agent/campaign') {
      return route.fulfill({ json: campaignState });
    }
    if (p === '/api/agent/campaign/camp-dec-2026/approve' && method === 'POST') {
      approveCount += 1;
      campaignState = { ...campaignState, status: 'approved' };
      return route.fulfill({ json: { status: 'approved' } });
    }
    if (p === '/api/agent/campaign/camp-dec-2026/reject' && method === 'POST') {
      campaignState = { ...campaignState, status: 'rejected' };
      return route.fulfill({ json: { status: 'rejected' } });
    }
    if (p === '/api/posts') return route.fulfill({ json: [] });
    if (p === '/api/stories') return route.fulfill({ json: { active: [], sequences: [], week: [] } });
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (method === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });

  await page.goto('/planner');
  await expect(page.getByRole('region', { name: 'Campaña del mes' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Rechazar campaña' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Aprobar campaña' })).toBeVisible();
  await loadLocalPlusJakarta(page);

  return { getApproveCount: () => approveCount };
}

async function measureCampaignButtons(page: Page): Promise<CampaignButtonsMeasurement> {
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

    const mcb = document.querySelector('.mcb');
    const buttons = Array.from(document.querySelectorAll('.mcb-decide button'));
    const rejectEl = buttons.find(b => (b.textContent ?? '').trim() === 'Rechazar campaña');
    const approveEl = buttons.find(b => (b.textContent ?? '').trim() === 'Aprobar campaña');

    if (!mcb || !rejectEl || !approveEl) {
      throw new Error('Faltan .mcb o los botones «Rechazar campaña» / «Aprobar campaña» en el DOM');
    }

    const measureBtn = (el: Element): ButtonMeasurement => ({
      text: (el.textContent ?? '').replace(/\s+/g, ' ').trim(),
      rect: toRect(el),
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
      scrollHeight: el.scrollHeight,
      clientHeight: el.clientHeight,
    });

    return {
      mcb: toRect(mcb),
      reject: measureBtn(rejectEl),
      approve: measureBtn(approveEl),
      docScrollWidth: document.documentElement.scrollWidth,
    };
  });
}

async function assertCampaignButtonsInSameRow(
  page: Page,
  viewportWidth: number,
  contextLabel: string,
): Promise<void> {
  const m = await measureCampaignButtons(page);
  const issues: string[] = [];

  // 1. Ambos botones en la misma fila, sin solaparse
  const sameRow =
    Math.abs(m.reject.rect.top - m.approve.rect.top) <= 2 &&
    Math.abs(centerY(m.reject.rect) - centerY(m.approve.rect)) <= 4;
  if (!sameRow) {
    issues.push(
      `los botones se apilan en vez de compartir fila: Rechazar (top=${m.reject.rect.top.toFixed(1)}, ` +
        `bottom=${m.reject.rect.bottom.toFixed(1)}) vs Aprobar (top=${m.approve.rect.top.toFixed(1)}, ` +
        `bottom=${m.approve.rect.bottom.toFixed(1)})`,
    );
  }
  const horizontallySeparated =
    m.reject.rect.right <= m.approve.rect.left + 1 || m.approve.rect.right <= m.reject.rect.left + 1;
  if (sameRow && !horizontallySeparated) {
    issues.push(
      `los botones se solapan horizontalmente: Rechazar=[${m.reject.rect.left.toFixed(1)}, ${m.reject.rect.right.toFixed(1)}] ` +
        `vs Aprobar=[${m.approve.rect.left.toFixed(1)}, ${m.approve.rect.right.toFixed(1)}]`,
    );
  }

  // 2. Alto táctil de al menos 44 px y sin recortar el texto ni desbordar
  const entries: Array<{ label: string; btn: ButtonMeasurement }> = [
    { label: 'Rechazar campaña', btn: m.reject },
    { label: 'Aprobar campaña', btn: m.approve },
  ];
  for (const { label, btn } of entries) {
    if (btn.rect.height < 44) {
      issues.push(`«${label}» mide ${btn.rect.height.toFixed(1)} px de alto (< 44 px)`);
    }
    if (btn.scrollWidth > btn.clientWidth + 1) {
      issues.push(
        `«${label}» recorta texto horizontalmente (scrollWidth=${btn.scrollWidth} > clientWidth=${btn.clientWidth})`,
      );
    }
    if (btn.scrollHeight > btn.clientHeight + 1) {
      issues.push(
        `«${label}» recorta texto verticalmente (scrollHeight=${btn.scrollHeight} > clientHeight=${btn.clientHeight})`,
      );
    }
    if (btn.rect.left < m.mcb.left - 1 || btn.rect.right > m.mcb.right + 1) {
      issues.push(
        `«${label}» desborda .mcb ([${btn.rect.left.toFixed(1)}, ${btn.rect.right.toFixed(1)}] ` +
          `fuera de [${m.mcb.left.toFixed(1)}, ${m.mcb.right.toFixed(1)}])`,
      );
    }
    if (btn.rect.right > viewportWidth + 1) {
      issues.push(`«${label}» desborda el viewport (right=${btn.rect.right.toFixed(1)} > ${viewportWidth})`);
    }
  }

  if (m.docScrollWidth > viewportWidth + 1) {
    issues.push(`desborde horizontal de página (scrollWidth=${m.docScrollWidth} > ${viewportWidth})`);
  }

  expect(issues, contextLabel).toEqual([]);
}

test.use({ timezoneId: TZ });

test.describe('32.1(b) Botones de campaña en la misma fila a 360 px', () => {
  test('360×800 — «Rechazar campaña» y «Aprobar campaña» comparten fila, sin recortar ni desbordar y ≥ 44 px', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    const { getApproveCount } = await openPlannerWithDraftCampaign(page);

    await assertCampaignButtonsInSameRow(page, 360, '360×800 · botones de campaña');

    // Comprobación funcional: el botón «Aprobar campaña» sigue siendo pulsable sin solapes
    await page.getByRole('button', { name: 'Aprobar campaña' }).click();
    await expect.poll(() => getApproveCount()).toBe(1);
    await expect(page.getByRole('button', { name: 'Aprobar campaña' })).toHaveCount(0);
  });

  for (const vp of [
    { name: '375×812', width: 375, height: 812 },
    { name: '768×1024', width: 768, height: 1024 },
    { name: '1440×900', width: 1440, height: 900 },
  ] as const) {
    test(`${vp.name} — «Rechazar campaña» y «Aprobar campaña» siguen en la misma fila, sin recortar ni desbordar y ≥ 44 px`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openPlannerWithDraftCampaign(page);

      await assertCampaignButtonsInSameRow(page, vp.width, `${vp.name} · botones de campaña`);
    });
  }
});
