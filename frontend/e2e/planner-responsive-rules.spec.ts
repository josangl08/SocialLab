/**
 * E2E — Reglas de fichas del mes, fotos sin recortar y tamaños según pantalla (AD-19, block 15.4).
 *
 * `docs/diseno/referencias/ajustes-planner.html` es un boceto de concepto:
 * NO se compara con `comparePair`. Se comprueban las reglas de las specs
 * `calendar-image-previews` y `planner-workspace` («Tamaños según la pantalla»).
 */

import { test, expect, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const TZ = 'Europe/Madrid';
const NOW_ISO = '2026-12-15T10:00:00+01:00';

const WIDE_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"><rect width="320" height="180" fill="#4b6cb7"/></svg>';

const POSTS = [
  {
    id: 1,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Publicada del 14',
    media_url: 'https://example.com/p1.jpg',
    post_type: 'post',
    content_format: 'post',
    status: 'published',
    publication_date: '2026-12-14T19:00:00+01:00',
    scheduled_at: null,
    created_at: '2026-12-01T10:00:00+01:00',
    is_ai_generated: false,
  },
  {
    id: 2,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Propuesta de Billy del 15',
    media_url: 'https://example.com/p2.jpg',
    post_type: 'story',
    content_format: 'story',
    status: 'scheduled',
    publication_date: null,
    scheduled_at: '2026-12-15T12:00:00+01:00',
    created_at: '2026-12-01T10:00:00+01:00',
    is_ai_generated: true,
  },
];

const CAMPAIGN = {
  id: 'camp-dec',
  account_id: 1,
  month_date: '2026-12-01',
  strategy_mode: 'commercial_campaign',
  title: 'Diciembre en cocina',
  description: 'Cuatro semanas de contenido.',
  milestones: [],
  weekly_focus: {
    '1': 'Equilibrio diario',
    '2': 'Lo que enseña el dron',
    '3': 'Entre bastidores',
    '4': 'Cierre del año',
  },
  status: 'approved',
  generated_by: 'hermes',
};

const SEQUENCE = {
  id: 90,
  user_id: 'u1',
  instagram_account_id: 1,
  content: 'Secuencia',
  media_url: 'https://example.com/s1.jpg',
  post_type: 'STORIES',
  content_format: 'story',
  status: 'draft',
  scheduled_at: null,
  created_at: '2026-12-15T08:00:00+01:00',
  content_structure: {
    topic: 'Mercado',
    frames: [1, 2, 3, 4].map(index => ({
      index,
      role: index === 1 ? 'hook' : 'body',
      text: `Pantalla ${index}`,
      sticker: null,
      media_type: 'image',
      rendered_url: `https://example.com/s${index}.jpg`,
      state: 'pending',
    })),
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

const MANY_DAY_POSTS = [
  ...POSTS,
  // Día 18 con 4 piezas
  {
    id: 11, user_id: 'u1', instagram_account_id: 1, content: 'Story 18', media_url: 'https://example.com/p11.jpg',
    post_type: 'story', content_format: 'story', status: 'scheduled', publication_date: null,
    scheduled_at: '2026-12-18T10:00:00+01:00', created_at: '2026-12-01T10:00:00+01:00', is_ai_generated: false,
  },
  {
    id: 12, user_id: 'u1', instagram_account_id: 1, content: 'Carrusel 18', media_url: 'https://example.com/p12.jpg',
    post_type: 'carousel', content_format: 'carousel', status: 'scheduled', publication_date: null,
    scheduled_at: '2026-12-18T12:00:00+01:00', created_at: '2026-12-01T10:00:00+01:00', is_ai_generated: false,
  },
  {
    id: 13, user_id: 'u1', instagram_account_id: 1, content: 'Reel 18', media_url: 'https://example.com/p13.jpg',
    post_type: 'reel', content_format: 'reel', status: 'draft', publication_date: null,
    scheduled_at: '2026-12-18T18:00:00+01:00', created_at: '2026-12-01T10:00:00+01:00', is_ai_generated: true,
  },
  {
    id: 14, user_id: 'u1', instagram_account_id: 1, content: 'Post 18', media_url: 'https://example.com/p14.jpg',
    post_type: 'post', content_format: 'post', status: 'published', publication_date: '2026-12-18T20:00:00+01:00',
    scheduled_at: null, created_at: '2026-12-01T10:00:00+01:00', is_ai_generated: false,
  },
  // Día 19 con 7 piezas
  ...[9, 11, 13, 15, 17, 19, 21].map((hr, idx) => ({
    id: 20 + idx, user_id: 'u1', instagram_account_id: 1, content: `Pieza 19-${idx + 1}`,
    media_url: `https://example.com/p${20 + idx}.jpg`,
    post_type: idx % 2 === 0 ? 'story' : 'post',
    content_format: idx % 2 === 0 ? 'story' : 'post',
    status: idx < 4 ? 'published' : idx === 4 ? 'scheduled' : 'draft',
    publication_date: idx < 4 ? `2026-12-19T${String(hr).padStart(2, '0')}:00:00+01:00` : null,
    scheduled_at: idx >= 4 ? `2026-12-19T${String(hr).padStart(2, '0')}:00:00+01:00` : null,
    created_at: '2026-12-01T10:00:00+01:00',
    is_ai_generated: idx === 5,
  })),
];

async function mockApi(page: Page, posts: unknown[] = POSTS) {
  await page.route(`${API}/**`, async (route: Route) => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    if (p === '/api/posts') return route.fulfill({ json: posts });
    if (/^\/api\/posts\/\d+\/thumbnail$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: WIDE_SVG });
    }
    if (p === '/instagram/accounts') {
      return route.fulfill({
        json: [{ id: 1, username: 'demo.account', primary_timezone: TZ, detected_timezone: TZ }],
      });
    }
    if (p === '/api/agent/campaign') return route.fulfill({ json: CAMPAIGN });
    if (p === '/api/stories') {
      return route.fulfill({ json: { active: [], sequences: [SEQUENCE], week: [] } });
    }
    if (p === '/api/agent/proposals') return route.fulfill({ json: [] });
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (route.request().method() === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: {} });
  });
  await page.route('https://example.com/**', route =>
    route.fulfill({ contentType: 'image/svg+xml', body: WIDE_SVG }),
  );
}

