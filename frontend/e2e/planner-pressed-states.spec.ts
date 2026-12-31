/**
 * E2E — Estado pulsado (:active) en botones del Planner y zona táctil de los
 * filtros de Feed a 375 px (bloque 18.1).
 *
 * Comprueba en Chromium con datos simulados (spec `planner-workspace` y
 * hallazgos de la cuarta pasada en `review.md`):
 * - A 375×812 y 1440×900, los botones del Planner (cabecera, selector de vista,
 *   pestañas, «Planificar semana», «Nueva pieza», botones de campaña, de
 *   Stories y del editor) cambian de aspecto en `:active` (backgroundColor,
 *   borderColor o transform distintos de reposo).
 * - A 375×812, los tres filtros de Feed (checkbox) tienen una zona táctil de
 *   ≥44 px de alto (la etiqueta entera cuenta).
 */

import { test, expect, type Locator, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-29T10:00:00+08:00';

const TILE_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';

const POSTS = [
  {
    id: 701,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Pieza programada para probar el editor',
    media_url: 'https://example.com/p701.jpg',
    post_type: 'post',
    content_format: 'post',
    status: 'scheduled',
    publication_date: null,
    scheduled_at: '2026-12-30T19:00:00+08:00',
    created_at: '2026-12-20T10:00:00+08:00',
    is_ai_generated: false,
  },
  {
    id: 702,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Publicación del feed',
    media_url: 'https://example.com/p702.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'published',
    publication_date: '2026-12-18T12:00:00+08:00',
    scheduled_at: null,
    created_at: '2026-12-18T12:00:00+08:00',
    is_ai_generated: false,
  },
];

const PENDING_CAMPAIGN = {
  id: 'camp-dec-pending',
  account_id: 1,
  month_date: '2026-12-01',
  strategy_mode: 'commercial_campaign',
  title: 'Diciembre en marcha',
  description: 'Cuatro semanas para revisar.',
  milestones: [],
  weekly_focus: {
    '1': 'Arranque',
    '2': 'Recorrido',
    '3': 'Detalles',
    '4': 'Cierre',
  },
  status: 'pending_approval',
  generated_by: 'hermes',
};

const SEQUENCES = [
  {
    id: 801,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Son las seis de la mañana y el mercado ya abre.',
    media_url: 'https://example.com/s801-1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    created_at: '2026-12-29T08:00:00+08:00',
    content_structure: {
      topic: 'el mercado de Satok',
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Son las seis de la mañana y el mercado ya abre.',
          sticker: null,
          media_type: 'image',
          rendered_url: 'https://example.com/s801-1.jpg',
          state: 'pending',
        },
        {
          index: 2,
          role: 'body',
          text: '¿Qué desayunas hoy?',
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
    id: 802,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Secuencia lista para programar.',
    media_url: 'https://example.com/s802-1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: '2026-12-30T20:00:00+08:00',
    created_at: '2026-12-28T08:00:00+08:00',
    content_structure: {
      topic: 'lista para programar',
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Primera pantalla lista.',
          sticker: null,
          media_type: 'image',
          rendered_url: 'https://example.com/s802-1.jpg',
          state: 'pending',
        },
        {
          index: 2,
          role: 'cta',
          text: 'Segunda pantalla lista.',
          sticker: null,
          media_type: 'image',
          rendered_url: 'https://example.com/s802-2.jpg',
          state: 'pending',
        },
      ],
    },
  },
];

