/**
 * E2E — Hallazgos de /opsx-verify (bloque 26.1, tercera pasada).
 *
 * Pruebas adversariales desde `specs/planner-workspace/spec.md`,
 * `specs/calendar-image-previews/spec.md`, `design.md` y `docs/diseno/guia.md`:
 * (a) W1 («Semana, Día y Agenda»): en Semana a 375, 768 y 1440 px, con dos piezas
 *     a la misma hora y con 1 h de diferencia, con las dos zonas distintas, ninguna
 *     tapa el texto ni la segunda hora de otra, y la segunda hora no se parte dentro
 *     de una palabra.
 * (b) W2 («Móvil», «Tableta»): a 375 y 768 px miden ≥ 44 px los botones del selector
 *     de Drive (vacío, sin conectar, con error), los de la hoja de estilo,
 *     «Otras secuencias», «Billy pide…» y quitar colaborador.
 * (c) W3 (`design.md`, «Cargando»): los huecos de carga del selector de Drive tienen
 *     alto > 0 en los tres anchos (375, 768 y 1440 px).
 * (d) A 1440 px la hoja de estilo queda centrada en la zona libre del menú lateral.
 * (e) A 375 px la X del detalle de una secuencia a medias queda en la primera fila de
 *     la cabecera.
 * (f) El detalle de una Story publicada no tiene dos líneas divisorias seguidas sin
 *     contenido entre ellas.
 */

import { test, expect, type Locator, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const BROWSER_TZ = 'Europe/Madrid';
const NOW_ISO = '2026-12-15T10:00:00+08:00';

const PORTRAIT_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';
const STORY_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="360" height="640"><rect width="360" height="640" fill="#2c3e50"/></svg>';

const WEEK_POSTS = [
  // Dos piezas a la misma hora (mié 16 dic 19:00 KL = mié 16 dic 12:00 Madrid)
  {
    id: 2601,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Café de especialidad en el mercado central',
    media_url: 'https://example.com/p2601.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-16T19:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
  },
  {
    id: 2602,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Pan recién horneado de masa madre',
    media_url: 'https://example.com/p2602.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-16T19:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:05:00+08:00',
    is_ai_generated: false,
  },
  // Dos piezas con 1 h de diferencia y cambio de día (jue 17 dic 03:00 y 04:00 KL = mié 20:00 y 21:00 Madrid)
  {
    id: 2603,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Aviso temprano antes de abrir las puertas',
    media_url: 'https://example.com/p2603.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-17T03:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:10:00+08:00',
    is_ai_generated: false,
  },
  {
    id: 2604,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Resumen de primera hora con equipo',
    media_url: 'https://example.com/p2604.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-17T04:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:15:00+08:00',
    is_ai_generated: false,
  },
];

const GENERAL_POSTS = [
  // Borrador con colaborador para comprobar «Quitar <colaborador>» en el editor
  {
    id: 2610,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Publicación colaborativa de prueba',
    media_url: 'https://example.com/p2610.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'draft',
    scheduled_at: '2026-12-16T19:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
    collaborators: ['amigo.viajero'],
  },
  // Secuencia a medias (failed con 2 de 4 publicadas) para comprobar la X en primera fila a 375 px
  {
    id: 2611,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Secuencia a medias de cuatro pantallas',
    media_url: 'https://example.com/story-1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'failed',
    scheduled_at: '2026-12-17T18:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-14T08:00:00+08:00',
    is_ai_generated: false,
    content_structure: {
      topic: 'Secuencia a medias',
      delivery: 'instagram',
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Primera pantalla publicada',
          sticker: 'none',
          media_type: 'image',
          rendered_url: 'https://example.com/story-1.jpg',
          state: 'published',
        },
        {
          index: 2,
          role: 'body',
          text: 'Segunda pantalla publicada',
          sticker: 'none',
          media_type: 'image',
          rendered_url: 'https://example.com/story-2.jpg',
          state: 'published',
        },
        {
          index: 3,
          role: 'body',
          text: 'Tercera pantalla pendiente',
          sticker: 'none',
          media_type: 'image',
          rendered_url: 'https://example.com/story-3.jpg',
          state: 'pending',
        },
        {
          index: 4,
          role: 'cta',
          text: 'Cuarta pantalla pendiente',
          sticker: 'none',
          media_type: 'image',
          rendered_url: 'https://example.com/story-4.jpg',
          state: 'pending',
        },
      ],
    },
  },
  // Story publicada individual (sin AI ni colaboradores, con dos zonas horarias) para comprobar divisores
  {
    id: 2612,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Story publicada del atardecer en el río',
    media_url: 'https://example.com/story-live.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-14T19:00:00+08:00',
    created_at: '2026-12-14T19:00:00+08:00',
    is_ai_generated: false,
    story_metrics: {
      views: 420,
      reach: 380,
      likes: 18,
      replies: 4,
      link_clicks: 0,
      story_navigation: { tap_forward: 210, tap_back: 12, tap_exit: 19, swipe_forward: 9 },
    },
  },
];