async function openPlanner(page: Page, posts: unknown[] = POSTS) {
  await freezeDateWithProxy(page, NOW_ISO);
  await page.addInitScript(() => localStorage.setItem('authToken', 'mock-jwt-token'));
  await mockApi(page, posts);
  await page.goto('/planner');
  await expect(page.getByTestId('mosaic-tile-2')).toBeVisible();
}

test.use({ timezoneId: TZ });

for (const width of [375, 768, 1440] as const) {
  const height = width === 375 ? 812 : 900;

  test.describe(`Ficha del mes y foto entera (${width}px)`, () => {
    test.use({ viewport: { width, height } });

    test('ficha 4:5 con recorte, sin borde de estado, glifo debajo y pie según ancho', async ({ page }) => {
      await openPlanner(page);

      const tile = page.getByTestId('mosaic-tile-2');
      const img = tile.locator('img');
      await expect(img).toBeVisible();

      const metrics = await tile.evaluate(el => {
        const im = el.querySelector('img') as HTMLImageElement;
        const glyph = el.querySelector('.sl-status-glyph') as HTMLElement | null;
        const helmet = el.querySelector('.sl-billy-helmet') as HTMLElement | null;
        const csTile = getComputedStyle(el);
        const csImg = getComputedStyle(im);
        const imRect = im.getBoundingClientRect();
        const glyphRect = glyph?.getBoundingClientRect() ?? null;
        const helmetVisible = !!helmet && getComputedStyle(helmet).display !== 'none' && getComputedStyle(helmet).visibility !== 'hidden' && helmet.getBoundingClientRect().width > 0;
        const timeVisible = /\b\d{1,2}:\d{2}\b/.test((el as HTMLElement).innerText);
        return {
          ratio: imRect.width / imRect.height,
          objectFit: csImg.objectFit,
          borders: [csTile.borderTopWidth, csTile.borderRightWidth, csTile.borderBottomWidth, csTile.borderLeftWidth],
          glyphBelow: !!glyphRect && glyphRect.top >= imRect.bottom - 1,
          helmetVisible,
          timeVisible,
          ariaLabel: el.getAttribute('aria-label') ?? '',
        };
      });

      // Ficha 4:5 con recorte y sin borde de estado
      expect(Math.abs(metrics.ratio - 0.8)).toBeLessThanOrEqual(0.08);
      expect(metrics.objectFit).toBe('cover');
      expect(metrics.borders).toEqual(['0px', '0px', '0px', '0px']);
      // Glifo entero por debajo de la imagen
      expect(metrics.glyphBelow).toBe(true);
      // Nombre accesible con el estado
      expect(metrics.ariaLabel).toMatch(/Programada/i);

      // Pie con glifo, hora y casco desde 768 px; solo glifo a 375 px
      if (width >= 768) {
        expect(metrics.timeVisible).toBe(true);
        expect(metrics.helmetVisible).toBe(true);
      } else {
        expect(metrics.timeVisible).toBe(false);
        expect(metrics.helmetVisible).toBe(false);
      }
    });

    test('la foto del detalle no se recorta (object-fit: contain)', async ({ page }) => {
      await openPlanner(page);
      await page.getByTestId('mosaic-tile-2').click();
      const dialog = page.getByRole('dialog');
      await expect(dialog).toBeVisible();
      const mediaImg = dialog.locator('.pdm-media-img');
      await expect(mediaImg).toBeVisible();
      const fit = await mediaImg.evaluate(el => getComputedStyle(el).objectFit);
      expect(fit).toBe('contain');
    });

    test('casillas del mes con varias piezas (variante B) no se recortan por la fila', async ({ page }) => {
      await openPlanner(page, MANY_DAY_POSTS);

      const report = await page.evaluate(() => {
        const clipped: string[] = [];
        const rows = Array.from(document.querySelectorAll('.rbc-month-row'));
        for (const row of rows) {
          const rr = row.getBoundingClientRect();
          const items = row.querySelectorAll('.sl-mosaic-tile, .sl-mosaic-line, .sl-mosaic-more, .sl-mosaic-foot, .sl-mosaic-dots, .sl-mosaic-total');
          for (const el of items) {
            const cs = getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden') continue;
            const r = el.getBoundingClientRect();
            if (r.width === 0 || r.height === 0) continue;
            if (r.bottom > rr.bottom + 1.5) {
              clipped.push(`${el.getAttribute('data-testid') || el.className}: bottom=${r.bottom.toFixed(1)} > row=${rr.bottom.toFixed(1)}`);
            }
          }
        }
        return clipped;
      });
      expect(report, report.join('\n')).toEqual([]);

      if (width >= 768) {
        // Día 18 (4 piezas): 1 portada + 4 líneas, sin "+N más"
        const lines18 = page.locator('[data-testid="mosaic-line-11"], [data-testid="mosaic-line-12"], [data-testid="mosaic-line-13"], [data-testid="mosaic-line-14"]');
        await expect(lines18).toHaveCount(4);
        // Formato visible en >= 1024px y oculto en < 1024px
        const fmtVisible = await page.getByTestId('mosaic-line-11').evaluate(el => {
          const f = el.querySelector('.sl-mosaic-fmt') as HTMLElement | null;
          if (!f) return false;
          const cs = getComputedStyle(f);
          return cs.display !== 'none' && cs.visibility !== 'hidden' && f.getBoundingClientRect().width > 0;
        });
        expect(fmtVisible).toBe(width >= 1024);

        // Día 19 (7 piezas): portada + 3 líneas + "+4 más"
        await expect(page.getByRole('button', { name: /\+4 más/i })).toBeVisible();
      } else {
        // 375px: primera foto, 3 filas visibles, "+4 más" y lista del día al tocar
        const day19Tile = page.getByTestId('mosaic-tile-20');
        await expect(day19Tile).toBeVisible();
        await expect(page.getByTestId('mosaic-line-20')).toBeVisible();
        await expect(page.getByTestId('mosaic-line-21')).toBeVisible();
        await expect(page.getByTestId('mosaic-line-22')).toBeVisible();
        await expect(page.getByRole('button', { name: /\+4 más/i })).toBeVisible();

        await day19Tile.click();
        const dayDialog = page.getByRole('dialog');
        await expect(dayDialog).toBeVisible();
        await expect(dayDialog.getByText('Pieza 19-7').or(dayDialog.getByRole('button', { name: /21:00/ }))).toBeVisible();
      }
    });
  });
}

