/**
 * E2E — Hallazgos de la verificación visual 23.5 (bloque 24.1).
 *
 * Pruebas adversariales desde `specs/`, `review.md` y el boceto aprobado
 * (`docs/diseno/referencias/interfaz-planner.html`):
 * (a) Semana a 1440 px con dos zonas horarias: la segunda hora con cambio de día
 *     se lee entera (sin recorte horizontal ni vertical ni desborde de columna).
 * (b) Stories a 375 px: cada día de la tira «Stories de la semana» ocupa una sola
 *     fila, con el día a la izquierda y el estado a la derecha.
 * (c) Detalle a 375 y 768 px con «Comentarios» abierto: «Pegar comentarios a mano»
 *     (y su alterno «Ver los comentarios de Instagram») miden ≥ 44 px de alto.
 * (d) Stories a 375 px: cada día de la tira se escribe en minúsculas como el boceto
 *     («lun 14», «mar 15», ...).
 * (e) Semana a 375, 768 y 1440 px abre con la primera etiqueta de hora visible entera
 *     (sin desplazamiento inicial que oculte «9:00»).
 * (g) Mes a 375 y 768 px: filas de pieza y «+N» miden ≥ 44 px de alto y portadas a
 *     375 px miden ≥ 44 px de ancho, sin recortar contenido ni desbordar.
 * (h) Editor a 375 px: el interruptor «Zonas seguras» y el control de zoom miden
 *     ≥ 44 px de alto.
 */