interface ActiveStyleSnapshot {
  backgroundColor: string;
  borderTopColor: string;
  borderRightColor: string;
  borderBottomColor: string;
  borderLeftColor: string;
  transform: string;
}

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
            telegram_chat_id: '987654',
          },
        ],
      });
    }
    if (p === '/api/posts') return route.fulfill({ json: POSTS });
    if (/^\/api\/posts\/\d+\/thumbnail$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: TILE_SVG });
    }
    if (p === '/api/agent/campaign') return route.fulfill({ json: PENDING_CAMPAIGN });
    if (p === '/api/stories') {
      return route.fulfill({ json: { active: [], sequences: SEQUENCES, week: [] } });
    }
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
  await expect(page.getByRole('heading', { level: 1, name: 'Planner' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Nueva pieza' })).toBeVisible();
}

function sameVisualState(a: ActiveStyleSnapshot, b: ActiveStyleSnapshot): boolean {
  return (
    a.backgroundColor === b.backgroundColor &&
    a.borderTopColor === b.borderTopColor &&
    a.borderRightColor === b.borderRightColor &&
    a.borderBottomColor === b.borderBottomColor &&
    a.borderLeftColor === b.borderLeftColor &&
    a.transform === b.transform
  );
}

async function checkPressedChange(page: Page, locator: Locator, label: string): Promise<string | null> {
  await expect(locator, `Botón ausente: ${label}`).toBeVisible();
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  if (!box || box.width === 0 || box.height === 0) {
    return `${label}: sin caja visible`;
  }

  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  // Capturar el estado bajo el puntero (:hover) antes de pulsar para aislar el efecto real de :active.
  await page.mouse.move(cx, cy);
  const rest = await locator.evaluate(async el => {
    await new Promise(r => setTimeout(r, 200));
    await Promise.all(el.getAnimations().map(a => a.finished.catch(() => undefined)));
    const s = getComputedStyle(el);
    return {
      backgroundColor: s.backgroundColor,
      borderTopColor: s.borderTopColor,
      borderRightColor: s.borderRightColor,
      borderBottomColor: s.borderBottomColor,
      borderLeftColor: s.borderLeftColor,
      transform: s.transform,
    };
  });

  await page.mouse.down();

  const activeInfo = await locator.evaluate(async el => {
    await new Promise(r => setTimeout(r, 200));
    await Promise.all(el.getAnimations().map(a => a.finished.catch(() => undefined)));
    const s = getComputedStyle(el);
    return {
      isActive: el.matches(':active'),
      style: {
        backgroundColor: s.backgroundColor,
        borderTopColor: s.borderTopColor,
        borderRightColor: s.borderRightColor,
        borderBottomColor: s.borderBottomColor,
        borderLeftColor: s.borderLeftColor,
        transform: s.transform,
      },
    };
  });

  // Evitar disparar navegación, envíos o cierre de modales al soltar.
  await locator.evaluate(el => {
    el.addEventListener(
      'click',
      e => {
        e.preventDefault();
        e.stopImmediatePropagation();
      },
      { capture: true, once: true },
    );
  });
  await page.mouse.up();
  await page.mouse.move(1, 1);

  if (!activeInfo.isActive) {
    return `${label}: el botón no entró en :active (puede estar tapado)`;
  }
  if (sameVisualState(rest, activeInfo.style)) {
    return `${label}: sin cambio en :active (bg=${rest.backgroundColor}, border=${rest.borderTopColor}, transform=${rest.transform})`;
  }
  return null;
}

test.describe('Planner — estado pulsado (:active) y filtros táctiles de Feed', () => {
  for (const vp of [
    { name: '375×812', width: 375, height: 812, mobile: true },
    { name: '1440×900', width: 1440, height: 900, mobile: false },
  ]) {
    test(`${vp.name}: los botones del Planner cambian fondo, borde o transform en :active`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openPlanner(page);

      const issues: string[] = [];

      // Cabecera, pestañas y acciones principales.
      const headerButtons: Array<[string, Locator]> = [
        ['Pestaña Calendario', page.getByRole('tab', { name: 'Calendario' })],
        ['Pestaña Feed', page.getByRole('tab', { name: 'Feed' })],
        ['Pestaña Stories', page.getByRole('tab', { name: 'Stories' })],
        ['Pestaña Piezas', page.getByRole('tab', { name: 'Piezas' })],
        ['Planificar semana', page.getByRole('button', { name: 'Planificar semana' })],
        ['Nueva pieza', page.getByRole('button', { name: 'Nueva pieza' })],
      ];
      for (const [label, loc] of headerButtons) {
        const err = await checkPressedChange(page, loc, label);
        if (err) issues.push(err);
      }

      // Barra de mes y selector de vista.
      const navButtons: Array<[string, Locator]> = [
        ['Mes anterior', page.getByRole('button', { name: 'Anterior' })],
        ['Hoy', page.getByRole('button', { name: 'Hoy', exact: true })],
        ['Mes siguiente', page.getByRole('button', { name: 'Siguiente' })],
        ['Vista Mes', page.getByRole('button', { name: 'Mes', exact: true })],
        ['Vista Semana', page.getByRole('button', { name: 'Semana', exact: true })],
        ['Vista Día', page.getByRole('button', { name: 'Día', exact: true })],
        ['Vista Agenda', page.getByRole('button', { name: 'Agenda', exact: true })],
      ];
      for (const [label, loc] of navButtons) {
        const err = await checkPressedChange(page, loc, label);
        if (err) issues.push(err);
      }

      // Botones de campaña (AD-21: a la vista en todos los anchos).
      for (const [label, loc] of [
        ['Rechazar campaña', page.getByRole('button', { name: 'Rechazar campaña' })],
        ['Aprobar campaña', page.getByRole('button', { name: 'Aprobar campaña' })],
      ] as Array<[string, Locator]>) {
        const err = await checkPressedChange(page, loc, label);
        if (err) issues.push(err);
      }

      // Botones de Stories.
      await page.getByRole('tab', { name: 'Stories' }).click();
      await expect(page.getByRole('button', { name: 'Cambiar tema' })).toBeVisible();
      for (const [label, loc] of [
        ['Stories: Cambiar tema', page.getByRole('button', { name: 'Cambiar tema' })],
        ['Stories: Regenerar secuencia', page.getByRole('button', { name: 'Regenerar secuencia' })],
        ['Stories: Elegir de Drive', page.getByRole('button', { name: 'Elegir de Drive' })],
        ['Stories: Subir del dispositivo', page.getByRole('button', { name: 'Subir del dispositivo' })],
        ['Stories: Cambiar texto', page.getByRole('button', { name: 'Cambiar texto' }).first()],
      ] as Array<[string, Locator]>) {
        const err = await checkPressedChange(page, loc, label);
        if (err) issues.push(err);
      }

      // Abrir una secuencia completa (802) para probar «Programar secuencia» habilitado.
      await page.locator('details.sv-others summary').click();
      await page.locator('details.sv-others').getByRole('button', { name: 'Abrir' }).click();
      const scheduleBtn = page.getByRole('button', { name: 'Programar secuencia' });
      await expect(scheduleBtn).toBeEnabled();
      const scheduleErr = await checkPressedChange(page, scheduleBtn, 'Stories: Programar secuencia');
      if (scheduleErr) issues.push(scheduleErr);

      // Botones del editor (abierto desde Piezas → detalle → Editar).
      await page.getByRole('tab', { name: 'Piezas' }).click();
      const postCard = page.locator('button.sl-post-card').filter({ hasText: 'Pieza programada para probar el editor' });
      await expect(postCard).toBeVisible();
      await postCard.click();
      await expect(page.getByRole('button', { name: 'Editar' })).toBeVisible();
      await page.getByRole('button', { name: 'Editar' }).click();
      await expect(page.getByRole('button', { name: 'Guardar cambios' })).toBeVisible();

      for (const [label, loc] of [
        ['Editor: Cancelar', page.getByRole('button', { name: 'Cancelar', exact: true })],
        ['Editor: Guardar cambios', page.getByRole('button', { name: 'Guardar cambios', exact: true })],
      ] as Array<[string, Locator]>) {
        const err = await checkPressedChange(page, loc, label);
        if (err) issues.push(err);
      }

      expect(issues).toEqual([]);
    });
  }

  test('375×812: los tres filtros de Feed (checkbox) tienen zona táctil ≥44 px de alto', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);

    await page.getByRole('tab', { name: 'Feed' }).click();
    const labels = page.locator('.fv-side label');
    await expect(labels).toHaveCount(3);

    const expectedNames = ['Programadas', 'Propuesta por revisar', 'Borradores con fecha'];
    const issues: string[] = [];

    for (let i = 0; i < expectedNames.length; i++) {
      const label = labels.nth(i);
      const info = await label.evaluate(el => {
        const rect = el.getBoundingClientRect();
        const input = el.querySelector('input[type="checkbox"]');
        return {
          text: (el.textContent ?? '').replace(/\s+/g, ' ').trim(),
          height: rect.height,
          width: rect.width,
          hasCheckbox: Boolean(input),
        };
      });
      if (!info.hasCheckbox) {
        issues.push(`Filtro ${i + 1} («${info.text}»): no contiene un checkbox`);
      }
      if (info.height < 44) {
        issues.push(`Filtro «${info.text}»: alto de etiqueta ${info.height.toFixed(1)} px (< 44 px)`);
      }
    }

    expect(issues).toEqual([]);
  });
});
