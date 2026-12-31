/**
 * E2E — «Windows and the navigation menu» (`calendar-image-previews`, tarea 25.2(g)).
 *
 * Comprueba que, en escritorio con menú lateral visible (1440×900), las ventanas
 * del Planner (detalle, visor «+N» y editor) quedan centradas en la zona libre
 * del menú lateral y nunca son cortadas por él.
 */

import { test, expect, type Locator, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const NOW_ISO = '2026-12-15T10:00:00+08:00';

const PORTRAIT_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';

const POSTS = [1, 2, 3, 4, 5].map(n => ({
  id: 800 + n,
  user_id: 'u1',
  instagram_account_id: 1,
  content: `Publicación ${n} del día 18`,
  media_url: `https://example.com/p-${n}.jpg`,
  post_type: 'IMAGE',
  content_format: 'post',
  status: n === 1 ? 'draft' : 'scheduled',
  scheduled_at: `2026-12-18T${String(9 + n).padStart(2, '0')}:00:00+08:00`,
  publication_date: null,
  created_at: '2026-12-10T10:00:00+08:00',
  is_ai_generated: false,
}));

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

async function setupMocks(page: Page) {
  await freezeDateWithProxy(page, NOW_ISO);
  await page.addInitScript(() => {
    localStorage.setItem('authToken', 'fake-token');
    localStorage.setItem('selectedAccountId', '1');
  });

  await page.route(/^https:\/\/fonts\./, r => r.abort());
  await page.route('https://example.com/**', (route: Route) =>
    route.fulfill({ status: 200, contentType: 'image/svg+xml', body: PORTRAIT_SVG }),
  );
  await page.route(`${API}/**`, async (route: Route) => {
    const url = route.request().url();
    if (url.includes('/instagram/accounts')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([
          {
            id: 1,
            username: 'casa.kuching',
            primary_timezone: 'Asia/Kuala_Lumpur',
            detected_timezone: 'Asia/Kuala_Lumpur',
          },
        ]),
      });
    }
    if (/\/api\/posts\/\d+\/thumbnail/.test(url)) {
      return route.fulfill({ status: 200, contentType: 'image/svg+xml', body: PORTRAIT_SVG });
    }
    if (/\/api\/posts\/(\d+)$/.test(url)) {
      const id = Number(url.match(/\/api\/posts\/(\d+)$/)?.[1]);
      const found = POSTS.find(p => p.id === id) ?? POSTS[0];
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(found),
      });
    }
    if (url.includes('/api/posts')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(POSTS),
      });
    }
    if (url.includes('/api/stories')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ active: [], sequences: [], week: [] }),
      });
    }
    if (url.includes('/api/agent/campaign')) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: 'null' });
    }
    if (url.includes('/api/agent/proposals')) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
    }
    if (url.includes('/api/agent/logs/latest')) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: 'null' });
    }
    if (url.includes('/content/comments/')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ source: 'api', comments: [] }),
      });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
  });
}

async function expectCenteredInFreeArea(
  windowLocator: Locator,
  sidebarRight: number,
  viewportWidth: number,
  label: string,
) {
  await expect(windowLocator, `${label} debe ser visible`).toBeVisible();
  const box = await windowLocator.boundingBox();
  expect(box, `${label} debe tener dimensiones`).not.toBeNull();
  if (!box) return;

  // No puede quedar cortada por el menú lateral ni salirse por la derecha
  expect(
    box.x,
    `${label}: borde izquierdo (${box.x.toFixed(1)}) invadió el menú lateral (${sidebarRight.toFixed(1)})`,
  ).toBeGreaterThanOrEqual(sidebarRight - 1);
  expect(
    box.x + box.width,
    `${label}: borde derecho (${(box.x + box.width).toFixed(1)}) desborda el viewport (${viewportWidth})`,
  ).toBeLessThanOrEqual(viewportWidth + 1);

  // Centrada en la zona libre [sidebarRight, viewportWidth]
  const freeCenter = sidebarRight + (viewportWidth - sidebarRight) / 2;
  const winCenter = box.x + box.width / 2;
  expect(
    Math.abs(winCenter - freeCenter),
    `${label}: centro ${winCenter.toFixed(1)} frente al centro de la zona libre ${freeCenter.toFixed(1)}`,
  ).toBeLessThanOrEqual(8);
}

test.describe('Ventanas centradas en la zona libre del menú lateral (25.2g)', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('detalle, visor «+N» y editor quedan centrados en la zona libre del menú sin cortarse', async ({ page }) => {
    await setupMocks(page);
    await page.goto('/planner');

    const sidebar = page.locator('aside, .sidebar').first();
    await expect(sidebar).toBeVisible();
    const sidebarBox = await sidebar.boundingBox();
    expect(sidebarBox).not.toBeNull();
    const sidebarRight = (sidebarBox?.x ?? 0) + (sidebarBox?.width ?? 0);
    expect(sidebarRight).toBeGreaterThan(100);

    // 1. Ventana de detalle (al pulsar la portada del día 18)
    await page.getByTestId('mosaic-tile-801').click();
    const detailDialog = page.locator('.pdm-dialog, [role="dialog"]').first();
    await expectCenteredInFreeArea(detailDialog, sidebarRight, 1440, 'Detalle de publicación');

    // 2. Editor (al pulsar «Editar pieza» desde el detalle)
    await detailDialog.getByRole('button', { name: 'Editar pieza' }).click();
    const editorBackdrop = page.locator('.planner-drawer-backdrop, .sl-post-drawer-backdrop').first();
    await expect(editorBackdrop).toBeVisible();
    const backdropBox = await editorBackdrop.boundingBox();
    expect(backdropBox).not.toBeNull();
    if (backdropBox) {
      expect(backdropBox.x, 'El telón del editor no debe tapar el menú lateral').toBeGreaterThanOrEqual(sidebarRight - 1);
    }

    const editorWindow = page.locator('.planner-drawer, .sl-post-drawer').first();
    await expect(editorWindow).toBeVisible();
    // Esperar a que termine la animación de entrada (translateX(40px) -> 0)
    await expect
      .poll(async () => {
        const b = await editorWindow.boundingBox();
        return b ? b.x + b.width : 9999;
      })
      .toBeLessThanOrEqual(1441);

    const editorBox = await editorWindow.boundingBox();
    expect(editorBox).not.toBeNull();
    if (editorBox) {
      expect(editorBox.x, 'El editor no debe invadir el menú lateral').toBeGreaterThanOrEqual(sidebarRight - 1);
      expect(editorBox.x + editorBox.width, 'El editor no debe desbordar el viewport').toBeLessThanOrEqual(1441);
    }

    // Cerrar editor
    const closeEditor = editorWindow.getByRole('button', { name: /Cerrar|Cancelar/i }).first();
    await closeEditor.click();
    await expect(editorWindow).toBeHidden();

    // 3. Visor «+N» (al pulsar «+2 más» en el día 18)
    const moreBtn = page.getByRole('button', { name: /\+2 más/i }).first();
    await moreBtn.click();
    const lightboxCard = page.locator('.media-lightbox-dialog, .media-lightbox-content, [data-testid="media-lightbox"] > div').first();
    await expectCenteredInFreeArea(lightboxCard, sidebarRight, 1440, 'Visor +N');
  });
});