const CAMPAIGN_WITH_SHOTS = {
  id: 'camp-dec-26',
  account_id: 1,
  month_date: '2026-12-01',
  theme_title: 'Diciembre en Kuching',
  narrative_arc: 'Cerrar el año enseñando lo que ocurre entre bastidores.',
  strategy_mode: 'personal_storyline',
  status: 'approved',
  weekly_focus: {
    week_1: '[Story] Arrancar diciembre con cercanía',
    week_2: '[Learning] Mostrar el oficio diario',
    week_3: '[Proof] Enseñar resultados reales',
    week_4: '[Reflection] Despedir el año con calma',
  },
  shot_list: {
    '2': [
      { format: 'photo', brief: '3 fotos de platos recién salidos de cocina' },
    ],
  },
};

const SEQUENCES = [
  {
    id: 2620,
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
      delivery: 'instagram',
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'El mercado de Satok abre antes del amanecer. Dos puestos con café recién hecho.',
          sticker: 'none',
          media_type: 'image',
          source_path: 'stories/2620/1_src.jpg',
          source_url: 'https://example.com/story-1.jpg',
          rendered_url: 'https://example.com/story-1.jpg',
          layout: 'auto',
          applied_layout: 'title',
          state: 'pending',
        },
        {
          index: 2,
          role: 'cta',
          text: '¿Qué desayunas tú un domingo?',
          sticker: 'none',
          media_type: null,
          rendered_url: null,
          state: 'pending',
        },
      ],
    },
  },
  {
    id: 2621,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Otra secuencia guardada',
    media_url: null,
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    created_at: '2026-12-13T08:00:00+08:00',
    content_structure: {
      topic: 'Paseo por el río',
      delivery: 'instagram',
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Atardecer desde el muelle',
          sticker: 'none',
          media_type: null,
          rendered_url: null,
          state: 'pending',
        },
        {
          index: 2,
          role: 'cta',
          text: 'Cuéntame tu rincón favorito',
          sticker: 'none',
          media_type: null,
          rendered_url: null,
          state: 'pending',
        },
      ],
    },
  },
];

type DriveMode = 'empty' | 'disconnected' | 'error' | 'pending' | 'ok';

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

interface SetupOptions {
  posts?: Array<Record<string, unknown>>;
  campaign?: Record<string, unknown> | null;
  driveMode?: DriveMode;
}

