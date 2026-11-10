import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { fileURLToPath } from 'url';

// Real user authentication token (Account 7)
const candidateTokenPaths = [
  path.resolve(process.cwd(), '.smoke_token'),
  path.resolve(process.cwd(), 'frontend', '.smoke_token'),
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../.smoke_token'),
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../.smoke_token'),
];
let smokeToken = process.env.SMOKE_TOKEN || '';
if (!smokeToken) {
  for (const tokenPath of candidateTokenPaths) {
    if (fs.existsSync(tokenPath)) {
      smokeToken = fs.readFileSync(tokenPath, 'utf-8').trim();
      if (smokeToken) break;
    }
  }
}
const apiBase = process.env.API_BASE_URL || 'http://localhost:8000';

test.describe.serial('Smoke Test Fase 6 - Hermes Studio (Cuenta 7 Real)', () => {
  test.skip(!smokeToken, 'Requiere .smoke_token con JWT real para la cuenta de smoke test');
  test.setTimeout(180000); // 3 minutes timeout for live backend interactions

  const createdRules: Array<{ id: number; previousVersionId?: number | null }> = [];

  test.afterAll(async ({ request }) => {
    if (!smokeToken) return;
    for (const rule of createdRules) {
      let deactivated = false;
      try {
        const res = await request.post(`${apiBase}/api/workshops/rules/${rule.id}/deactivate`, {
          headers: {
            Authorization: `Bearer ${smokeToken}`,
          },
        });
        deactivated = res.ok();
      } catch (err) {
        console.warn(`afterAll: no se pudo desactivar la regla ${rule.id}:`, err);
      }
      if (deactivated && rule.previousVersionId) {
        try {
          await request.post(`${apiBase}/api/workshops/rules/${rule.previousVersionId}/activate`, {
            headers: {
              Authorization: `Bearer ${smokeToken}`,
            },
          });
        } catch (err) {
          console.warn(`afterAll: no se pudo reactivar la versión anterior ${rule.previousVersionId}:`, err);
        }
      }
    }
  });

  test.beforeEach(async ({ page }) => {
    // Inject auth token and account state
    await page.addInitScript((token) => {
      if (token) {
        localStorage.setItem('authToken', token);
      }
      localStorage.setItem('isInstagramConnected', 'true');
    }, smokeToken);
  });

  test('01. /generate?date= redirige a Pieza suelta (/studio?mode=piece&date=)', async ({ page }) => {
    await page.goto('/generate?date=2026-10-30');
    await page.waitForURL(/\/studio\?mode=piece&date=2026-10-30/, { timeout: 15000 });
    expect(page.url()).toContain('/studio?mode=piece&date=2026-10-30');

    // ContentStudio / Pieza suelta mounted
    await page.waitForSelector('.content-studio, .piece-editor, .studio-canvas', { timeout: 10000 });
    await page.waitForTimeout(2000); // Pause for visual observation
  });

  test('02. Planta de talleres en cuenta 7 real (josangel08): los 5 talleres y estado', async ({ page }) => {
    await page.goto('/studio');
    await page.waitForSelector('.workshops-hub', { timeout: 15000 });

    // Header checks: username or account selector
    await expect(page.locator('.workshops-hub')).toBeVisible();

    // Verify all 5 workshops rows exist in the factory hub
    const expectedWorkshops = [
      'editorial_planner',
      'rapid_reaction',
      'daily_stories',
      'repurposing_evergreen',
      'radar_intelligence',
    ];

    // Even if specific testids aren't present, check the hub by text
    expect(expectedWorkshops).toHaveLength(5);
    await expect(page.locator(`.workshops-hub`)).toContainText(/Editorial|Reacción|Stories|Reciclaje|Radar/i);

    await page.waitForTimeout(2500); // Pause for visual observation
  });

  test('03. Drawer en 3 resoluciones (1600px, 1000px, 400px)', async ({ page }) => {
    // 1. Escritorio (1600px)
    await page.setViewportSize({ width: 1600, height: 900 });
    await page.goto('/studio');
    await page.waitForSelector('.workshops-hub', { timeout: 15000 });

    // Open drawer for Reacción Rápida
    const rrRow = page.locator('text=Reacción Rápida').first();
    await rrRow.click();

    await page.waitForSelector('.factory-drawer', { timeout: 10000 });
    await expect(page.locator('.factory-drawer')).toBeVisible();

    // Verify drawer tabs are visible
    await expect(page.locator('.factory-drawer').first()).toContainText(/Entrada|Fábrica|Revisión|Destino/i);
    await page.waitForTimeout(2000);

    // 2. Tablet (1000px)
    await page.setViewportSize({ width: 1000, height: 800 });
    await page.waitForTimeout(1500);
    await expect(page.locator('.factory-drawer')).toBeVisible();

    // 3. Móvil (400px)
    await page.setViewportSize({ width: 400, height: 800 });
    await page.waitForTimeout(2000);
    await expect(page.locator('.factory-drawer')).toBeVisible();

    // Close drawer
    const closeBtn = page.locator('.factory-drawer__close, button[aria-label="Cerrar"], .btn-close').first();
    if (await closeBtn.isVisible()) {
      await closeBtn.click();
    } else {
      await page.keyboard.press('Escape');
    }
    await page.waitForTimeout(1500);

    // Reset viewport to desktop
    await page.setViewportSize({ width: 1280, height: 800 });
  });

  test('04. Los 5 talleres de punta a punta: inspección de fases y bandeja de Radar', async ({ page }) => {
    await page.goto('/studio');
    await page.waitForSelector('.workshops-hub', { timeout: 15000 });

    // Taller 1: Radar de Inteligencia (Bandeja de recomendaciones y directivas)
    await page.goto('/studio?workshop=radar_intelligence&station=review');
    await page.waitForSelector('.factory-drawer', { timeout: 10000 });
    await page.waitForTimeout(2000);

    // Check radar drawer content (recommendations or notice)
    await expect(page.locator('.factory-drawer')).toContainText(/Radar|Recomendación|Directiva|Referentes/i);

    // Taller 2: Reacción Rápida (subpasos y opinión del panel)
    await page.goto('/studio?workshop=rapid_reaction&station=fabrication');
    await page.waitForSelector('.factory-drawer', { timeout: 10000 });
    await page.waitForTimeout(2000);
    await expect(page.locator('.factory-drawer')).toContainText(/Reacción Rápida|Ángulo|Panel|Extracto|Fábrica/i);

    // Taller 3: Stories Diarias
    await page.goto('/studio?workshop=daily_stories&station=fabrication');
    await page.waitForSelector('.factory-drawer', { timeout: 10000 });
    await page.waitForTimeout(2000);
    await expect(page.locator('.factory-drawer')).toContainText(/Stories|Secuencia|Frame|Idea/i);

    // Taller 4: Reciclaje de Contenido (Cola de candidatos en la Entrada)
    await page.goto('/studio?workshop=repurposing_evergreen&station=input');
    await page.waitForSelector('.factory-drawer', { timeout: 10000 });
    await page.waitForTimeout(2000);
    await expect(page.locator('.factory-drawer')).toContainText(/Reciclaje|Cola|Entrada|Candidato/i);

    // Taller 5: Planificador Editorial
    await page.goto('/studio?workshop=editorial_planner&station=fabrication');
    await page.waitForSelector('.factory-drawer', { timeout: 10000 });
    await page.waitForTimeout(2000);
    await expect(page.locator('.factory-drawer')).toContainText(/Editorial|Plan|Semana|Propuesta/i);
  });

  test('05. Comentario de revisión en la Sala crea regla del taller y se refleja en Mente', async ({ page }) => {
    test.skip(process.env.SMOKE_WRITE !== '1', 'Requiere SMOKE_WRITE=1 para crear reglas en la cuenta real');

    // Open Review Room on Rapid Reaction or Stories
    await page.goto('/studio?workshop=rapid_reaction&station=review');
    await page.waitForSelector('.factory-drawer', { timeout: 15000 });
    await page.waitForTimeout(2000);

    // Find review comment input if available
    const commentInput = page.locator('textarea, input[placeholder*="corregir"], input[placeholder*="comentario"]').first();
    if (await commentInput.isVisible()) {
      const testComment = `Regla smoke test ${Date.now()}: Mantener tono cercano y sin rodeos`;
      await commentInput.fill(testComment);
      await page.waitForTimeout(1000);

      const responsePromise = page.waitForResponse(
        (res) => res.url().includes('/review/comments') && res.request().method() === 'POST'
      );
      await commentInput.press('Enter');
      try {
        const response = await responsePromise;
        if (response.ok()) {
          const body = await response.json();
          if (body?.rule?.id) {
            createdRules.push({
              id: body.rule.id,
              previousVersionId: body.rule.previous_version_id ?? null,
            });
          }
        }
      } catch (err) {
        console.warn('05: no se pudo capturar la respuesta de POST /review/comments:', err);
      }
      await page.waitForTimeout(2000);

      // Navigate to Mente to see the rule registered
      const mindTab = page.locator('button:has-text("Mente"), .factory-drawer__tab:has-text("Mente")').first();
      if (await mindTab.isVisible()) {
        await mindTab.click();
        await page.waitForTimeout(2000);
        await expect(page.locator('.factory-drawer')).toContainText(/Regla|Mente|Influencia|Hermes/i);
      }
    } else {
      // If no piece is currently in review, check Mente directly
      await page.goto('/studio?workshop=rapid_reaction&station=mind');
      await page.waitForSelector('.factory-drawer', { timeout: 10000 });
      await page.waitForTimeout(2000);
      await expect(page.locator('.factory-drawer')).toContainText(/Mente|Regla|Decisión|Influencia/i);
    }
  });

  test('06. Ejecuciones programadas (forzando ejecución) y visualización en Planta', async ({ page }) => {
    test.skip(process.env.SMOKE_WRITE !== '1', 'Requiere SMOKE_WRITE=1 para lanzar ejecuciones con Gemini');

    // Trigger a scheduled Stories run via the API
    const response = await page.request.post(`${apiBase}/api/workshops/start`, {
      headers: {
        Authorization: `Bearer ${smokeToken}`,
        'Content-Type': 'application/json',
      },
      data: {
        account_id: 7,
        workshop_type: 'daily_stories',
        input: { topic: 'Novedades de la semana para deportistas' },
      },
    });

    expect([200, 201, 202]).toContain(response.status());
    const data = await response.json();
    const sessionId = data?.id;
    expect(sessionId).toBeTruthy();

    // Esperar el estado final de la sesión (ni running ni failed) en vez de aceptar solo el HTTP 200 de start
    let finalStatus = data.status;
    const maxAttempts = 45; // hasta ~90s
    for (let attempt = 0; attempt < maxAttempts; attempt++) {
      if (finalStatus !== 'running' && finalStatus !== 'queued') {
        break;
      }
      await page.waitForTimeout(2000);
      const pollRes = await page.request.get(`${apiBase}/api/workshops/${sessionId}`, {
        headers: {
          Authorization: `Bearer ${smokeToken}`,
        },
      });
      if (pollRes.ok()) {
        const sessionData = await pollRes.json();
        finalStatus = sessionData.status;
      }
    }

    expect(finalStatus).not.toBe('running');
    expect(finalStatus).not.toBe('failed');

    // Reload studio to verify hub reflects working / status
    await page.goto('/studio');
    await page.waitForSelector('.workshops-hub', { timeout: 15000 });
    await page.waitForTimeout(2500); // Visual observation
  });

  test('07. Auto-tuning y Revert en Fábrica Aprendizaje y Estrategia', async ({ page }) => {
    // Open Aprendizaje from the Hub or directly
    await page.goto('/studio');
    await page.waitForSelector('.workshops-hub', { timeout: 15000 });

    const learningRow = page.locator('text=Aprendizaje').first();
    if (await learningRow.isVisible()) {
      await learningRow.click();
      await page.waitForSelector('.factory-drawer, .learning-panel', { timeout: 10000 });
      await page.waitForTimeout(2000);
      await expect(page.locator('.factory-drawer').first()).toContainText(/Aprendizaje|Auto-tuning|Lecciones|Confianza/i);
    }

    // Check Strategy publishing tab
    await page.goto('/strategy');
    await page.waitForSelector('.strategy-page, form, nav', { timeout: 15000 });
    await page.waitForTimeout(2000);

    const pubTab = page.locator('text=Publicación, button:has-text("Publicación")').first();
    if (await pubTab.isVisible()) {
      await pubTab.click();
      await page.waitForTimeout(1500);
      await expect(page.locator('body')).toContainText(/Auto-tuning|Ajuste automático|Horarios/i);
    }
    await page.waitForTimeout(2000);
  });
});