test.describe('Vista previa al pasar el ratón (1440px)', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('la foto en PostPreview no se recorta (object-fit: contain)', async ({ page }) => {
    await openPlanner(page);
    await page.getByTestId('mosaic-tile-2').hover();
    const preview = page.getByRole('tooltip');
    await expect(preview).toBeVisible();
    const img = preview.locator('img');
    await expect(img).toBeVisible();
    const fit = await img.evaluate(el => getComputedStyle(el).objectFit);
    expect(fit).toBe('contain');
  });
});

test.describe('Tamaños según la pantalla — móvil (375px)', () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test('campaña en tira con «Editar en Estrategia» visible sin «Ver el mes entero» (AD-21)', async ({ page }) => {
    await openPlanner(page);
    await expect(page.getByText('Ver el mes entero')).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'Editar en Estrategia' })).toBeVisible();
    const calBox = await page.locator('.rbc-month-view').boundingBox();
    expect(calBox).not.toBeNull();
  });

  test('pestañas, selector de vista y botones principales miden al menos 44 px de alto', async ({ page }) => {
    await openPlanner(page);
    const tabs = page.getByRole('tablist', { name: 'Vista' }).getByRole('tab');
    const count = await tabs.count();
    expect(count).toBe(4);
    for (let i = 0; i < count; i++) {
      const box = await tabs.nth(i).boundingBox();
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    }

    for (const label of ['Mes', 'Semana', 'Día', 'Agenda']) {
      const box = await page.getByRole('button', { name: label, exact: true }).boundingBox();
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    }

    for (const label of ['Planificar semana', 'Nueva pieza']) {
      const box = await page.getByRole('button', { name: label, exact: true }).boundingBox();
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    }
  });

  test('Piezas y pantallas de Stories se muestran en 2 columnas', async ({ page }) => {
    await openPlanner(page);
    await page.getByRole('tab', { name: 'Piezas' }).click();
    const loadedGrid = page.locator('.sl-post-grid:not([aria-hidden="true"])');
    await expect(loadedGrid).toBeVisible();
    const gridCols = await loadedGrid.evaluate(
      el => getComputedStyle(el).gridTemplateColumns.trim().split(/\s+/).length,
    );
    expect(gridCols).toBe(2);

    await page.getByRole('tab', { name: 'Stories' }).click();
    const storyFilm = page.locator('.sse-film');
    await expect(storyFilm).toBeVisible();
    const storyCols = await storyFilm.evaluate(
      el => getComputedStyle(el).gridTemplateColumns.trim().split(/\s+/).length,
    );
    expect(storyCols).toBe(2);
  });

  test('el editor ocupa toda la pantalla, con campos de 16 px y botones fijos abajo', async ({ page }) => {
    await openPlanner(page);
    await page.getByTestId('mosaic-tile-2').click();
    await page.getByRole('dialog').getByRole('button', { name: /Editar pieza/i }).click();

    const textarea = page.locator('#epf-content');
    await expect(textarea).toBeVisible();
    const fontSize = await textarea.evaluate(el => parseFloat(getComputedStyle(el).fontSize));
    expect(fontSize).toBeGreaterThanOrEqual(16);

    const footer = page.locator('.epf-footer, .cp-actions').last();
    const footerBox = await footer.boundingBox();
    expect(footerBox).not.toBeNull();
    expect((footerBox as { y: number; height: number }).y + (footerBox as { y: number; height: number }).height)
      .toBeGreaterThanOrEqual(812 - 20);
  });
});