import { test, expect, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const BROWSER_TZ = 'Europe/Madrid';
const NOW_ISO = '2026-12-15T10:00:00+08:00';

const PORTRAIT_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';
const STORY_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="360" height="640"><rect width="360" height="640" fill="#2c3e50"/></svg>';

const POSTS = [
  // Jue 17 dic 03:00 KL = Mié 16 dic 20:00 Madrid (cambio de día)
  {
    id: 2401,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Aviso temprano desde el mercado central antes de abrir las puertas',
    media_url: 'https://example.com/p2401.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-17T03:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
  },
  // Vie 18 dic 19:00 KL = Vie 18 dic 12:00 Madrid (mismo día, control)
  {
    id: 2402,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Publicación publicada para revisar comentarios y respuestas sugeridas',
    media_url: 'https://example.com/p2402.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-18T19:00:00+08:00',
    created_at: '2026-12-18T19:00:00+08:00',
    is_ai_generated: false,
  },
];

// Publicaciones en horario habitual (sin madrugadas) para que la primera hora sea 9:00
const DAYTIME_POSTS = [
  {
    id: 2420,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Pieza de media mañana en horario habitual',
    media_url: 'https://example.com/p2420.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-16T11:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
  },
  {
    id: 2421,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Pieza de última hora para que la rejilla tenga desplazamiento vertical',
    media_url: 'https://example.com/p2421.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-18T23:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
  },
];

// Día con 7 piezas (19 dic) para comprobar altura de filas y «+4 más» y ancho de portada
const MANY_DAY_POSTS = Array.from({ length: 7 }, (_, i) => ({
  id: 2450 + i,
  user_id: 'u1',
  instagram_account_id: 1,
  content: `Pieza ${i + 1} del día cargado`,
  media_url: `https://example.com/p245${i}.jpg`,
  post_type: i % 2 === 0 ? 'IMAGE' : 'CAROUSEL_ALBUM',
  content_format: i % 2 === 0 ? 'post' : 'carousel',
  status: i === 0 ? 'published' : 'scheduled',
  scheduled_at: i === 0 ? null : `2026-12-19T${String(10 + i).padStart(2, '0')}:00:00+08:00`,
  publication_date: i === 0 ? '2026-12-19T09:00:00+08:00' : null,
  created_at: '2026-12-10T10:00:00+08:00',
  is_ai_generated: i === 2,
}));

// Secuencia de hoy con 1 foto pendiente para que la tira de mar 15 diga «Falta 1 foto»
const SEQUENCE = {
  id: 2410,
  user_id: 'u1',
  instagram_account_id: 1,
  content: 'El mercado de Satok abre antes del amanecer.',
  media_url: 'https://example.com/story-1.jpg',
  post_type: 'STORIES',
  content_format: 'story',
  status: 'draft',
  scheduled_at: null,
  created_at: '2026-12-15T08:00:00+08:00',
  content_structure: {
    topic: 'Mercado de Satok',
    frames: [
      {
        index: 1,
        role: 'hook',
        text: 'El mercado de Satok abre antes del amanecer.',
        sticker: 'none',
        media_type: 'image',
        rendered_url: 'https://example.com/story-1.jpg',
        state: 'pending',
      },
      {
        index: 2,
        role: 'cta',
        text: '¿Qué desayunas tú un domingo?',
        sticker: 'poll',
        sticker_payload: { question: 'Laksa / Kolo mee' },
        media_type: null,
        rendered_url: null,
        state: 'pending',
      },
    ],
  },
};

const STORIES_WEEK = [
  { date: '2026-12-14', label: 'lun 14', published: 2, scheduled: 0, missing: 0 },
  { date: '2026-12-15', label: 'mar 15', published: 0, scheduled: 0, missing: 1, is_today: true },
  { date: '2026-12-16', label: 'mié 16', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-17', label: 'jue 17', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-18', label: 'vie 18', published: 0, scheduled: 2, missing: 0 },
  { date: '2026-12-19', label: 'sáb 19', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-20', label: 'dom 20', published: 0, scheduled: 0, missing: 0 },
];

const EXPECTED_WEEK_ROWS = [
  { day: 'lun 14', status: '2 publicadas' },
  { day: 'mar 15', status: 'Falta 1 foto' },
  { day: 'mié 16', status: 'Sin secuencia' },
  { day: 'jue 17', status: 'Sin secuencia' },
  { day: 'vie 18', status: '2 programadas' },
  { day: 'sáb 19', status: 'Sin secuencia' },
  { day: 'dom 20', status: 'Sin secuencia' },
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

async function openPlanner(
  page: Page,
  posts: ReadonlyArray<
    Omit<(typeof POSTS)[number], 'scheduled_at' | 'publication_date'> & {
      scheduled_at: string | null;
      publication_date: string | null;
    }
  > = POSTS,
): Promise<void> {
  await freezeDateWithProxy(page, NOW_ISO);
  await page.addInitScript(() => localStorage.setItem('authToken', 'mock-jwt-token'));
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
    if (p === '/api/posts') return route.fulfill({ json: posts });
    if (/^\/api\/posts\/\d+$/.test(p)) {
      const id = Number(p.split('/').pop());
      const found = posts.find(item => item.id === id) ?? posts[0];
      return route.fulfill({
        json: {
          ...found,
          post_metrics: null,
          story_metrics: null,
          sequence_metrics: null,
        },
      });
    }
    if (/^\/api\/posts\/\d+\/thumbnail$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: PORTRAIT_SVG });
    }
    if (/^\/content\/comments\/\d+\/triage$/.test(p)) {
      return route.fulfill({
        json: {
          source: 'api',
          comments: [
            {
              id: 'c1',
              text: '¿Cuánto cuesta el menú degustación?',
              username: 'ana.viajera',
              label: 'question',
              suggested_reply: 'Te lo enviamos por mensaje privado.',
            },
          ],
        },
      });
    }
    if (p === '/api/stories') {
      return route.fulfill({
        json: { active: [], sequences: [SEQUENCE], week: STORIES_WEEK },
      });
    }
    if (p === '/api/agent/campaign') return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });
  await page.route('https://example.com/**', route => {
    const isStory = route.request().url().includes('story-');
    return route.fulfill({
      contentType: 'image/svg+xml',
      body: isStory ? STORY_SVG : PORTRAIT_SVG,
    });
  });

  await page.goto('/planner');
  await expect(page.getByRole('heading', { level: 1, name: 'Planner' })).toBeVisible();
}

