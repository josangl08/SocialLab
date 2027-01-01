/**
 * E2E — Errores de carga en Stories: zona táctil ≥ 44 px y tecla oscura (bloque 30.1).
 *
 * Pruebas adversariales con datos simulados para los dos estados de error de
 * la pestaña Stories (`StoriesView`):
 * 1. «No se han cargado tus Stories» (fallo de `GET /api/stories`).
 * 2. «No se ha cargado la secuencia» (fallo de `GET /api/posts/{id}` al abrir
 *    una secuencia terminada desde el detalle).
 *
 * Comprueba:
 * - A 375×812 y 768×1024, «Volver a cargar» mide ≥ 44 px de alto, no desborda
 *   su contenedor ni la pantalla y usa la tecla primaria de superficie oscura
 *   (`--sl-action-bg` y `--sl-action-ink`).
 * - A 1440×900, «Volver a cargar» también usa la tecla primaria de superficie
 *   oscura.
 * - Al pulsar «Volver a cargar» cuando la red se recupera, el error desaparece.
 */

import { test, expect, type Locator, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-31T10:00:00+08:00';

const TILE_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="568"><rect width="320" height="568" fill="#4b6cb7"/></svg>';

const FINISHED_SEQUENCE = {
  id: 3001,
  user_id: 'u1',
  instagram_account_id: 1,
  content: 'Secuencia de prueba terminada en diciembre',
  media_url: 'https://example.com/seq-3001-1.jpg',
  post_type: 'STORIES',
  content_format: 'story',
  status: 'published',
  scheduled_at: null,
  publication_date: '2026-12-20T10:00:00+08:00',
  created_at: '2026-12-19T08:00:00+08:00',
  content_structure: {
    topic: 'Mercado matinal de diciembre',
    frames: [
      {
        index: 1,
        role: 'hook',
        text: 'Primera pantalla publicada.',
        sticker: null,
        media_type: 'image',
        rendered_url: 'https://example.com/seq-3001-1.jpg',
        state: 'published',
      },
      {
        index: 2,
        role: 'cta',
        text: 'Segunda pantalla publicada.',
        sticker: null,
        media_type: 'image',
        rendered_url: 'https://example.com/seq-3001-2.jpg',
        state: 'published',
      },
    ],
  },
};

const DRAFT_SEQUENCE = {
  id: 3002,
  user_id: 'u1',
  instagram_account_id: 1,
  content: 'Secuencia borrador tras recuperar conexión',
  media_url: null,
  post_type: 'STORIES',
  content_format: 'story',
  status: 'draft',
  scheduled_at: null,
  publication_date: null,
  created_at: '2026-12-31T08:00:00+08:00',
  content_structure: {
    topic: 'Desayuno de domingo',
    frames: [
      {
        index: 1,
        role: 'hook',
        text: 'Primer café del día.',
        sticker: null,
        media_type: null,
        rendered_url: null,
        state: 'pending',
      },
      {
        index: 2,
        role: 'cta',
        text: '¿Con leche o solo?',
        sticker: null,
        media_type: null,
        rendered_url: null,
        state: 'pending',
      },
    ],
  },
};

interface MockControls {
  failStoriesOverview: boolean;
  failPostById: boolean;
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

async function setupMocks(page: Page, controls: MockControls) {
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
      if (controls.failStoriesOverview) {
        return route.fulfill({ status: 500, json: { detail: 'Error interno simulado' } });
      }
      return route.fulfill({
        json: { active: [], sequences: [DRAFT_SEQUENCE], week: [] },
      });
    }

    if (p === '/api/posts') {
      return route.fulfill({ json: [FINISHED_SEQUENCE] });
    }

    if (p === `/api/posts/${FINISHED_SEQUENCE.id}`) {
      if (controls.failPostById) {
        return route.fulfill({ status: 500, json: { detail: 'Error al cargar secuencia' } });
      }
      return route.fulfill({ json: FINISHED_SEQUENCE });
    }

    if (p === '/api/agent/campaign') {
      return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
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
}

async function openOverviewError(page: Page, controls: MockControls) {
  controls.failStoriesOverview = true;
  controls.failPostById = false;
  await page.goto('/planner');
  await page.getByRole('tab', { name: 'Stories' }).click();
  await expect(page.getByText('No se han cargado tus Stories')).toBeVisible();
}

async function openSequenceError(page: Page, controls: MockControls) {
  controls.failStoriesOverview = false;
  controls.failPostById = false;
  await page.goto('/planner');
  await page.getByRole('tab', { name: 'Piezas' }).click();

  const card = page.getByRole('button', { name: /Secuencia de prueba terminada en diciembre/i });
  await expect(card).toBeVisible();
  await card.click();

  const openInStories = page.getByRole('button', { name: 'Ver en Stories' });
  await expect(openInStories).toBeVisible();

  // A partir de aquí falla la carga individual de la secuencia en la pestaña Stories
  controls.failPostById = true;
  await openInStories.click();
  await expect(page.getByText('No se ha cargado la secuencia')).toBeVisible();
}

async function inspectRetryKey(
  page: Page,
  button: Locator,
  requireTouchTarget: boolean,
): Promise<string[]> {
  const issues: string[] = [];

  await expect(button).toBeVisible();

  const result = await button.evaluate((el) => {
    const style = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    const note = el.closest('.sv-note');
    const noteRect = note ? note.getBoundingClientRect() : null;

    // Resolver los tokens de tecla primaria sobre superficie oscura desde :root
    const probe = document.createElement('div');
    probe.style.backgroundColor = 'var(--sl-action-bg)';
    probe.style.color = 'var(--sl-action-ink)';
    document.body.appendChild(probe);
    const probeStyle = getComputedStyle(probe);
    const expectedBg = probeStyle.backgroundColor;
    const expectedColor = probeStyle.color;
    probe.remove();

    return {
      height: rect.height,
      width: rect.width,
      left: rect.left,
      right: rect.right,
      top: rect.top,
      bottom: rect.bottom,
      noteLeft: noteRect?.left ?? null,
      noteRight: noteRect?.right ?? null,
      noteTop: noteRect?.top ?? null,
      noteBottom: noteRect?.bottom ?? null,
      bg: style.backgroundColor,
      color: style.color,
      expectedBg,
      expectedColor,
      pageOverflow: document.documentElement.scrollWidth > window.innerWidth + 1,
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    };
  });

  if (requireTouchTarget && result.height < 44) {
    issues.push(`«Volver a cargar» mide ${result.height.toFixed(1)} px de alto (< 44 px)`);
  }

  if (result.bg !== result.expectedBg) {
    issues.push(
      `«Volver a cargar» no usa fondo de tecla oscura: ${result.bg} (esperado ${result.expectedBg})`,
    );
  }

  if (result.color !== result.expectedColor) {
    issues.push(
      `«Volver a cargar» no usa texto de tecla oscura: ${result.color} (esperado ${result.expectedColor})`,
    );
  }

  if (
    result.noteLeft !== null &&
    result.noteRight !== null &&
    (result.left < result.noteLeft - 1 || result.right > result.noteRight + 1)
  ) {
    issues.push(
      `«Volver a cargar» desborda horizontalmente .sv-note (${result.left.toFixed(1)}..${result.right.toFixed(1)} vs ${result.noteLeft.toFixed(1)}..${result.noteRight.toFixed(1)})`,
    );
  }

  if (
    result.noteTop !== null &&
    result.noteBottom !== null &&
    (result.top < result.noteTop - 1 || result.bottom > result.noteBottom + 1)
  ) {
    issues.push(
      `«Volver a cargar» desborda verticalmente .sv-note (${result.top.toFixed(1)}..${result.bottom.toFixed(1)} vs ${result.noteTop.toFixed(1)}..${result.noteBottom.toFixed(1)})`,
    );
  }

  if (result.pageOverflow) {
    issues.push(
      `Desborde horizontal de página: scrollWidth=${result.scrollWidth} > innerWidth=${result.innerWidth}`,
    );
  }

  return issues;
}

const TOUCH_VIEWPORTS = [
  { name: '375×812 (móvil)', width: 375, height: 812 },
  { name: '768×1024 (tableta)', width: 768, height: 1024 },
] as const;

test.describe('Stories — tecla «Volver a cargar» en estados de error', () => {
  for (const vp of TOUCH_VIEWPORTS) {
    test(`${vp.name}: «No se han cargado tus Stories» tiene tecla oscura ≥ 44 px y reintenta`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      const controls: MockControls = { failStoriesOverview: true, failPostById: false };
      await setupMocks(page, controls);
      await openOverviewError(page, controls);

      const retryBtn = page.getByRole('button', { name: 'Volver a cargar', exact: true });
      const issues = await inspectRetryKey(page, retryBtn, true);
      expect(issues).toEqual([]);

      controls.failStoriesOverview = false;
      await retryBtn.click();
      await expect(page.getByText('No se han cargado tus Stories')).toBeHidden();
      await expect(page.getByRole('button', { name: 'Cambiar tema' })).toBeVisible();
    });

    test(`${vp.name}: «No se ha cargado la secuencia» tiene tecla oscura ≥ 44 px y reintenta`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      const controls: MockControls = { failStoriesOverview: false, failPostById: false };
      await setupMocks(page, controls);
      await openSequenceError(page, controls);

      const retryBtn = page.getByRole('button', { name: 'Volver a cargar', exact: true });
      const issues = await inspectRetryKey(page, retryBtn, true);
      expect(issues).toEqual([]);

      controls.failPostById = false;
      await retryBtn.click();
      await expect(page.getByText('No se ha cargado la secuencia')).toBeHidden();
      await expect(page.getByRole('heading', { name: /Esta secuencia ya salió/i })).toBeVisible();
      await expect(page.getByText(/Mercado matinal de diciembre/i)).toBeVisible();
      await expect(page.locator('img[src*="seq-3001-1.jpg"]')).toBeVisible();
    });
  }

  test('1440×900 (escritorio): ambos errores usan la tecla primaria de superficie oscura', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const controls: MockControls = { failStoriesOverview: true, failPostById: false };
    await setupMocks(page, controls);

    await openOverviewError(page, controls);
    const overviewBtn = page.getByRole('button', { name: 'Volver a cargar', exact: true });
    expect(await inspectRetryKey(page, overviewBtn, false)).toEqual([]);

    await openSequenceError(page, controls);
    const seqBtn = page.getByRole('button', { name: 'Volver a cargar', exact: true });
    expect(await inspectRetryKey(page, seqBtn, false)).toEqual([]);
  });
});