async function openPlanner(page: Page, opts: SetupOptions = {}): Promise<void> {
  const posts: Array<Record<string, unknown>> = opts.posts ?? GENERAL_POSTS;
  const campaign = opts.campaign ?? null;
  const driveMode = opts.driveMode ?? 'empty';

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
      return route.fulfill({ json: posts });
    }
    if (/^\/api\/posts\/\d+$/.test(p)) {
      const id = Number(p.split('/').pop());
      const found = posts.find(item => item.id === id) ?? posts[0];
      return route.fulfill({
        json: {
          ...found,
          post_metrics: found.post_metrics ?? null,
          story_metrics: found.story_metrics ?? null,
          sequence_metrics: found.sequence_metrics ?? null,
        },
      });
    }
    if (/^\/api\/posts\/\d+\/thumbnail$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: PORTRAIT_SVG });
    }
    if (/^\/content\/comments\/\d+\/triage$/.test(p)) {
      return route.fulfill({ json: { source: 'api', comments: [] } });
    }
    if (p === '/api/stories') {
      return route.fulfill({
        json: {
          active: [],
          sequences: SEQUENCES,
          week: [
            { date: '2026-12-14', label: 'lun 14', published: 1, scheduled: 0, missing: 0 },
            { date: '2026-12-15', label: 'mar 15', published: 0, scheduled: 0, missing: 1, is_today: true },
            { date: '2026-12-16', label: 'mié 16', published: 0, scheduled: 0, missing: 0 },
            { date: '2026-12-17', label: 'jue 17', published: 0, scheduled: 0, missing: 0 },
            { date: '2026-12-18', label: 'vie 18', published: 0, scheduled: 0, missing: 0 },
            { date: '2026-12-19', label: 'sáb 19', published: 0, scheduled: 0, missing: 0 },
            { date: '2026-12-20', label: 'dom 20', published: 0, scheduled: 0, missing: 0 },
          ],
        },
      });
    }
    if (p === '/api/drive/images') {
      if (driveMode === 'pending') {
        await new Promise(() => {});
        return;
      }
      if (driveMode === 'disconnected') {
        return route.fulfill({ status: 401, json: { detail: 'Drive no conectado. Reconecta en Ajustes.' } });
      }
      if (driveMode === 'error') {
        return route.fulfill({ status: 500, json: { detail: 'Fallo al leer Drive' } });
      }
      if (driveMode === 'empty') {
        return route.fulfill({ json: [] });
      }
      return route.fulfill({
        json: [
          { id: 'drv-f1', name: 'foto-1.jpg', mime_type: 'image/jpeg' },
        ],
      });
    }
    if (p === '/api/agent/campaign') {
      if (campaign) return route.fulfill({ json: campaign });
      return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
    }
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

async function expectTouchHeight(locator: Locator, label: string): Promise<void> {
  await expect(locator, `${label} debe ser visible`).toBeVisible();
  const box = await locator.boundingBox();
  expect(box, `${label} debe tener dimensiones`).not.toBeNull();
  expect(
    box!.height,
    `${label}: alto medido ${box!.height.toFixed(1)} px < 44 px`,
  ).toBeGreaterThanOrEqual(44);
}