async function readStoriesWeekStrip(page: Page) {
  await page.getByRole('tab', { name: 'Stories' }).click();
  const strip = page.getByRole('region', { name: 'Stories de la semana' });
  await expect(strip).toBeVisible();

  const rows = strip.locator('.sv-day');
  await expect(rows).toHaveCount(7);

  return rows.evaluateAll(elements =>
    elements.map(row => {
      const rowRect = row.getBoundingClientRect();
      const dayEl = row.querySelector('small');
      const dayRect = dayEl?.getBoundingClientRect();
      const dayText = (dayEl?.textContent ?? '').trim();

      const range = document.createRange();
      const textRects: DOMRect[] = [];
      let statusText = '';
      for (const node of Array.from(row.childNodes)) {
        if (node.nodeType === Node.TEXT_NODE && (node.textContent ?? '').trim().length > 0) {
          statusText += (node.textContent ?? '').trim();
          range.selectNodeContents(node);
          textRects.push(...Array.from(range.getClientRects()));
        }
      }
      const statusRect =
        textRects.length > 0
          ? {
              left: Math.min(...textRects.map(r => r.left)),
              right: Math.max(...textRects.map(r => r.right)),
              top: Math.min(...textRects.map(r => r.top)),
              bottom: Math.max(...textRects.map(r => r.bottom)),
            }
          : null;

      return {
        dayText,
        statusText,
        rowRight: rowRect.right,
        day: dayRect
          ? {
              left: dayRect.left,
              right: dayRect.right,
              top: dayRect.top,
              bottom: dayRect.bottom,
              height: dayRect.height,
              centerY: dayRect.top + dayRect.height / 2,
            }
          : null,
        status: statusRect
          ? {
              ...statusRect,
              height: statusRect.bottom - statusRect.top,
              centerY: statusRect.top + (statusRect.bottom - statusRect.top) / 2,
            }
          : null,
      };
    }),
  );
}

