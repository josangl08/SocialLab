import { test, expect, type Route } from '@playwright/test';
import { setupAuthenticatedState } from './utils/auth-helpers';

const API = 'http://localhost:8000';

test.describe('Ver conexiones con carril lateral y atenuación (AD-17 / 7.85)', () => {
  test.beforeEach(async ({ page }) => {
    await setupAuthenticatedState(page);

    // Interceptar todas las llamadas a la API simulando el backend por completo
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
              stored_count: 0,
              autorun: false,
            },
            {
              workshop_type: 'rapid_reaction',
              state: 'idle',
              summary: 'Sin ejecuciones activas.',
              session_id: null,
              queue_count: 0,
              stored_count: 0,
              autorun: false,
            },
            {
              workshop_type: 'daily_stories',
              state: 'idle',
              summary: 'Stories.',
              session_id: null,
              queue_count: 0,
              stored_count: 0,
              autorun: false,
            },
            {
              workshop_type: 'repurposing_evergreen',
              state: 'idle',
              summary: 'Reciclaje.',
              session_id: null,
              queue_count: 0,
              stored_count: 0,
              autorun: false,
            },
            {
              workshop_type: 'radar_intelligence',
              state: 'idle',
              summary: 'Radar.',
              session_id: null,
              queue_count: 0,
              stored_count: 0,
              autorun: false,
            },
          ]),
        });
      }

      if (path === '/api/workshops/mind/7') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            editorial_planner: {
              latest: {
                decision_id: 101,
                verb: 'Planificó',
                decision_type: 'plan_week',
                confidence: 0.85,
                created_at: '2026-10-28T10:00:00Z',
              },
              influences: {
                directives: [10],
                lessons: [20],
                rules: [30],
              },
              influence_counts: { directives: 2, lessons: 1 },
              rule_count: 2,
              edited_posts_of: [],
            },
            rapid_reaction: {
              latest: null,
              influences: { directives: [], lessons: [], rules: [] },
              rule_count: 0,
              edited_posts_of: [],
            },
            telegram: {
              latest: null,
              influences: { directives: [], lessons: [], rules: [] },
              rule_count: 0,
              edited_posts_of: ['rapid_reaction'],
              edited_counts: { rapid_reaction: 3 },
            },
            radar_intelligence: {
              latest: null,
              influences: { directives: [10], lessons: [], rules: [] },
              influence_counts: { directives: 1 },
              rule_count: 0,
              edited_posts_of: [],
            },
          }),
        });
      }

      if (path === '/api/agent/performance-insights') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
      }

      if (path === '/api/agent/settings') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ auto_tuning_enabled: true }),
        });
      }

      if (path === '/api/telegram/settings') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            briefing: { enabled: true, hour: 9 },
            notify_status: true,
            notify_reconnect: true,
            review_mode: {},
          }),
        });
      }

      if (path === '/api/content/swipe-file') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ items: [], total: 0 }),
        });
      }

      if (path === '/api/agent/campaign') {
        return route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"sin campaña"}' });
      }

      if (path === '/api/agent/decisions' || path.startsWith('/api/workshops/mind/7/decisions')) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ data: [], meta: { total: 0, limit: 20 } }),
        });
      }

      if (path === '/api/workshops/rules') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
      }

      // Fallback seguro: respuestas 200 en lugar de 401 para evitar deslogueo en AuthContext
      if (route.request().method() === 'GET') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
    });
  });

  test('a 1600 px (cadena horizontal): activa Ver conexiones sin errores de consola, muestra el carril lateral y pulsar un origen atenúa filas', async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text());
      }
    });
    page.on('pageerror', (err) => {
      consoleErrors.push(err.message);
    });

    await page.setViewportSize({ width: 1600, height: 1000 });
    await page.goto('/studio');

    // Esperar a que la Planta cargue
    await expect(page.locator('text=Fábricas de Hermes')).toBeVisible();

    // Activar interruptor "Ver conexiones"
    const connectionsSwitch = page.locator('input#connections-switch');
    await expect(connectionsSwitch).toBeVisible();
    await expect(connectionsSwitch).toBeEnabled();
    await connectionsSwitch.check();

    // Comprobar que NO existe ningún SVG superpuesto (eliminado en AD-17)
    await expect(page.locator('svg.connections-overlay')).toHaveCount(0);

    // En cadena horizontal (≥ 768 px), el carril lateral debe aparecer
    const rails = page.locator('.connections-rail');
    await expect(rails.first()).toBeVisible();
    expect(await rails.count()).toBeGreaterThan(0);

    // Barra de orígenes presente con los orígenes detectados
    const originsBar = page.locator('.fab-origins-bar');
    await expect(originsBar).toBeVisible();

    const radarOriginBtn = page.locator('.fab-origins-bar button.fab-origin-btn', { hasText: 'Radar' });
    await expect(radarOriginBtn).toBeVisible();
    await expect(radarOriginBtn).toHaveAttribute('aria-pressed', 'false');

    // Antes de seleccionar origen, ninguna fila/tarjeta está atenuada
    await expect(page.locator('.fab-card--dimmed')).toHaveCount(0);
    await expect(page.locator('[data-dimmed="true"]')).toHaveCount(0);

    // Pulsar origen "Radar": debe marcarse aria-pressed="true" y atenuar filas no conectadas
    await radarOriginBtn.click();
    await expect(radarOriginBtn).toHaveAttribute('aria-pressed', 'true');

    // Filas conectadas a Radar (editorial_planner y radar_intelligence) NO deben estar atenuadas
    const editorialRow = page.locator('section.fab-row[aria-label="Fábrica Editorial"]');
    await expect(editorialRow.locator('[data-dimmed="true"]')).toHaveCount(0);

    // Filas no conectadas a Radar (ej. rapid_reaction, daily_stories) SÍ deben tener tarjetas atenuadas
    const rapidRow = page.locator('section.fab-row[aria-label="Fábrica Reacción Rápida"]');
    await expect(rapidRow.locator('[data-dimmed="true"]').first()).toBeVisible();

    // Pulsar de nuevo el botón de origen Radar: se desmarca y se quita la atenuación
    await radarOriginBtn.click();
    await expect(radarOriginBtn).toHaveAttribute('aria-pressed', 'false');
    await expect(page.locator('.fab-card--dimmed')).toHaveCount(0);
    await expect(page.locator('[data-dimmed="true"]')).toHaveCount(0);

    // Verificar que no hubo ningún error de consola ni bucles de render
    const filteredErrors = consoleErrors.filter((e) => !e.includes('favicon'));
    expect(filteredErrors).toEqual([]);
  });

  test('a 1100 px (modo compacto, AD-22): sin carril, insignia «← Radar» en Destino y filo en la tarjeta, sin errores de consola y atenúa filas al seleccionar origen', async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text());
      }
    });
    page.on('pageerror', (err) => {
      consoleErrors.push(err.message);
    });

    // A 1000 px de ventana la fila ya cae en modo vertical (contenido < 720 px con la barra lateral);
    // el modo compacto empieza hacia 1040–1050 px, así que se mide a 1100 px
    await page.setViewportSize({ width: 1100, height: 900 });
    await page.goto('/studio');

    await expect(page.locator('text=Fábricas de Hermes')).toBeVisible();

    const connectionsSwitch = page.locator('input#connections-switch');
    await expect(connectionsSwitch).toBeVisible();
    await expect(connectionsSwitch).toBeEnabled();
    await connectionsSwitch.check();

    // La fila está en modo compacto (contenedor de 720–1119 px, sin relleno) y la cadena sigue en línea
    const editorialRowCompact = page.locator('section.fab-row[aria-label="Fábrica Editorial"]');
    const rowContentWidth = await editorialRowCompact.evaluate((el) => {
      const cs = window.getComputedStyle(el);
      return el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    });
    expect(rowContentWidth).toBeGreaterThanOrEqual(720);
    expect(rowContentWidth).toBeLessThan(1120);
    const stationXs: number[] = [];
    for (const cls of ['input', 'factory', 'review', 'destination']) {
      const box = await editorialRowCompact.locator(`.fab-station--${cls}`).boundingBox();
      expect(box).not.toBeNull();
      stationXs.push(box?.x ?? 0);
    }
    for (let i = 1; i < stationXs.length; i++) {
      expect(stationXs[i]).toBeGreaterThan(stationXs[i - 1]);
    }

    // Conexiones sin carril (AD-22): ningún carril visible
    await expect(page.locator('.connections-rail:visible')).toHaveCount(0);

    // Destino con origen Radar: insignia «← Radar» visible y filo azul en el borde izquierdo de la tarjeta
    await expect(editorialRowCompact).toHaveClass(/fab-row--linked/);
    const badge = editorialRowCompact.locator('.fab-station--destination .fab-station__origin-badge');
    await expect(badge).toBeVisible();
    await expect(badge).toContainText('← Radar');
    const edge = await editorialRowCompact.evaluate((el) => window.getComputedStyle(el).boxShadow);
    expect(edge).toContain('inset');
    expect(edge).toContain('rgb(37, 99, 235)');

    // Fila sin origen: sin insignia ni filo
    const storiesRowCompact = page.locator('section.fab-row[aria-label="Fábrica Stories Diarias"]');
    await expect(storiesRowCompact).not.toHaveClass(/fab-row--linked/);
    await expect(storiesRowCompact.locator('.fab-station__origin-badge')).toHaveCount(0);

    // Seleccionar origen Radar
    const radarOriginBtn = page.locator('.fab-origins-bar button.fab-origin-btn', { hasText: 'Radar' });
    await radarOriginBtn.click();
    await expect(radarOriginBtn).toHaveAttribute('aria-pressed', 'true');

    // Filas no conectadas deben estar atenuadas
    const storiesRow = page.locator('section.fab-row[aria-label="Fábrica Stories Diarias"]');
    await expect(storiesRow.locator('[data-dimmed="true"]').first()).toBeVisible();

    // Deseleccionar
    await radarOriginBtn.click();
    await expect(radarOriginBtn).toHaveAttribute('aria-pressed', 'false');
    await expect(page.locator('[data-dimmed="true"]')).toHaveCount(0);

    const filteredErrors = consoleErrors.filter((e) => !e.includes('favicon'));
    expect(filteredErrors).toEqual([]);
  });

  test('a 400 px (pantalla móvil / apilada): no muestra el carril, muestra resumen de influencias y no tiene errores de consola', async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text());
      }
    });
    page.on('pageerror', (err) => {
      consoleErrors.push(err.message);
    });

    await page.setViewportSize({ width: 400, height: 800 });
    await page.goto('/studio');

    await expect(page.locator('text=Fábricas de Hermes')).toBeVisible();

    const connectionsSwitch = page.locator('input#connections-switch');
    await expect(connectionsSwitch).toBeVisible();
    await expect(connectionsSwitch).toBeEnabled();
    await connectionsSwitch.check();

    // A 400 px (< 768 px), el carril lateral NO debe aparecer (cadena apilada)
    await expect(page.locator('.connections-rail')).toHaveCount(0);

    // En su lugar, las filas con influencias muestran el resumen de influencias ("N influencias")
    const influenceSummary = page.locator('.fab-influence-summary');
    await expect(influenceSummary.first()).toBeVisible();
    await expect(influenceSummary.first()).toContainText('influencias');

    // Pulsar un origen en móvil también funciona y atenúa filas
    const radarOriginBtn = page.locator('.fab-origins-bar button.fab-origin-btn', { hasText: 'Radar' });
    await radarOriginBtn.click();
    await expect(radarOriginBtn).toHaveAttribute('aria-pressed', 'true');

    const rapidRow = page.locator('section.fab-row[aria-label="Fábrica Reacción Rápida"]');
    await expect(rapidRow.locator('[data-dimmed="true"]').first()).toBeVisible();

    // Desmarcar
    await radarOriginBtn.click();
    await expect(radarOriginBtn).toHaveAttribute('aria-pressed', 'false');
    await expect(page.locator('[data-dimmed="true"]')).toHaveCount(0);

    const filteredErrors = consoleErrors.filter((e) => !e.includes('favicon'));
    expect(filteredErrors).toEqual([]);
  });
});