test.describe('Hallazgos de /opsx-verify — bloque 26.1', () => {
  test.use({ timezoneId: BROWSER_TZ });

  // ── (a) W1: Semana con piezas simultáneas y con 1 h de diferencia ─────────
  for (const width of [375, 768, 1440]) {
    test(`(a) W1 Semana a ${width} px: sin solapar texto ni segunda hora y sin partir palabras`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });
      await openPlanner(page, { posts: WEEK_POSTS });

      await page.getByRole('button', { name: 'Semana', exact: true }).click();
      await expect(page.locator('.sl-calendar-wrap--week')).toBeVisible();

      const events = page.locator('.sl-calendar-wrap--week .rbc-event');
      await expect(events).toHaveCount(4);

      const report = await events.evaluateAll(eventEls => {
        type Rect = { left: number; right: number; top: number; bottom: number; width: number; height: number };
        const toRect = (r: DOMRect): Rect => ({
          left: r.left,
          right: r.right,
          top: r.top,
          bottom: r.bottom,
          width: r.width,
          height: r.height,
        });
        const overlaps = (a: Rect, b: Rect): boolean => {
          const x = Math.min(a.right, b.right) - Math.max(a.left, b.left);
          const y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
          return x > 1 && y > 1;
        };

        const items = eventEls.map((el, idx) => {
          const tzEl = el.querySelector<HTMLElement>('.sl-event-tz');
          const titleEl = el.querySelector<HTMLElement>('.sl-event-title');
          const eventRect = toRect(el.getBoundingClientRect());
          const tzRect = tzEl ? toRect(tzEl.getBoundingClientRect()) : null;
          const titleRect = titleEl ? toRect(titleEl.getBoundingClientRect()) : null;

          // Comprobar si alguna palabra de la segunda hora se parte en varias líneas
          const brokenWords: string[] = [];
          if (tzEl) {
            const walker = document.createTreeWalker(tzEl, NodeFilter.SHOW_TEXT);
            let node: Text | null;
            while ((node = walker.nextNode() as Text | null)) {
              const raw = node.data;
              const wordRe = /\S+/g;
              let match: RegExpExecArray | null;
              while ((match = wordRe.exec(raw)) !== null) {
                const range = document.createRange();
                range.setStart(node, match.index);
                range.setEnd(node, match.index + match[0].length);
                const rects = Array.from(range.getClientRects()).filter(r => r.width > 0 && r.height > 0);
                // Distintas líneas si hay rects cuya diferencia vertical supera 2 px
                const lines = new Set(rects.map(r => Math.round(r.top / 4)));
                if (lines.size > 1) {
                  brokenWords.push(match[0]);
                }
              }
            }
          }

          return {
            idx,
            title: (titleEl?.textContent ?? '').trim(),
            tzText: (tzEl?.textContent ?? '').replace(/\s+/g, ' ').trim(),
            eventRect,
            titleRect,
            tzRect,
            tzOverflowX: tzEl ? tzEl.scrollWidth - tzEl.clientWidth : 0,
            tzOverflowY: tzEl ? tzEl.scrollHeight - tzEl.clientHeight : 0,
            brokenWords,
          };
        });

        const overlapErrors: string[] = [];
        for (let i = 0; i < items.length; i++) {
          for (let j = 0; j < items.length; j++) {
            if (i === j) continue;
            const other = items[j];
            const target = items[i];
            if (target.titleRect && overlaps(other.eventRect, target.titleRect)) {
              overlapErrors.push(
                `Evento ${j} ("${other.title}") tapa el texto de evento ${i} ("${target.title}")`,
              );
            }
            if (target.tzRect && overlaps(other.eventRect, target.tzRect)) {
              overlapErrors.push(
                `Evento ${j} ("${other.title}") tapa la segunda hora de evento ${i} ("${target.tzText}")`,
              );
            }
          }
        }

        return { items, overlapErrors };
      });

      for (const item of report.items) {
        expect(item.titleRect, `Evento ${item.idx} debe tener texto visible`).not.toBeNull();
        expect(item.titleRect!.width, `Evento ${item.idx} texto con ancho > 0`).toBeGreaterThan(0);
        expect(item.titleRect!.height, `Evento ${item.idx} texto con alto > 0`).toBeGreaterThan(0);

        expect(item.tzRect, `Evento ${item.idx} debe mostrar la segunda hora`).not.toBeNull();
        expect(item.tzText, `Evento ${item.idx} segunda hora con Madrid`).toContain('Madrid');
        expect(item.tzRect!.width, `Evento ${item.idx} segunda hora con ancho > 0`).toBeGreaterThan(0);
        expect(item.tzRect!.height, `Evento ${item.idx} segunda hora con alto > 0`).toBeGreaterThan(0);
        expect(
          item.tzOverflowX,
          `Evento ${item.idx} ("${item.tzText}") recortado horizontalmente (${item.tzOverflowX}px)`,
        ).toBeLessThanOrEqual(1);
        expect(
          item.tzOverflowY,
          `Evento ${item.idx} ("${item.tzText}") recortado verticalmente (${item.tzOverflowY}px)`,
        ).toBeLessThanOrEqual(1);
        expect(
          item.brokenWords,
          `Evento ${item.idx} ("${item.tzText}") parte palabras: ${item.brokenWords.join(', ')}`,
        ).toEqual([]);
      }

      expect(report.overlapErrors, `Solapes en Semana a ${width} px`).toEqual([]);
    });
  }

  // ── (b) W2: Controles ≥ 44 px a 375 y 768 px ──────────────────────────────
  for (const width of [375, 768]) {
    test(`(b) W2 a ${width} px: botones del selector de Drive (vacío, sin conectar, error) miden ≥ 44 px`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });

      // 1. Drive vacío
      await openPlanner(page, { driveMode: 'empty' });
      await page.getByRole('tab', { name: 'Stories' }).click();
      await page.getByRole('button', { name: 'Elegir de Drive' }).click();
      let dialog = page.getByRole('dialog');
      await expect(dialog).toBeVisible();
      await expectTouchHeight(
        dialog.getByRole('button', { name: 'Subir del dispositivo' }),
        `Drive vacío — Subir del dispositivo (${width} px)`,
      );

      // 2. Drive sin conectar
      await openPlanner(page, { driveMode: 'disconnected' });
      await page.getByRole('tab', { name: 'Stories' }).click();
      await page.getByRole('button', { name: 'Elegir de Drive' }).click();
      dialog = page.getByRole('dialog');
      await expect(dialog).toBeVisible();
      await expectTouchHeight(
        dialog.getByRole('button', { name: 'Subir del dispositivo' }),
        `Drive sin conectar — Subir del dispositivo (${width} px)`,
      );
      await expectTouchHeight(
        dialog.getByRole('link', { name: 'Conectar Drive' }),
        `Drive sin conectar — Conectar Drive (${width} px)`,
      );

      // 3. Drive con error
      await openPlanner(page, { driveMode: 'error' });
      await page.getByRole('tab', { name: 'Stories' }).click();
      await page.getByRole('button', { name: 'Elegir de Drive' }).click();
      dialog = page.getByRole('dialog');
      await expect(dialog).toBeVisible();
      await expectTouchHeight(
        dialog.getByRole('button', { name: 'Volver a cargar' }),
        `Drive con error — Volver a cargar (${width} px)`,
      );
    });

    test(`(b) W2 a ${width} px: hoja de estilo, «Otras secuencias», «Billy pide…» y quitar colaborador miden ≥ 44 px`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });
      await openPlanner(page, { posts: GENERAL_POSTS, campaign: CAMPAIGN_WITH_SHOTS });

      // 1. «Billy pide…» en el bloque de campaña
      const billySummary = page.locator('summary', { hasText: /Billy pide/i });
      await expectTouchHeight(billySummary, `Campaña — «Billy pide…» (${width} px)`);

      // 2. Quitar colaborador en el editor de una pieza
      await page.getByRole('tab', { name: 'Piezas' }).click();
      await page.getByRole('button', { name: /Publicación colaborativa de prueba/i }).click();
      const detailDialog = page.locator('.pdm-dialog, [role="dialog"]').first();
      await expect(detailDialog).toBeVisible();
      await detailDialog.getByRole('button', { name: 'Editar pieza' }).click();
      const removeCollabBtn = page.getByRole('button', { name: 'Quitar amigo.viajero' });
      await expectTouchHeight(removeCollabBtn, `Editor — Quitar colaborador (${width} px)`);

      // Cerrar el editor para ir a Stories
      await page.getByRole('button', { name: 'Cerrar', exact: true }).first().click();

      // 3. Stories: hoja de estilo y «Otras secuencias»
      await page.getByRole('tab', { name: 'Stories' }).click();

      const styleBtn = page.getByRole('button', { name: /Estilo de la Story 1/i });
      await expect(styleBtn).toBeVisible();
      await styleBtn.click();
      const styleSheet = page.locator('dialog.sse-sheet');
      await expect(styleSheet).toBeVisible();
      await expectTouchHeight(
        styleSheet.getByRole('button', { name: 'Cancelar' }),
        `Hoja de estilo — Cancelar (${width} px)`,
      );
      await expectTouchHeight(
        styleSheet.getByRole('button', { name: 'Usar este estilo' }),
        `Hoja de estilo — Usar este estilo (${width} px)`,
      );
      await styleSheet.getByRole('button', { name: 'Cancelar' }).click();

      // «Otras secuencias»
      const othersSummary = page.locator('summary', { hasText: /Otras secuencias/i });
      await expectTouchHeight(othersSummary, `Stories — «Otras secuencias» (${width} px)`);
      await othersSummary.click();
      const othersDetails = page.locator('details.sv-others');
      await expectTouchHeight(
        othersDetails.getByRole('button', { name: 'Abrir' }),
        `Otras secuencias — Abrir (${width} px)`,
      );
      await expectTouchHeight(
        othersDetails.getByRole('button', { name: 'Eliminar' }),
        `Otras secuencias — Eliminar (${width} px)`,
      );
      await othersDetails.getByRole('button', { name: 'Eliminar' }).click();
      await expectTouchHeight(
        othersDetails.getByRole('button', { name: 'Conservar' }),
        `Otras secuencias — Conservar (${width} px)`,
      );
      await expectTouchHeight(
        othersDetails.getByRole('button', { name: 'Eliminar secuencia' }),
        `Otras secuencias — Eliminar secuencia (${width} px)`,
      );
    });
  }

  // ── (c) W3: Huecos de carga del selector de Drive con alto > 0 ────────────
  for (const width of [375, 768, 1440]) {
    test(`(c) W3 a ${width} px: los huecos de carga del selector de Drive tienen alto > 0`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });
      await openPlanner(page, { driveMode: 'pending' });

      await page.getByRole('tab', { name: 'Stories' }).click();
      await page.getByRole('button', { name: 'Elegir de Drive' }).click();

      const dialog = page.getByRole('dialog');
      await expect(dialog).toBeVisible();
      await expect(dialog.getByRole('status')).toContainText(/Cargando tus archivos de Drive/i);

      const placeholders = dialog.getByTestId('photo-placeholder');
      const count = await placeholders.count();
      expect(count, 'Debe haber huecos de carga en el selector de Drive').toBeGreaterThan(0);

      for (let i = 0; i < count; i++) {
        const box = await placeholders.nth(i).boundingBox();
        expect(box, `Hueco ${i} debe tener dimensiones`).not.toBeNull();
        expect(
          box!.height,
          `Hueco ${i} a ${width} px tiene alto ${box!.height.toFixed(1)} px (debe ser > 0)`,
        ).toBeGreaterThan(0);
      }
    });
  }

  // ── (d) A 1440 px la hoja de estilo queda centrada en la zona libre ───────
  test('(d) a 1440 px la hoja de estilo queda centrada en la zona libre del menú lateral', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openPlanner(page);

    const sidebar = page.locator('aside, .sidebar').first();
    await expect(sidebar).toBeVisible();
    const sidebarBox = await sidebar.boundingBox();
    expect(sidebarBox).not.toBeNull();
    const sidebarRight = sidebarBox!.x + sidebarBox!.width;
    expect(sidebarRight).toBeGreaterThan(100);

    await page.getByRole('tab', { name: 'Stories' }).click();
    await page.getByRole('button', { name: /Estilo de la Story 1/i }).click();

    const styleSheet = page.locator('dialog.sse-sheet');
    await expect(styleSheet).toBeVisible();
    const box = await styleSheet.boundingBox();
    expect(box).not.toBeNull();

    expect(
      box!.x,
      `La hoja de estilo (${box!.x.toFixed(1)}) invade el menú lateral (${sidebarRight.toFixed(1)})`,
    ).toBeGreaterThanOrEqual(sidebarRight - 1);
    expect(
      box!.x + box!.width,
      `La hoja de estilo (${(box!.x + box!.width).toFixed(1)}) desborda 1440 px`,
    ).toBeLessThanOrEqual(1441);

    const freeCenter = sidebarRight + (1440 - sidebarRight) / 2;
    const sheetCenter = box!.x + box!.width / 2;
    expect(
      Math.abs(sheetCenter - freeCenter),
      `Centro de la hoja de estilo (${sheetCenter.toFixed(1)}) frente al centro de la zona libre (${freeCenter.toFixed(1)})`,
    ).toBeLessThanOrEqual(8);
  });

  // ── (e) A 375 px la X del detalle de una secuencia a medias en primera fila ─
  test('(e) a 375 px la X del detalle de una secuencia a medias queda en la primera fila de la cabecera', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page, { posts: GENERAL_POSTS });

    await page.getByRole('tab', { name: 'Piezas' }).click();
    await page.getByRole('button', { name: /Secuencia a medias de cuatro pantallas/i }).click();

    const dialog = page.locator('.pdm-dialog, [role="dialog"]').first();
    await expect(dialog).toBeVisible();

    const header = dialog.locator('.pdm-topbar-row');
    const firstChip = header.locator('.pdm-chip').first();
    const closeBtn = header.getByRole('button', { name: 'Cerrar' });

    await expect(firstChip).toBeVisible();
    await expect(closeBtn).toBeVisible();

    const headerBox = await header.boundingBox();
    const firstChipBox = await firstChip.boundingBox();
    const closeBox = await closeBtn.boundingBox();
    expect(headerBox && firstChipBox && closeBox).toBeTruthy();

    // La X debe compartir la primera fila con el primer chip (no saltar debajo)
    expect(
      closeBox!.y,
      `Botón Cerrar (y=${closeBox!.y.toFixed(1)}) saltó por debajo de la primera fila (chip top=${firstChipBox!.y.toFixed(1)}, bottom=${(firstChipBox!.y + firstChipBox!.height).toFixed(1)})`,
    ).toBeLessThan(firstChipBox!.y + firstChipBox!.height - 2);

    // Y no debe desbordar la cabecera por la derecha
    expect(
      closeBox!.x + closeBox!.width,
      `Botón Cerrar desborda la cabecera (${(closeBox!.x + closeBox!.width).toFixed(1)} > ${(headerBox!.x + headerBox!.width).toFixed(1)})`,
    ).toBeLessThanOrEqual(headerBox!.x + headerBox!.width + 2);
  });

  // ── (f) El detalle de una Story publicada no tiene dos divisorias seguidas ──
  test('(f) el detalle de una Story publicada no tiene dos líneas divisorias seguidas sin contenido entre ellas', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openPlanner(page, { posts: GENERAL_POSTS });

    await page.getByRole('tab', { name: 'Piezas' }).click();
    await page.getByRole('button', { name: /Story publicada del atardecer en el río/i }).click();

    const dialog = page.locator('.pdm-dialog, [role="dialog"]').first();
    await expect(dialog).toBeVisible();
    await expect(dialog.getByTestId('story-performance')).toBeVisible();

    const dividerAudit = await dialog.locator('.pdm-body').evaluate(body => {
      const isVisibleColor = (c: string) =>
        c !== 'transparent' && c !== 'rgba(0, 0, 0, 0)';

      const hasVisibleContent = (el: HTMLElement): boolean => {
        if ((el.innerText ?? '').trim().length > 0) return true;
        return Array.from(el.querySelectorAll('img, svg, video, input, button')).some(child => {
          const r = child.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        });
      };

      const emptyBordered: string[] = [];
      const dividerYs: Array<{ y: number; source: string }> = [];

      // Examinar elementos hijos directos y <hr> dentro de .pdm-body
      const sections = Array.from(body.children) as HTMLElement[];
      for (const el of sections) {
        const style = getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') continue;
        const rect = el.getBoundingClientRect();
        if (rect.width === 0) continue;

        const topW = parseFloat(style.borderTopWidth) || 0;
        const botW = parseFloat(style.borderBottomWidth) || 0;
        const hasTop = topW > 0 && style.borderTopStyle !== 'none' && isVisibleColor(style.borderTopColor);
        const hasBot = botW > 0 && style.borderBottomStyle !== 'none' && isVisibleColor(style.borderBottomColor);

        if (el.tagName === 'HR') {
          dividerYs.push({ y: rect.top, source: 'hr' });
          continue;
        }

        if ((hasTop || hasBot) && !hasVisibleContent(el)) {
          emptyBordered.push(`${el.tagName.toLowerCase()}.${el.className}`);
        }
        if (hasTop) dividerYs.push({ y: rect.top, source: `${el.tagName.toLowerCase()}.${el.className}:top` });
        if (hasBot) dividerYs.push({ y: rect.bottom, source: `${el.tagName.toLowerCase()}.${el.className}:bottom` });
      }

      // Recoger todos los bloques de texto visibles en .pdm-body para ver si hay contenido entre dos líneas
      const contentRanges: Array<{ top: number; bottom: number }> = [];
      const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
      let node: Text | null;
      while ((node = walker.nextNode() as Text | null)) {
        if ((node.data ?? '').trim().length === 0) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        const r = range.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) {
          contentRanges.push({ top: r.top, bottom: r.bottom });
        }
      }

      dividerYs.sort((a, b) => a.y - b.y);
      const consecutiveEmpty: string[] = [];
      for (let i = 0; i < dividerYs.length - 1; i++) {
        const a = dividerYs[i];
        const b = dividerYs[i + 1];
        // Dos líneas distintas (incluso pegadas) sin ningún texto visible entre a.y y b.y
        const hasBetween = contentRanges.some(
          c => c.bottom > a.y + 1 && c.top < b.y - 1,
        );
        if (!hasBetween) {
          consecutiveEmpty.push(`${a.source} (y=${a.y.toFixed(1)}) -> ${b.source} (y=${b.y.toFixed(1)})`);
        }
      }

      return { emptyBordered, consecutiveEmpty };
    });

    expect(
      dividerAudit.emptyBordered,
      `Elementos vacíos con bordes visibles en el detalle: ${dividerAudit.emptyBordered.join(', ')}`,
    ).toEqual([]);
    expect(
      dividerAudit.consecutiveEmpty,
      `Dos líneas divisorias seguidas sin contenido entre ellas: ${dividerAudit.consecutiveEmpty.join('; ')}`,
    ).toEqual([]);
  });
});