test.describe('Tamaños según la pantalla — tableta (768px)', () => {
  test.use({ viewport: { width: 768, height: 1024 } });

  test('cabecera en una fila, foco semanal en 2×2 y controles de 44 px', async ({ page }) => {
    await openPlanner(page);

    const header = page.locator('.planner-header, .pl-header').first();
    const hBox = await header.boundingBox();
    expect(hBox).not.toBeNull();
    // En una sola fila (no dos o tres filas apiladas)
    expect((hBox as { height: number }).height).toBeLessThanOrEqual(90);

    const weekCols = await page.locator('.mcb-weeks:not(.mcb-weeks--skel)').evaluate(
      el => getComputedStyle(el).gridTemplateColumns.trim().split(/\s+/).length,
    );
    expect(weekCols).toBe(2);

    const heading = page.getByRole('heading', { level: 1, name: 'Planner' });
    const titleSize = await heading.evaluate(el => getComputedStyle(el).fontSize);
    expect(titleSize).toBe('18px');

    const tabs = page.getByRole('tab');
    for (let i = 0; i < (await tabs.count()); i++) {
      const tab = tabs.nth(i);
      const tabSize = await tab.evaluate(el => getComputedStyle(el).fontSize);
      expect(tabSize).toBe('13px');
      const box = await tab.boundingBox();
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    }

    for (const label of ['Planificar semana', 'Nueva pieza']) {
      const box = await page.getByRole('button', { name: label, exact: true }).boundingBox();
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    }
  });
});
