/**
 * E2E — Hallazgos de la RV de cierre (bloque 21.1).
 *
 * Pruebas adversariales desde specs/ y los bocetos aprobados
 * (`interfaz-planner.html`, `estilo-story.html`, `etiqueta-tipo-mes.html`):
 * (a) El título de la hoja «Estilo de la Story N» tiene contraste ≥ 4,5:1 a 375 y 1440 px.
 * (b) A 375 px «Cambiar» no tapa el texto pintado de la Story y sigue midiendo ≥ 44 px.
 * (c) A 375 px, un día con varias piezas muestra en cada fila icono de tipo, número cuando
 *     lo tiene y estado, sin hora, sin desbordar la casilla.
 * (d) A 375 px «Propuesta por revisar» se lee entero en la ficha de Piezas.
 * (e) A 1440×900, la vista ampliada de una ficha de la última fila queda entera dentro de
 *     la ventana y sin tapar el menú.
 */

import { test, expect, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-15T10:00:00+08:00';

const PORTRAIT_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';
const STORY_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="360" height="640"><rect width="360" height="640" fill="#2c3e50"/></svg>';

const POSTS = [
  // Día con varias piezas (18 dic): portada + 3 filas (carrusel 10, secuencia 3, post)
  {
    id: 941,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Carrusel de 10 fotos en día compartido',
    media_url: 'https://example.com/p941.jpg',
    post_type: 'CAROUSEL_ALBUM',
    content_format: 'carousel',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-18T10:00:00+08:00',
    created_at: '2026-12-18T10:00:00+08:00',
    is_ai_generated: false,
    carousel_children: Array.from({ length: 10 }, (_, i) => ({
      thumbnail_base: `https://example.com/c941-${i + 1}`,
      media_type: 'IMAGE',
    })),
  },
  {
    id: 942,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Secuencia de 3 pantallas del mismo día',
    media_url: 'https://example.com/p942.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'scheduled',
    scheduled_at: '2026-12-18T14:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: true,
    content_structure: {
      frames: [
        { index: 1, role: 'hook', text: 'Pantalla 1', rendered_url: 'https://example.com/s942-1.jpg' },
        { index: 2, role: 'body', text: 'Pantalla 2', rendered_url: 'https://example.com/s942-2.jpg' },
        { index: 3, role: 'cta', text: 'Pantalla 3', rendered_url: 'https://example.com/s942-3.jpg' },
      ],
    },
  },
  {
    id: 943,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Post simple del mismo día',
    media_url: 'https://example.com/p943.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'draft',
    scheduled_at: '2026-12-18T19:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: false,
  },
  // Propuesta por revisar para la pestaña Piezas a 375 px
  {
    id: 944,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Propuesta semanal lista para que la revises antes de publicarla en el feed',
    media_url: 'https://example.com/p944.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'proposal',
    scheduled_at: '2026-12-22T18:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-14T10:00:00+08:00',
    is_ai_generated: true,
  },
  // Ficha en la última fila de diciembre de 2026 (mar 29 dic) con pie realista de varias líneas
  {
    id: 945,
    user_id: 'u1',
    instagram_account_id: 1,
    content:
      'Resumen del año en Kuching: tres aprendizajes claros después de doce meses recorriendo mercados, cocinas y cafeterías locales.',
    media_url: 'https://example.com/p945.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-29T20:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-15T09:00:00+08:00',
    is_ai_generated: false,
  },
];

const SEQUENCE = {
  id: 132119,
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
        text: 'El mercado de Satok abre antes del amanecer. Los primeros puestos huelen a café recién hecho.',
        sticker: 'none',
        media_type: 'image',
        source_url: 'https://example.com/story-1-src.jpg',
        rendered_url: 'https://example.com/story-1.jpg',
        layout: 'auto',
        applied_layout: 'framed',
        state: 'pending',
      },
      {
        index: 2,
        role: 'body',
        text: '¿Qué desayunas un domingo?',
        sticker: 'poll',
        sticker_payload: { question: 'Laksa / Kolo mee' },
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
      return route.fulfill({ contentType: 'image/svg+xml', body: PORTRAIT_SVG });
    }
    if (p === '/api/stories') {
      return route.fulfill({
        json: { active: [], sequences: [SEQUENCE], week: [] },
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

test.describe('RV de cierre — contraste, zonas seguras, filas, Piezas y vista ampliada', () => {
  // (a) Título de la hoja «Estilo de la Story N» con contraste >= 4,5:1 a 375 y 1440 px
  for (const vp of [
    { name: '375×812', width: 375, height: 812 },
    { name: '1440×900', width: 1440, height: 900 },
  ]) {
    test(`(a) ${vp.name}: el título de la hoja «Estilo de la Story 1» tiene contraste ≥ 4,5:1`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await openPlanner(page);

      await page.getByRole('tab', { name: 'Stories' }).click();
      await page.getByRole('button', { name: /Estilo de la Story 1/i }).click();

      const dialog = page.getByRole('dialog', { name: /Estilo de la Story 1/i });
      await expect(dialog).toBeVisible();
      const title = dialog.getByRole('heading', { name: /Estilo de la Story 1/i });
      await expect(title).toBeVisible();

      const result = await title.evaluate(el => {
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

        // Subir por ancestros hasta encontrar el primer fondo opaco (o canvas blanco por defecto del <dialog>).
        const layers: Array<[number, number, number, number]> = [];
        let base: [number, number, number] = [255, 255, 255];
        let node: HTMLElement | null = el as HTMLElement;
        while (node) {
          const bg = parseRgba(getComputedStyle(node).backgroundColor);
          if (bg[3] >= 1) {
            base = [bg[0], bg[1], bg[2]];
            break;
          }
          if (bg[3] > 0) layers.push(bg);
          node = node.parentElement;
        }
        let effectiveBg: [number, number, number] = base;
        for (let i = layers.length - 1; i >= 0; i--) {
          effectiveBg = composite(layers[i], effectiveBg);
        }
        const fgRaw = parseRgba(getComputedStyle(el).color);
        const effectiveFg = composite(fgRaw, effectiveBg);

        return {
          fg: getComputedStyle(el).color,
          bg: `rgb(${Math.round(effectiveBg[0])}, ${Math.round(effectiveBg[1])}, ${Math.round(effectiveBg[2])})`,
          ratio: ratio(effectiveFg, effectiveBg),
        };
      });

      expect(
        result.ratio,
        `Contraste insuficiente en título de la hoja: ${result.ratio.toFixed(2)}:1 (fg=${result.fg}, bg=${result.bg})`,
      ).toBeGreaterThanOrEqual(4.5);
    });
  }

  // (b) A 375 px «Cambiar» no tapa el texto pintado de la Story y sigue midiendo >= 44 px
  test('(b) 375×812: «Cambiar» no tapa el texto pintado de la Story y mide ≥ 44 px', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);

    await page.getByRole('tab', { name: 'Stories' }).click();
    const frameCard = page.locator('.sse-fr').first();
    await expect(frameCard).toBeVisible();

    const changeBtn = frameCard.getByRole('button', { name: 'Cambiar', exact: true });
    await expect(changeBtn).toBeVisible();

    const mediaBox = frameCard.locator('.sse-ph').first();
    await expect(mediaBox).toBeVisible();

    const geometry = await frameCard.evaluate(card => {
      const btn = Array.from(card.querySelectorAll('button')).find(
        b => b.textContent?.trim() === 'Cambiar',
      );
      const ph = card.querySelector('.sse-ph');
      if (!btn || !ph) return null;

      const btnRect = btn.getBoundingClientRect();
      const phRect = ph.getBoundingClientRect();
      const tag = ph.querySelector('.sse-tag');
      const tagRect = tag ? tag.getBoundingClientRect() : null;

      // Zona donde story_render.py (AD-17) pinta el texto en los tres estilos:
      // title/labels en el tercio inferior (hasta 1640/1920) y framed hasta SAFE_BOTTOM (1766/1920).
      const textZone = {
        left: phRect.left + phRect.width * (32 / 1080),
        right: phRect.right - phRect.width * (32 / 1080),
        top: phRect.top + phRect.height * (1100 / 1920),
        bottom: phRect.top + phRect.height * (1766 / 1920),
      };

      const overlap = (a: { left: number; right: number; top: number; bottom: number }, b: typeof textZone) => {
        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        return ox > 1 && oy > 1 ? { ox: Math.round(ox), oy: Math.round(oy) } : null;
      };

      return {
        btnHeight: btnRect.height,
        btnWidth: btnRect.width,
        overlapsText: overlap(btnRect, textZone),
        overlapsTag: tagRect ? overlap(btnRect, tagRect) : null,
      };
    });

    expect(geometry).not.toBeNull();
    expect(geometry!.btnHeight, '«Cambiar» debe medir al menos 44 px de alto a 375 px').toBeGreaterThanOrEqual(44);
    expect(
      geometry!.overlapsText,
      `«Cambiar» tapa la zona de texto pintado de la Story (${JSON.stringify(geometry!.overlapsText)})`,
    ).toBeNull();
    expect(geometry!.overlapsTag, '«Cambiar» no debe solaparse con la etiqueta de estado').toBeNull();
  });

  // (c) A 375 px, un día con varias piezas muestra en cada fila icono de tipo, número y estado, sin hora ni desborde
  test('(c) 375×812: las filas del día muestran icono, número y estado, sin hora y sin desbordar', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);

    const rows = [
      { id: 941, expectedCount: '10', hasCount: true },
      { id: 942, expectedCount: '3', hasCount: true },
      { id: 943, expectedCount: null, hasCount: false },
    ];

    for (const row of rows) {
      const line = page.getByTestId(`mosaic-line-${row.id}`);
      await expect(line, `La fila ${row.id} debe verse a 375 px`).toBeVisible();

      const check = await line.evaluate((el, info) => {
        const rect = el.getBoundingClientRect();
        const svg = el.querySelector('svg');
        const svgRect = svg ? svg.getBoundingClientRect() : null;
        const st = el.querySelector('.sl-mosaic-st');
        const stRect = st ? st.getBoundingClientRect() : null;
        const timeEl = el.querySelector('.sl-mosaic-line-time');
        const timeVisible = timeEl
          ? getComputedStyle(timeEl).display !== 'none' &&
            getComputedStyle(timeEl).visibility !== 'hidden' &&
            timeEl.getBoundingClientRect().width > 0
          : false;
        const countEl = el.querySelector('.sl-mosaic-line-count');
        const countText = countEl && getComputedStyle(countEl).display !== 'none'
          ? (countEl.textContent ?? '').trim()
          : '';

        const cell = el.closest('.rbc-row-segment') ?? el.closest('.sl-mosaic');
        const cellRect = cell ? cell.getBoundingClientRect() : null;

        return {
          width: rect.width,
          height: rect.height,
          hasIcon: Boolean(svgRect && svgRect.width > 0 && svgRect.height > 0),
          hasStatus: Boolean(stRect && stRect.width > 0 && stRect.height > 0),
          timeVisible,
          countText,
          expectedCount: info.expectedCount,
          overflowLeft: cellRect ? rect.left < cellRect.left - 2 : false,
          overflowRight: cellRect ? rect.right > cellRect.right + 2 : false,
          docOverflow: document.documentElement.scrollWidth > window.innerWidth + 1,
        };
      }, row);

      expect(check.width).toBeGreaterThan(0);
      expect(check.height).toBeGreaterThan(0);
      expect(check.hasIcon, `La fila ${row.id} debe mostrar el icono SVG de tipo`).toBe(true);
      expect(check.hasStatus, `La fila ${row.id} debe mostrar el glifo de estado`).toBe(true);
      expect(check.timeVisible, `La fila ${row.id} no debe mostrar la hora a 375 px`).toBe(false);
      if (row.hasCount) {
        expect(check.countText, `La fila ${row.id} debe mostrar el número ${row.expectedCount}`).toBe(row.expectedCount);
      } else {
        expect(check.countText, `La fila ${row.id} (post) no debe mostrar número`).toBe('');
      }
      expect(check.overflowLeft, `La fila ${row.id} desborda por la izquierda`).toBe(false);
      expect(check.overflowRight, `La fila ${row.id} desborda por la derecha`).toBe(false);
      expect(check.docOverflow, 'La página no debe desbordar horizontalmente a 375 px').toBe(false);
    }
  });

  // (d) A 375 px «Propuesta por revisar» se lee entero en la ficha de Piezas
  test('(d) 375×812: «Propuesta por revisar» se lee entero en la ficha de Piezas', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPlanner(page);

    await page.getByRole('tab', { name: 'Piezas' }).click();
    const label = page.locator('.sl-post-card').getByText('Propuesta por revisar').first();
    await expect(label).toBeVisible();

    const check = await label.evaluate(el => {
      const card = el.closest('.sl-post-card');
      const meta = el.closest('.sl-post-meta');
      const chip = meta ? meta.firstElementChild : null;
      const dateEl = meta ? meta.querySelector('.sl-post-date') : null;
      if (!card || !meta || !chip) return null;

      const chipRect = chip.getBoundingClientRect();
      const metaRect = meta.getBoundingClientRect();
      const cardRect = card.getBoundingClientRect();
      const dateRect = dateEl ? dateEl.getBoundingClientRect() : null;

      const range = document.createRange();
      range.selectNodeContents(el);
      const textRect = range.getBoundingClientRect();

      return {
        text: el.textContent?.trim() ?? '',
        chipScrollWidth: chip.scrollWidth,
        chipClientWidth: chip.clientWidth,
        elScrollWidth: el.scrollWidth,
        elClientWidth: el.clientWidth,
        textRight: textRect.right,
        chipRight: chipRect.right,
        metaRight: metaRect.right,
        cardRight: cardRect.right,
        dateLeft: dateRect ? dateRect.left : null,
        metaScrollWidth: meta.scrollWidth,
        metaClientWidth: meta.clientWidth,
      };
    });

    expect(check).not.toBeNull();
    expect(
      check!.chipScrollWidth,
      `«${check!.text}» se recorta en la ficha (${check!.chipScrollWidth} > ${check!.chipClientWidth})`,
    ).toBeLessThanOrEqual(check!.chipClientWidth + 1);
    expect(
      check!.elScrollWidth,
      `«${check!.text}» sale recortado (${check!.elScrollWidth} > ${check!.elClientWidth})`,
    ).toBeLessThanOrEqual(check!.elClientWidth + 1);
    expect(
      check!.textRight,
      `«${check!.text}» se corta contra su chip (${check!.textRight} > ${check!.chipRight})`,
    ).toBeLessThanOrEqual(check!.chipRight + 1);
    expect(
      check!.metaScrollWidth,
      `El pie de la ficha desborda (${check!.metaScrollWidth} > ${check!.metaClientWidth})`,
    ).toBeLessThanOrEqual(check!.metaClientWidth + 1);
    expect(
      check!.textRight,
      `El texto de estado se sale de la ficha (${check!.textRight} > ${check!.cardRight})`,
    ).toBeLessThanOrEqual(check!.cardRight + 1);
    if (check!.dateLeft !== null) {
      expect(
        check!.textRight,
        `El texto de estado se solapa con la fecha (${check!.textRight} > ${check!.dateLeft})`,
      ).toBeLessThanOrEqual(check!.dateLeft + 1);
    }
  });

  // (e) A 1440×900, la vista ampliada de una ficha de la última fila queda entera dentro de la ventana y sin tapar el menú
  test('(e) 1440×900: la vista ampliada de una ficha de la última fila cabe en la ventana sin tapar el menú', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openPlanner(page);

    const tile = page.getByTestId('mosaic-tile-945');
    await tile.scrollIntoViewIfNeeded();
    await tile.hover();

    const tooltip = page.getByRole('tooltip');
    await expect(tooltip).toBeVisible();

    const bounds = await tooltip.evaluate(tip => {
      const a = tip.getBoundingClientRect();
      const nav = document.querySelector('.sidebar, nav[aria-label], .main-sidebar');
      const b = nav ? nav.getBoundingClientRect() : null;
      const navOverlap = b
        ? (() => {
            const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
            const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
            return ox > 1 && oy > 1 ? { ox: Math.round(ox), oy: Math.round(oy) } : null;
          })()
        : null;

      return {
        top: a.top,
        left: a.left,
        bottom: a.bottom,
        right: a.right,
        vh: window.innerHeight,
        vw: window.innerWidth,
        scrollHeight: tip.scrollHeight,
        clientHeight: tip.clientHeight,
        navOverlap,
      };
    });

    expect(bounds.top, `La vista ampliada sale por arriba (top=${bounds.top})`).toBeGreaterThanOrEqual(0);
    expect(bounds.left, `La vista ampliada sale por la izquierda (left=${bounds.left})`).toBeGreaterThanOrEqual(0);
    expect(
      bounds.bottom,
      `La vista ampliada sale por abajo de la ventana (bottom=${bounds.bottom} > vh=${bounds.vh})`,
    ).toBeLessThanOrEqual(bounds.vh + 1);
    expect(
      bounds.right,
      `La vista ampliada sale por la derecha de la ventana (right=${bounds.right} > vw=${bounds.vw})`,
    ).toBeLessThanOrEqual(bounds.vw + 1);
    expect(
      bounds.scrollHeight,
      `El contenido de la vista ampliada queda recortado (${bounds.scrollHeight} > ${bounds.clientHeight})`,
    ).toBeLessThanOrEqual(bounds.clientHeight + 1);
    expect(bounds.navOverlap, 'La vista ampliada no debe tapar el menú lateral').toBeNull();
  });
});