test.describe('Verificación visual 23.5 — hallazgos de bloque 24.1', () => {
  test.describe('Semana a 1440 px con dos zonas horarias', () => {
    test.use({ timezoneId: BROWSER_TZ });

    test('(a) la segunda hora con cambio de día («mié 20:00 Madrid») se lee entera sin recorte', async ({
      page,
    }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await openPlanner(page);

      await page.getByRole('button', { name: 'Semana', exact: true }).click();
      await expect(page.locator('.sl-calendar-wrap--week')).toBeVisible();

      const tzLabel = page.locator('.sl-calendar-wrap--week .sl-event-tz', {
        hasText: 'mié 20:00 Madrid',
      });
      await expect(tzLabel).toBeVisible();
      await tzLabel.scrollIntoViewIfNeeded();

      const measurements = await tzLabel.evaluate(el => {
        const text = (el.textContent ?? '').replace(/\s+/g, ' ').trim();
        const tzRect = el.getBoundingClientRect();
        const eventEl = el.closest('.rbc-event');
        const colEl = el.closest('.rbc-day-slot');
        const eventRect = eventEl?.getBoundingClientRect() ?? tzRect;
        const colRect = colEl?.getBoundingClientRect() ?? eventRect;
        return {
          text,
          scrollWidth: el.scrollWidth,
          clientWidth: el.clientWidth,
          scrollHeight: el.scrollHeight,
          clientHeight: el.clientHeight,
          tzRight: tzRect.right,
          tzBottom: tzRect.bottom,
          eventRight: eventRect.right,
          eventBottom: eventRect.bottom,
          colRight: colRect.right,
        };
      });

      expect(measurements.text).toBe('mié 20:00 Madrid');
      expect(
        measurements.scrollWidth,
        'la segunda hora se recorta horizontalmente (puntos suspensivos)',
      ).toBeLessThanOrEqual(measurements.clientWidth + 1);
      expect(
        measurements.scrollHeight,
        'la segunda hora se recorta verticalmente',
      ).toBeLessThanOrEqual(measurements.clientHeight + 1);
      expect(measurements.tzRight, 'la segunda hora se sale de la ficha').toBeLessThanOrEqual(
        measurements.eventRight + 1,
      );
      expect(
        measurements.tzBottom,
        'la segunda hora queda recortada por el alto de la ficha',
      ).toBeLessThanOrEqual(measurements.eventBottom + 1);
      expect(measurements.eventRight, 'la ficha invade la columna vecina').toBeLessThanOrEqual(
        measurements.colRight + 2,
      );

      // Comprobación adicional en la pieza de control del mismo día («12:00 Madrid»)
      const sameDayTz = page.locator('.sl-calendar-wrap--week .sl-event-tz', {
        hasText: '12:00 Madrid',
      });
      await expect(sameDayTz).toBeVisible();
      const sameDayMeasure = await sameDayTz.evaluate(el => ({
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
        scrollHeight: el.scrollHeight,
        clientHeight: el.clientHeight,
      }));
      expect(sameDayMeasure.scrollWidth).toBeLessThanOrEqual(sameDayMeasure.clientWidth + 1);
      expect(sameDayMeasure.scrollHeight).toBeLessThanOrEqual(sameDayMeasure.clientHeight + 1);
    });
  });

  test('(b) Stories a 375 px: cada día de la tira en una fila, día a la izquierda y estado a la derecha', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);

    const report = await readStoriesWeekStrip(page);

    for (let i = 0; i < EXPECTED_WEEK_ROWS.length; i += 1) {
      const expected = EXPECTED_WEEK_ROWS[i];
      const item = report[i];
      expect(item.statusText, `fila ${i}: estado del día`).toBe(expected.status);
      expect(item.day, `fila ${i}: debe tener etiqueta <small>`).not.toBeNull();
      expect(item.status, `fila ${i}: debe tener texto de estado`).not.toBeNull();

      if (item.day && item.status) {
        expect(
          Math.abs(item.day.centerY - item.status.centerY),
          `${item.dayText}: el día y el estado deben ir en la misma fila`,
        ).toBeLessThanOrEqual(6);
        expect(
          item.day.right,
          `${item.dayText}: el día debe quedar a la izquierda del estado sin solaparse`,
        ).toBeLessThanOrEqual(item.status.left + 1);
        expect(item.status.right, `${item.dayText}: el estado no debe desbordar la fila`).toBeLessThanOrEqual(
          item.rowRight + 1,
        );
        expect(item.day.height, `${item.dayText}: la etiqueta del día debe ocupar una línea`).toBeLessThanOrEqual(24);
        expect(item.status.height, `${item.dayText}: el estado debe ocupar una línea`).toBeLessThanOrEqual(24);
      }
    }

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, 'Stories a 375 px no debe tener desbordamiento horizontal').toBeLessThanOrEqual(1);
  });

  test('(d) Stories a 375 px: cada día de la tira se escribe como el boceto («lun 14»)', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);

    const report = await readStoriesWeekStrip(page);
    for (let i = 0; i < EXPECTED_WEEK_ROWS.length; i += 1) {
      expect(report[i].dayText, `fila ${i}: formato del día según boceto`).toBe(EXPECTED_WEEK_ROWS[i].day);
    }
  });

  for (const vp of [
    { name: '375×812', width: 375, height: 812 },
    { name: '768×1024', width: 768, height: 1024 },
  ]) {
    test(`(c) detalle a ${vp.name} con «Comentarios» abierto: «Pegar comentarios a mano» mide ≥ 44 px`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openPlanner(page);

      await page.getByRole('tab', { name: 'Piezas' }).click();
      await page.locator('.sl-post-card', { hasText: 'Publicación publicada para revisar comentarios' }).click();

      const dialog = page.getByRole('dialog', { name: 'Detalle de la pieza' });
      await expect(dialog).toBeVisible();

      const triage = dialog.getByTestId('comment-triage-panel');
      await expect(triage).toBeVisible();
      await triage.locator('summary').click();

      const manualBtn = triage.getByRole('button', { name: 'Pegar comentarios a mano' });
      await expect(manualBtn).toBeVisible();
      await manualBtn.scrollIntoViewIfNeeded();

      const dialogBox = await dialog.boundingBox();
      const manualBox = await manualBtn.boundingBox();
      expect(dialogBox).not.toBeNull();
      expect(manualBox).not.toBeNull();
      if (dialogBox && manualBox) {
        expect(
          manualBox.height,
          `«Pegar comentarios a mano» a ${vp.name} debe medir ≥ 44 px`,
        ).toBeGreaterThanOrEqual(44);
        expect(manualBox.x).toBeGreaterThanOrEqual(dialogBox.x - 1);
        expect(manualBox.x + manualBox.width).toBeLessThanOrEqual(dialogBox.x + dialogBox.width + 1);
      }

      // Al alternar, el enlace de vuelta también debe cumplir los 44 px táctiles
      await manualBtn.click();
      const backBtn = triage.getByRole('button', { name: 'Ver los comentarios de Instagram' });
      await expect(backBtn).toBeVisible();
      const backBox = await backBtn.boundingBox();
      expect(backBox).not.toBeNull();
      if (backBox) {
        expect(
          backBox.height,
          `«Ver los comentarios de Instagram» a ${vp.name} debe medir ≥ 44 px`,
        ).toBeGreaterThanOrEqual(44);
      }
    });
  }

  for (const vp of [
    { name: '375×812', width: 375, height: 812 },
    { name: '768×1024', width: 768, height: 1024 },
    { name: '1440×900', width: 1440, height: 900 },
  ]) {
    test(`(e) Semana a ${vp.name}: abre con la primera etiqueta de hora («9:00») visible entera`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openPlanner(page, DAYTIME_POSTS);

      await page.getByRole('button', { name: 'Semana', exact: true }).click();
      const weekWrap = page.locator('.sl-calendar-wrap--week');
      await expect(weekWrap).toBeVisible();
      await expect(weekWrap.locator('.rbc-time-gutter .rbc-label').first()).toBeVisible();

      const info = await weekWrap.evaluate(el => {
        const timeContent = el.querySelector('.rbc-time-content');
        const firstLabel = el.querySelector('.rbc-time-gutter .rbc-label');
        const contentRect = timeContent?.getBoundingClientRect() ?? null;
        const labelRect = firstLabel?.getBoundingClientRect() ?? null;
        return {
          scrollTop: timeContent ? timeContent.scrollTop : -1,
          labelText: (firstLabel?.textContent ?? '').trim(),
          contentTop: contentRect?.top ?? 0,
          labelTop: labelRect?.top ?? 0,
          labelBottom: labelRect?.bottom ?? 0,
          contentBottom: contentRect?.bottom ?? 0,
        };
      });

      expect(info.labelText, `primera hora esperada en Semana (${vp.name})`).toMatch(/^0?9:00$/);
      expect(info.scrollTop, `la rejilla de Semana (${vp.name}) debe abrir arriba del todo`).toBeLessThanOrEqual(1);
      expect(
        info.labelTop,
        `la primera etiqueta («${info.labelText}») en Semana (${vp.name}) no debe quedar cortada por arriba`,
      ).toBeGreaterThanOrEqual(info.contentTop - 1);
      expect(info.labelBottom).toBeLessThanOrEqual(info.contentBottom + 1);
    });
  }

  for (const vp of [
    { name: '375×812', width: 375, height: 812 },
    { name: '768×1024', width: 768, height: 1024 },
  ]) {
    test(`(g) Mes a ${vp.name}: filas y «+N» ≥ 44 px de alto y portadas a 375 px ≥ 44 px de ancho`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openPlanner(page, MANY_DAY_POSTS);

      const cover = page.getByTestId('mosaic-tile-2450');
      await expect(cover).toBeVisible();

      const lines = page.locator('.sl-mosaic-line');
      await expect(lines.first()).toBeVisible();

      const moreBtn = page.getByRole('button', { name: /\+4 más/i });
      await expect(moreBtn).toBeVisible();

      const report = await page.evaluate(width => {
        const lineIssues: string[] = [];
        const clipIssues: string[] = [];

        const covers = Array.from(document.querySelectorAll('.sl-mosaic-cover'));
        const coverWidths: number[] = [];
        for (const el of covers) {
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden') continue;
          const r = el.getBoundingClientRect();
          if (r.width === 0 || r.height === 0) continue;
          coverWidths.push(r.width);
          if (width <= 375 && r.width < 43.9) {
            lineIssues.push(`portada ${el.getAttribute('data-testid')}: width=${r.width.toFixed(1)} < 44`);
          }
        }

        const targets = Array.from(document.querySelectorAll('.sl-mosaic-line, .sl-mosaic-more'));
        for (const el of targets) {
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden') continue;
          const r = el.getBoundingClientRect();
          if (r.width === 0 || r.height === 0) continue;
          if (r.height < 43.9) {
            lineIssues.push(
              `${el.getAttribute('data-testid') || el.className}: height=${r.height.toFixed(1)} < 44`,
            );
          }
          const row = el.closest('.rbc-month-row');
          if (row) {
            const rr = row.getBoundingClientRect();
            if (r.bottom > rr.bottom + 1.5) {
              clipIssues.push(
                `${el.getAttribute('data-testid') || el.className}: bottom=${r.bottom.toFixed(1)} > row=${rr.bottom.toFixed(1)}`,
              );
            }
          }
        }

        return {
          coverWidths,
          lineIssues,
          clipIssues,
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        };
      }, vp.width);

      expect(report.lineIssues, `tamaños táctiles en Mes (${vp.name}): ${report.lineIssues.join('; ')}`).toEqual([]);
      expect(report.clipIssues, `recortes en fila de Mes (${vp.name}): ${report.clipIssues.join('; ')}`).toEqual([]);
      expect(report.overflow, `Mes (${vp.name}) sin desborde horizontal`).toBeLessThanOrEqual(1);
    });
  }

  test('(h) editor a 375 px: «Zonas seguras» y el control de zoom miden ≥ 44 px de alto', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);

    await page.getByRole('tab', { name: 'Piezas' }).click();
    await page.locator('.sl-post-card', { hasText: 'Publicación publicada para revisar comentarios' }).click();

    const dialog = page.getByRole('dialog', { name: 'Detalle de la pieza' });
    await expect(dialog).toBeVisible();
    await dialog.getByRole('button', { name: 'Editar pieza' }).click();

    const toggle = page.locator('.safe-zone-toggle');
    await expect(toggle).toBeVisible();
    await toggle.scrollIntoViewIfNeeded();
    const toggleBox = await toggle.boundingBox();
    expect(toggleBox).not.toBeNull();
    if (toggleBox) {
      expect(
        toggleBox.height,
        `«Zonas seguras» a 375×812 debe medir ≥ 44 px`,
      ).toBeGreaterThanOrEqual(44);
    }

    const zoom = page.locator('.media-safe-zone-preview__zoom');
    await expect(zoom).toBeVisible();
    await zoom.scrollIntoViewIfNeeded();
    const zoomBox = await zoom.boundingBox();
    expect(zoomBox).not.toBeNull();
    if (zoomBox) {
      expect(zoomBox.height, `control de zoom a 375×812 debe medir ≥ 44 px`).toBeGreaterThanOrEqual(44);
    }

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, 'Editor a 375 px no debe tener desbordamiento horizontal').toBeLessThanOrEqual(1);
  });
});
