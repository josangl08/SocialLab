import { test, expect, type Route } from '@playwright/test';
import { setupAuthenticatedState } from './utils/auth-helpers';

const API = 'http://localhost:8000';

test.describe('Comprobaciones en el navegador para AD-22 (7.118 y 7.119)', () => {
  test.beforeEach(async ({ page }) => {
    await setupAuthenticatedState(page);

    await page.route(`${API}/**`, async (route: Route) => {
      const url = new URL(route.request().url());
      const path = url.pathname;

      if (path === '/instagram/accounts') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([
            {
              id: 7,
              username: 'josangel08',
              account_name: 'José Ángel',
              profile_picture_url: '',
              is_active: true,
              expires_at: '',
            },
          ]),
        });
      }

      if (path === '/api/workshops') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([
            {
              workshop_type: 'editorial_planner',
              state: 'idle',
              summary: 'Sin ejecuciones activas.',
              session_id: null,
              queue_count: 0,
              stored_count: 2,
              autorun: false,
            },
            {
              workshop_type: 'rapid_reaction',
              state: 'idle',
              summary: 'Sin ejecuciones activas.',
              session_id: null,
              queue_count: 0,
              stored_count: 2,
              autorun: false,
            },
            {
              workshop_type: 'daily_stories',
              state: 'idle',
              summary: 'Stories.',
              session_id: null,
              queue_count: 0,
              stored_count: 9,
              autorun: true,
            },
            {
              workshop_type: 'repurposing_evergreen',
              state: 'idle',
              summary: 'Reciclaje.',
              session_id: null,
              queue_count: 0,
              stored_count: 0,
              autorun: true,
            },
            {
              workshop_type: 'radar_intelligence',
              state: 'idle',
              summary: 'Radar.',
              session_id: null,
              queue_count: 0,
              stored_count: 0,
              autorun: true,
            },
          ]),
        });
      }

      if (path === '/api/workshops/mind' || path.startsWith('/api/workshops/mind')) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            editorial_planner: {
              latest: { decision_id: 1, verb: 'Planificó', confidence: 0.9 },
              influences: { directives: [1] },
              influence_counts: { directives: 8 },
              rule_count: 0,
            },
            rapid_reaction: {
              latest: { decision_id: 2, verb: 'Reaccionó', confidence: 0.8 },
              influences: { directives: [1] },
              influence_counts: { directives: 8 },
              rule_count: 1,
            },
            daily_stories: {
              latest: { decision_id: 3, verb: 'Narró', confidence: 0.85 },
              influences: { directives: [1] },
              influence_counts: { directives: 5 },
              rule_count: 1,
            },
            repurposing_evergreen: {
              latest: null,
              influences: { directives: [] },
              influence_counts: {},
              rule_count: 0,
            },
            radar_intelligence: {
              latest: null,
              influences: { directives: [] },
              influence_counts: {},
              rule_count: 0,
            },
            learning: {
              latest: null,
              influences: { directives: [] },
              influence_counts: {},
              rule_count: 0,
            },
            telegram: {
              latest: null,
              influences: { directives: [] },
              influence_counts: {},
              rule_count: 0,
            },
          }),
        });
      }

      if (path.startsWith('/api/workshops/mind/decisions')) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ data: [], meta: { total: 0 } }),
        });
      }

      if (path === '/api/workshops/rules') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([]),
        });
      }

      if (path === '/api/telegram/settings') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ briefing: { enabled: true, hour: 9 } }),
        });
      }

      if (path === '/api/agent/performance-insights') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify([]),
        });
      }

      if (route.request().method() === 'GET') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
    });
  });

  test('7.118: A 1512 px de ventana, barra sticky y filas coinciden en left y width (1120 px), márgenes 72 px, carril alineado con Destino (diferencia <= 1 px)', async ({ page }) => {
    await page.setViewportSize({ width: 1512, height: 900 });
    await page.goto('/studio');

    const header = page.locator('.fab-header');
    const firstRow = page.locator('.fab-row').first();

    await expect(header).toBeVisible();
    await expect(firstRow).toBeVisible();

    const headerBox = await header.boundingBox();
    const rowBox = await firstRow.boundingBox();

    expect(headerBox).not.toBeNull();
    expect(rowBox).not.toBeNull();

    // 1. Coincidencia en width (1120 px a 1512 px)
    expect(Math.abs(headerBox!.width - 1120)).toBeLessThanOrEqual(1);
    expect(Math.abs(rowBox!.width - 1120)).toBeLessThanOrEqual(1);
    expect(Math.abs(headerBox!.width - rowBox!.width)).toBeLessThanOrEqual(1);

    // 2. Coincidencia en left (mismo borde izquierdo)
    expect(Math.abs(headerBox!.x - rowBox!.x)).toBeLessThanOrEqual(1);

    // 3. Márgenes laterales de 72 px
    const hubPaddingLeft = await page.locator('.workshops-hub').evaluate((el) => {
      return parseFloat(window.getComputedStyle(el).paddingLeft);
    });
    expect(hubPaddingLeft).toBe(72);

    // 4. Activar «Ver conexiones» y comprobar carril en margen derecho y alineado con Destino
    const toggle = page.locator('#connections-switch');
    await toggle.check();

    const rail = page.locator('.fab-rail').first();
    await expect(rail).toBeVisible();

    const railBox = await rail.boundingBox();
    expect(railBox).not.toBeNull();

    // El carril vive en el margen derecho: railBox.x >= rowBox.x + rowBox.width
    expect(railBox!.x).toBeGreaterThanOrEqual(rowBox!.x + rowBox!.width);

    // Alineación vertical del carril con la píldora de Destino (diferencia <= 1 px)
    const destPill = firstRow.locator('.fab-station--destination');
    const destBox = await destPill.boundingBox();
    expect(destBox).not.toBeNull();

    const destCenterY = destBox!.y + destBox!.height / 2;
    const railPoint = rail.locator('.fab-rail__point').first();
    const pointBox = await railPoint.boundingBox();
    expect(pointBox).not.toBeNull();

    const pointCenterY = pointBox!.y + pointBox!.height / 2;
    expect(Math.abs(destCenterY - pointCenterY)).toBeLessThanOrEqual(1);
  });

  const viewports = [
    { width: 1512, height: 900, name: '1512px (Completo)', vertical: false },
    { width: 1300, height: 900, name: '1300px (Compacto)', vertical: false },
    { width: 1100, height: 900, name: '1100px (Compacto)', vertical: false },
    // Con 16 px de margen lateral entre 768 y 1023 px, a 1000 px .fab-row-wrapper mide >= 720 px (Compacto)
    { width: 1000, height: 900, name: '1000px (Compacto)', vertical: false },
    { width: 800, height: 900, name: '800px (Vertical)', vertical: true },
    { width: 400, height: 800, name: '400px (Vertical)', vertical: true },
  ];

  for (const vp of viewports) {
    test(`7.119: Comprobación a ${vp.name}: sin scroll horizontal, sin solapes, alturas coherentes y estaciones alineadas`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/studio');

      const rows = page.locator('.fab-row');
      await expect(rows).toHaveCount(6);

      // 1. Sin scroll horizontal en la ventana
      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
      expect(scrollWidth).toBeLessThanOrEqual(clientWidth + 1);

      // 2. Activar conexiones
      const toggle = page.locator('#connections-switch');
      await toggle.check();

      // 3. Comprobar modo según viewport
      const firstRow = rows.first();

      if (vp.width >= 1440) {
        // Márgenes laterales 72 px
        const hubPaddingLeft = await page.locator('.workshops-hub').evaluate((el) => {
          return parseFloat(window.getComputedStyle(el).paddingLeft);
        });
        expect(hubPaddingLeft).toBe(72);
      } else if (vp.width >= 1024) {
        // Márgenes laterales 24 px entre 1024 px y 1439 px
        const hubPaddingLeft = await page.locator('.workshops-hub').evaluate((el) => {
          return parseFloat(window.getComputedStyle(el).paddingLeft);
        });
        expect(hubPaddingLeft).toBe(24);
      } else if (vp.width >= 768) {
        // Márgenes laterales 16 px entre 768 px y 1023 px
        const hubPaddingLeft = await page.locator('.workshops-hub').evaluate((el) => {
          return parseFloat(window.getComputedStyle(el).paddingLeft);
        });
        expect(hubPaddingLeft).toBe(16);
      }

      // Estaciones presentes y en orden
      const inputSt = firstRow.locator('.fab-station--input');
      const factSt = firstRow.locator('.fab-station--factory');
      const revSt = firstRow.locator('.fab-station--review');
      const destSt = firstRow.locator('.fab-station--destination');

      await expect(inputSt).toBeVisible();
      await expect(factSt).toBeVisible();
      await expect(revSt).toBeVisible();
      await expect(destSt).toBeVisible();

      const inputBox = (await inputSt.boundingBox())!;
      const factBox = (await factSt.boundingBox())!;
      const revBox = (await revSt.boundingBox())!;
      const destBox = (await destSt.boundingBox())!;

      // El modo lo decide el inline-size del contenedor `.fab-row-wrapper` (`@container row`), como en AD-22
      const rowContainerWidth = await page.locator('.fab-row-wrapper').first().evaluate((el) => el.clientWidth);
      const isVertical = rowContainerWidth < 720;
      // El modo esperado de cada ventana no puede cambiar en silencio si se mueve un umbral
      expect(isVertical).toBe(vp.vertical);

      if (isVertical) {
        // Modo vertical (< 720 px de fila): en columna (Materia prima ↓ Fábrica ↓ Revisión ↓ Destino)
        expect(factBox.y).toBeGreaterThanOrEqual(inputBox.y + inputBox.height - 1);
        expect(revBox.y).toBeGreaterThanOrEqual(factBox.y + factBox.height - 1);
        expect(destBox.y).toBeGreaterThanOrEqual(revBox.y + revBox.height - 1);

        // Conexiones sin carril: halo e insignia en Destino + filo azul de la tarjeta
        await expect(firstRow).toHaveClass(/fab-row--linked/);
        const originBadge = destSt.locator('.fab-station__origin-badge');
        await expect(originBadge).toBeVisible();

        // Sin cabecera de columnas numeradas en vertical (traído de filas-v3)
        await expect(page.locator('.fab-columns-header')).toBeHidden();
      } else {
        // Modos completo o compacto (>= 720 px de fila): en línea (x creciente)
        expect(factBox.x).toBeGreaterThan(inputBox.x);
        expect(revBox.x).toBeGreaterThan(factBox.x);
        expect(destBox.x).toBeGreaterThan(revBox.x);

        // Traído de filas-v3: en todas las filas la última flecha no se solapa con Destino,
        // y las estaciones caen en la misma x y las filas miden lo mismo
        const count = await rows.count();
        const heights: number[] = [];
        const xs: number[][] = [];
        for (let i = 0; i < count; i++) {
          const row = rows.nth(i);
          const arrowBox = await row.locator('.fab-arrow').nth(2).boundingBox();
          const rowDestBox = await row.locator('.fab-station--destination').boundingBox();
          expect(arrowBox).not.toBeNull();
          expect(rowDestBox).not.toBeNull();
          if (arrowBox && rowDestBox) {
            expect(arrowBox.x + arrowBox.width - rowDestBox.x).toBeLessThanOrEqual(0.5);
          }

          const box = await row.boundingBox();
          heights.push(Math.round(box?.height ?? 0));
          const rowXs: number[] = [];
          for (const cls of ['input', 'factory', 'review', 'destination']) {
            const stBox = await row.locator(`.fab-station--${cls}`).boundingBox();
            rowXs.push(Math.round(stBox?.x ?? -1));
          }
          xs.push(rowXs);
        }
        for (let i = 1; i < count; i++) {
          expect(heights[i]).toBe(heights[0]);
          expect(xs[i]).toEqual(xs[0]);
        }
      }
    });
  }

  // ── Traído de filas-v4 (7.117), con el trazo discontinuo de la desviación de AD-22 ──
  test('7.117: A 1512 px, cajas gris azulado, hover del color de la fábrica, iconos con contraste, flechas discontinuas y estado legible', async ({ page }) => {
    await page.setViewportSize({ width: 1512, height: 900 });
    await page.goto('/studio');

    const rows = page.locator('.fab-row');
    await expect(rows).toHaveCount(6);

    const firstRow = rows.first();
    const inputStation = firstRow.locator('.fab-station--input');
    const reviewStation = firstRow.locator('.fab-station--review');
    await expect(inputStation).toBeVisible();
    await expect(reviewStation).toBeVisible();

    // Cajas de Materia prima y Revisión: #f0f2f8 (--sl-text) con borde #e2e8f0 (--sl-gray-200)
    for (const station of [inputStation, reviewStation]) {
      const bg = await station.evaluate((el) => window.getComputedStyle(el).backgroundColor);
      const border = await station.evaluate((el) => window.getComputedStyle(el).borderColor);
      expect(bg).toBe('rgb(240, 242, 248)');
      expect(border).toBe('rgb(226, 232, 240)');
    }

    // Hover con borde del color de la fábrica: Editorial #8b5cf6, Reacción Rápida #f59e0b (--sl-attn)
    await inputStation.hover();
    await expect
      .poll(() => inputStation.evaluate((el) => window.getComputedStyle(el).borderColor))
      .toBe('rgb(139, 92, 246)');
    const rrReviewStation = rows.nth(1).locator('.fab-station--review');
    await rrReviewStation.hover();
    await expect
      .poll(() => rrReviewStation.evaluate((el) => window.getComputedStyle(el).borderColor))
      .toBe('rgb(245, 158, 11)');

    // Círculo de Revisión blanco con borde, en reposo y en hover
    const reviewIcon = reviewStation.locator('.ic');
    await page.mouse.move(0, 0);
    expect(await reviewIcon.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe('rgb(255, 255, 255)');
    expect(await reviewIcon.evaluate((el) => window.getComputedStyle(el).borderStyle)).toBe('solid');
    await reviewStation.hover();
    expect(await reviewIcon.evaluate((el) => window.getComputedStyle(el).backgroundColor)).toBe('rgb(255, 255, 255)');
    expect(await reviewIcon.evaluate((el) => window.getComputedStyle(el).borderStyle)).toBe('solid');

    // Flechas: trazo discontinuo #94a3b8 (--sl-gray-400) de 2 px y punta de 8 px
    const arrowLine = firstRow.locator('.fab-arrow__line').first();
    const arrowStyle = await arrowLine.evaluate((el) => {
      const cs = window.getComputedStyle(el);
      return { color: cs.borderTopColor, style: cs.borderTopStyle, width: cs.borderTopWidth };
    });
    expect(arrowStyle).toEqual({ color: 'rgb(148, 163, 184)', style: 'dashed', width: '2px' });
    const tipWidth = await arrowLine.evaluate((el) => window.getComputedStyle(el, '::after').borderLeftWidth);
    expect(tipWidth).toBe('8px');

    // Estado de cabecera #334155, peso >= 600
    const stateText = firstRow.locator('.fab-row__state');
    expect(await stateText.evaluate((el) => window.getComputedStyle(el).color)).toBe('rgb(51, 65, 85)');
    expect(Number(await stateText.evaluate((el) => window.getComputedStyle(el).fontWeight))).toBeGreaterThanOrEqual(600);
  });

  test('7.117: A 400 px, estado de cabecera legible sobre fondo claro', async ({ page }) => {
    await page.setViewportSize({ width: 400, height: 800 });
    await page.goto('/studio');

    const stateText = page.locator('.fab-row').first().locator('.fab-row__state');
    await expect(stateText).toBeVisible();
    expect(await stateText.evaluate((el) => window.getComputedStyle(el).color)).toBe('rgb(51, 65, 85)');
  });

  // ── Traído de filas-v3 (7.109): el icono de Mente se despliega sin mover la cabecera ──
  test('A 1512 px, desplegar el icono de Mente no mueve la etiqueta ni el estado', async ({ page }) => {
    await page.setViewportSize({ width: 1512, height: 900 });
    await page.goto('/studio');

    const firstRow = page.locator('.fab-row').first();
    const eyebrow = firstRow.locator('.fab-row__eyebrow');
    const state = firstRow.locator('.fab-row__state');
    await expect(eyebrow).toBeVisible();
    // Un peso de la fuente web que llega entre las dos medidas desplaza la fila 1,36 px
    await page.evaluate(() => document.fonts.ready.then(() => true));

    const eyebrowBefore = await eyebrow.boundingBox();
    const stateBefore = await state.boundingBox();

    await firstRow.locator('.fab-mind-bubble.mb').hover();
    await page.waitForTimeout(300);

    const eyebrowAfter = await eyebrow.boundingBox();
    const stateAfter = await state.boundingBox();
    expect(eyebrowBefore && eyebrowAfter && stateBefore && stateAfter).toBeTruthy();
    if (eyebrowBefore && eyebrowAfter && stateBefore && stateAfter) {
      expect(Math.abs(eyebrowAfter.x - eyebrowBefore.x)).toBeLessThanOrEqual(1);
      expect(Math.abs(eyebrowAfter.y - eyebrowBefore.y)).toBeLessThanOrEqual(1);
      expect(Math.abs(stateAfter.x - stateBefore.x)).toBeLessThanOrEqual(1);
      expect(Math.abs(stateAfter.y - stateBefore.y)).toBeLessThanOrEqual(1);
    }
  });
});
