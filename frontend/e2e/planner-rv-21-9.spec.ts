/**
 * E2E — Hallazgos de la RV 21.8 (bloque 21.9).
 *
 * Pruebas adversariales desde specs/ (`planner-workspace`, `calendar-image-previews`,
 * `story-sequences`) y los bocetos aprobados:
 * (a) Mes a 768 px: la fila de una secuencia con icono, número, estado, hora y casco
 *     de Billy no corta nada (el casco no queda recortado).
 * (b) Hoja «Estilo de la Story N»: la casilla «Elegir automáticamente» sin marcar
 *     se ve vacía y clara (no oscura/rellena por `color-scheme: dark`).
 * (c) A 375 y 768 px miden ≥ 44 px de alto:
 *     - detalle: Cerrar, Editar pieza, Eliminar, Abrir en Stories, Analizar comentarios;
 *     - selector de Drive de la propuesta: Cerrar;
 *     - propuesta semanal: Aprobar semana, Rechazar propuesta, Guardar hora,
 *       Cambiar imagen, Regenerar texto, Cambiar formato, Omitir pieza;
 *     - editor a 768 px: desplegable de cuenta de Instagram.
 * (d) Etiqueta «Zonas seguras» legible (contraste ≥ 4,5:1) sobre oscuro en `/studio?mode=piece`.
 * (e) Con el detalle abierto, Tab y Mayús+Tab no salen del diálogo y al cerrarlo
 *     el foco vuelve a la pieza que lo abrió.
 * (f) La foto desplegada de la propuesta semanal pide una miniatura de 480 px (no 160).
 */

import { test, expect, type Locator, type Page, type Route } from '@playwright/test';

const API = 'http://localhost:8000';
const ACCOUNT_TZ = 'Asia/Kuala_Lumpur';
const NOW_ISO = '2026-12-15T10:00:00+08:00';

const PORTRAIT_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="400"><rect width="320" height="400" fill="#4b6cb7"/></svg>';
const STORY_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="360" height="640"><rect width="360" height="640" fill="#2c3e50"/></svg>';

const POSTS = [
  // Día 18 dic: 2 piezas para que aparezcan filas (.sl-mosaic-line) a 768 px.
  // La secuencia lleva icono + número (3) + estado + hora + casco de Billy.
  {
    id: 961,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Secuencia propuesta por Billy en día compartido',
    media_url: 'https://example.com/s961.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'scheduled',
    scheduled_at: '2026-12-18T14:30:00+08:00',
    publication_date: null,
    created_at: '2026-12-10T10:00:00+08:00',
    is_ai_generated: true,
    content_structure: {
      topic: 'Mercado matinal',
      frames: [
        { index: 1, role: 'hook', text: 'Pantalla 1', rendered_url: 'https://example.com/s961-1.jpg', state: 'pending' },
        { index: 2, role: 'body', text: 'Pantalla 2', rendered_url: 'https://example.com/s961-2.jpg', state: 'pending' },
        { index: 3, role: 'cta', text: 'Pantalla 3', rendered_url: 'https://example.com/s961-3.jpg', state: 'pending' },
      ],
    },
  },
  {
    id: 962,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Publicación publicada del mismo día',
    media_url: 'https://example.com/p962.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-18T19:00:00+08:00',
    created_at: '2026-12-10T09:00:00+08:00',
    is_ai_generated: false,
  },
  // Pieza publicada separada para abrir detalle, editar y comprobar botones + foco
  {
    id: 963,
    user_id: 'u1',
    instagram_account_id: 1,
    content: 'Publicación de prueba para comprobar el detalle y el foco',
    media_url: 'https://example.com/p963.jpg',
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-20T18:00:00+08:00',
    created_at: '2026-12-12T09:00:00+08:00',
    is_ai_generated: false,
  },
];

const SEQUENCE = {
  id: 133016,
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
        text: 'El mercado de Satok abre antes del amanecer. Los primeros puestos huelen a café.',
        sticker: 'none',
        media_type: 'image',
        source_url: 'https://example.com/story-1-src.jpg',
        rendered_url: 'https://example.com/story-1.jpg',
        layout: 'title',
        applied_layout: 'title',
        state: 'pending',
      },
    ],
  },
};

const PROPOSAL = {
  id: 'prop-21-9',
  account_id: 1,
  week_start: '2026-12-14',
  status: 'pending_approval',
  slots: [
    {
      day: 'Wednesday',
      post_id: 970,
      post_type: 'post',
      theme: 'Café de especialidad',
      caption: 'Propuesta de ejemplo para revisar imagen y botones táctiles.',
      image_id: 'drive-img-1',
      media_url: 'https://example.com/prop-970.jpg',
      scheduled_at: '2026-12-16T18:00:00+08:00',
    },
  ],
};

const DRIVE_FILES = [
  { id: 'drive-img-1', name: 'cafe-1.jpg', mime_type: 'image/jpeg' },
  { id: 'drive-img-2', name: 'cafe-2.jpg', mime_type: 'image/jpeg' },
];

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

async function mockApi(
  page: Page,
  options?: {
    proposals?: typeof PROPOSAL[];
    onThumbnailUrl?: (url: string) => void;
  },
) {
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
            telegram_chat_id: '12345',
          },
        ],
      });
    }
    if (p === '/api/posts') return route.fulfill({ json: POSTS });
    if (/^\/api\/posts\/\d+$/.test(p)) {
      const id = Number(p.split('/').pop());
      const found = POSTS.find(item => item.id === id);
      return route.fulfill({
        json: {
          ...(found ?? POSTS[0]),
          post_metrics: null,
          story_metrics: null,
          sequence_metrics: null,
        },
      });
    }
    if (/^\/content\/comments\/\d+\/triage$/.test(p)) {
      return route.fulfill({
        json: { source: 'unavailable', unavailable_reason: 'api_error', comments: [] },
      });
    }
    if (/^\/api\/posts\/\d+\/thumbnail$/.test(p)) {
      options?.onThumbnailUrl?.(url.toString());
      return route.fulfill({ contentType: 'image/svg+xml', body: PORTRAIT_SVG });
    }
    if (p === '/api/stories') {
      return route.fulfill({ json: { active: [], sequences: [SEQUENCE], week: [] } });
    }
    if (p === '/api/drive/images') {
      return route.fulfill({ json: DRIVE_FILES });
    }
    if (/^\/api\/drive\/files\/.+\/image$/.test(p)) {
      return route.fulfill({ contentType: 'image/svg+xml', body: PORTRAIT_SVG });
    }
    if (p === '/api/agent/campaign') {
      return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
    }
    if (p === '/api/agent/proposals') {
      return route.fulfill({ json: options?.proposals ?? [] });
    }
    if (p === '/api/agent/runs') return route.fulfill({ json: [] });
    if (p === '/api/content/hook-formulas') return route.fulfill({ json: [] });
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
}

async function expectTouchHeight(locator: Locator, label: string, min = 44) {
  await expect(locator, `Debe existir «${label}»`).toBeVisible();
  const box = await locator.boundingBox();
  expect(box, `Sin caja para «${label}»`).not.toBeNull();
  expect(
    box!.height,
    `«${label}» debe medir ≥ ${min} px de alto (actual: ${box!.height.toFixed(1)} px)`,
  ).toBeGreaterThanOrEqual(min);
}

test.describe('RV 21.8 — regresiones y accesibilidad (bloque 21.9)', () => {
  // (a) Mes a 768 px: fila de secuencia con icono, número, estado, hora y casco sin recorte
  test('(a) 768×1024: la fila de una secuencia con icono, número, estado, hora y casco no corta nada', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 1024 });
    await mockApi(page);
    await page.goto('/planner');
    await expect(page.getByRole('heading', { level: 1, name: 'Planner' })).toBeVisible();

    const line = page.getByTestId('mosaic-line-961');
    await expect(line).toBeVisible();

    const report = await line.evaluate(el => {
      const rect = el.getBoundingClientRect();
      const svg = el.querySelector('svg');
      const count = el.querySelector('.sl-mosaic-line-count');
      const st = el.querySelector('.sl-mosaic-st');
      const time = el.querySelector('.sl-mosaic-line-time');
      const by = el.querySelector('.sl-mosaic-by');

      const inspect = (node: Element | null) => {
        if (!node) return null;
        const r = node.getBoundingClientRect();
        const style = getComputedStyle(node);
        return {
          visible: style.display !== 'none' && style.visibility !== 'hidden' && r.width > 0 && r.height > 0,
          left: r.left,
          right: r.right,
          width: r.width,
        };
      };

      const parts = {
        icon: inspect(svg),
        count: inspect(count),
        status: inspect(st),
        time: inspect(time),
        helmet: inspect(by),
      };

      const clipped = Object.entries(parts)
        .filter(([, p]) => p?.visible && (p.left < rect.left - 1 || p.right > rect.right + 1))
        .map(([name, p]) => `${name} (${p!.left.toFixed(1)}–${p!.right.toFixed(1)} fuera de ${rect.left.toFixed(1)}–${rect.right.toFixed(1)})`);

      return {
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
        parts,
        clipped,
      };
    });

    expect(report.parts.icon?.visible, 'Falta el icono de secuencia').toBe(true);
    expect(report.parts.count?.visible, 'Falta el número de pantallas').toBe(true);
    expect(report.parts.status?.visible, 'Falta el glifo de estado').toBe(true);
    expect(report.parts.time?.visible, 'Falta la hora a 768 px').toBe(true);
    expect(report.parts.helmet?.visible, 'Falta el casco de Billy a 768 px').toBe(true);
    expect(
      report.scrollWidth,
      `La fila de la secuencia desborda horizontalmente (${report.scrollWidth} > ${report.clientWidth})`,
    ).toBeLessThanOrEqual(report.clientWidth + 1);
    expect(
      report.clipped,
      `Elementos cortados en la fila de la secuencia a 768 px: ${report.clipped.join(', ')}`,
    ).toEqual([]);
  });

  // (b) Hoja «Estilo de la Story N»: casilla «Elegir automáticamente» sin marcar vacía y clara
  test('(b) la casilla «Elegir automáticamente» sin marcar se ve vacía y clara', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockApi(page);
    await page.goto('/planner');
    await page.getByRole('tab', { name: 'Stories' }).click();
    await page.getByRole('button', { name: /Estilo de la Story 1/i }).click();

    const dialog = page.getByRole('dialog', { name: /Estilo de la Story 1/i });
    await expect(dialog).toBeVisible();

    const checkbox = dialog.getByRole('checkbox', { name: /Elegir automáticamente/i });
    await expect(checkbox).not.toBeChecked();

    const colorScheme = await checkbox.evaluate(el => getComputedStyle(el).colorScheme);
    expect(
      colorScheme,
      `La casilla no debe heredar color-scheme: dark (actual: «${colorScheme}»)`,
    ).not.toBe('dark');

    // Además comprobamos que el centro pintado del control sin marcar sea claro, no un cuadro oscuro relleno
    const pngBase64 = (await checkbox.screenshot()).toString('base64');
    const centerLuminance = await page.evaluate(async b64 => {
      const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
      const blob = new Blob([bytes], { type: 'image/png' });
      const bitmap = await createImageBitmap(blob);
      const canvas = document.createElement('canvas');
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
      const ctx = canvas.getContext('2d');
      if (!ctx) return -1;
      ctx.drawImage(bitmap, 0, 0);
      const cx = Math.floor(bitmap.width / 2);
      const cy = Math.floor(bitmap.height / 2);
      const data = ctx.getImageData(cx, cy, 1, 1).data;
      return 0.2126 * data[0] + 0.7152 * data[1] + 0.0722 * data[2];
    }, pngBase64);

    expect(
      centerLuminance,
      `El interior de la casilla sin marcar se ve oscuro (luminancia ${centerLuminance.toFixed(1)} < 180)`,
    ).toBeGreaterThanOrEqual(180);
  });

  // (c) Alturas mínimas de 44 px a 375 y 768 px
  for (const vp of [
    { name: '375×812', width: 375, height: 812 },
    { name: '768×1024', width: 768, height: 1024 },
  ]) {
    test(`(c) ${vp.name}: controles del detalle, selector de Drive, propuesta y editor miden ≥ 44 px`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await mockApi(page, { proposals: [PROPOSAL] });
      await page.goto('/planner');
      await expect(page.getByRole('heading', { level: 1, name: 'Planner' })).toBeVisible();

      // 1) Propuesta semanal + selector de Drive
      await expect(page.getByRole('button', { name: 'Rechazar propuesta' })).toBeVisible();
      await expectTouchHeight(page.getByRole('button', { name: 'Rechazar propuesta' }), 'Rechazar propuesta');
      await expectTouchHeight(page.getByRole('button', { name: 'Aprobar semana' }), 'Aprobar semana');

      // Abrir la pieza de la propuesta
      await page.locator('.wpp-day-box--slot').first().click();
      await expectTouchHeight(page.getByRole('button', { name: 'Guardar hora' }), 'Guardar hora');
      await expectTouchHeight(page.getByRole('button', { name: 'Cambiar imagen' }), 'Cambiar imagen');
      await expectTouchHeight(page.getByRole('button', { name: 'Regenerar texto' }), 'Regenerar texto');
      await expectTouchHeight(page.getByRole('button', { name: 'Cambiar formato' }), 'Cambiar formato');
      await expectTouchHeight(page.getByRole('button', { name: 'Omitir pieza' }), 'Omitir pieza');

      // Abrir selector de Drive de la propuesta
      await page.getByRole('button', { name: 'Cambiar imagen' }).click();
      const drivePicker = page.locator('.wpp-img-picker');
      await expect(drivePicker).toBeVisible();
      await expectTouchHeight(drivePicker.getByRole('button', { name: 'Cerrar' }), 'Cerrar (selector de Drive)');
      await drivePicker.getByRole('button', { name: 'Cerrar' }).click();

      // 2) Detalle de una secuencia: Abrir en Stories
      await page.getByRole('tab', { name: 'Piezas' }).click();
      await page.locator('.sl-post-card', { hasText: 'Secuencia propuesta por Billy' }).click();
      let dialog = page.getByRole('dialog', { name: 'Detalle de la pieza' });
      await expect(dialog).toBeVisible();
      await expectTouchHeight(dialog.getByRole('button', { name: 'Cerrar' }), 'Cerrar (detalle secuencia)');
      await expectTouchHeight(dialog.getByRole('button', { name: 'Abrir en Stories' }), 'Abrir en Stories');
      await dialog.getByRole('button', { name: 'Cerrar' }).click();

      // 3) Detalle de una publicada: Editar pieza, Eliminar, Analizar comentarios
      await page.locator('.sl-post-card', { hasText: 'Publicación de prueba para comprobar el detalle' }).click();
      dialog = page.getByRole('dialog', { name: 'Detalle de la pieza' });
      await expect(dialog).toBeVisible();
      await expectTouchHeight(dialog.getByRole('button', { name: 'Cerrar' }), 'Cerrar (detalle publicada)');
      await expectTouchHeight(dialog.getByRole('button', { name: 'Editar pieza' }), 'Editar pieza');
      await expectTouchHeight(dialog.getByRole('button', { name: 'Eliminar' }), 'Eliminar');

      const triage = dialog.getByTestId('comment-triage-panel');
      await triage.locator('summary').click();
      await expectTouchHeight(
        dialog.getByRole('button', { name: 'Analizar comentarios' }),
        'Analizar comentarios',
      );

      // 4) Editor (desplegable de cuenta de Instagram)
      await dialog.getByRole('button', { name: 'Editar pieza' }).click();
      const accountSelect = page.getByLabel('Cuenta de Instagram');
      await expectTouchHeight(accountSelect, 'Cuenta de Instagram (editor)');
    });
  }

  // (d) «Zonas seguras» legible sobre oscuro en /studio?mode=piece
  test('(d) «Zonas seguras» tiene contraste ≥ 4,5:1 sobre fondo oscuro en /studio?mode=piece', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockApi(page);
    await page.goto('/studio?mode=piece');

    const fileInput = page.locator('input[type="file"]').first();
    await expect(fileInput).toBeAttached();
    await fileInput.setInputFiles({
      name: 'pieza.svg',
      mimeType: 'image/svg+xml',
      buffer: Buffer.from(PORTRAIT_SVG),
    });

    const label = page.locator('.media-safe-zone-preview .safe-zone-toggle__label').first();
    await expect(label).toBeVisible();

    const contrast = await label.evaluate(el => {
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

      const layers: Array<[number, number, number, number]> = [];
      let base: [number, number, number] = [11, 17, 32];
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
      contrast.ratio,
      `«Zonas seguras» no es legible sobre oscuro: ${contrast.ratio.toFixed(2)}:1 (fg=${contrast.fg}, bg=${contrast.bg})`,
    ).toBeGreaterThanOrEqual(4.5);
  });

  // (e) Con el detalle abierto, Tab y Mayús+Tab no salen del diálogo y al cerrarlo el foco vuelve a la pieza
  test('(e) el foco se queda dentro del detalle con Tab y Mayús+Tab y vuelve a la pieza al cerrar', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockApi(page);
    await page.goto('/planner');
    await page.getByRole('tab', { name: 'Piezas' }).click();

    const trigger = page.locator('.sl-post-card', { hasText: 'Publicación de prueba para comprobar el detalle' });
    await trigger.focus();
    await trigger.click();

    const dialog = page.getByRole('dialog', { name: 'Detalle de la pieza' });
    await expect(dialog).toBeVisible();

    // Avanzar con Tab 12 veces: nunca debe salir del diálogo
    for (let i = 0; i < 12; i++) {
      await page.keyboard.press('Tab');
      const inside = await page.evaluate(() => {
        const dlg = document.querySelector('[role="dialog"]');
        return Boolean(dlg && document.activeElement && dlg.contains(document.activeElement));
      });
      expect(inside, `Tab #${i + 1} sacó el foco fuera del detalle`).toBe(true);
    }

    // Retroceder con Mayús+Tab 12 veces: nunca debe salir del diálogo
    for (let i = 0; i < 12; i++) {
      await page.keyboard.press('Shift+Tab');
      const inside = await page.evaluate(() => {
        const dlg = document.querySelector('[role="dialog"]');
        return Boolean(dlg && document.activeElement && dlg.contains(document.activeElement));
      });
      expect(inside, `Shift+Tab #${i + 1} sacó el foco fuera del detalle`).toBe(true);
    }

    // Al cerrar con Escape, el foco vuelve a la tarjeta que abrió el detalle
    await page.keyboard.press('Escape');
    await expect(dialog).not.toBeVisible();
    await expect(trigger, 'Al cerrar el detalle, el foco debe volver a la pieza que lo abrió').toBeFocused();
  });

  // (f) La foto desplegada de la propuesta semanal pide miniatura de 480 px (no 160)
  test('(f) la foto de la pieza desplegada en la propuesta semanal pide miniatura de 480 px', async ({ page }) => {
    const requestedThumbUrls: string[] = [];
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockApi(page, {
      proposals: [PROPOSAL],
      onThumbnailUrl: url => requestedThumbUrls.push(url),
    });
    await page.goto('/planner');

    // Esperar a que cargue la miniatura de la tarjeta de día
    const dayThumb = page.locator('.wpp-day-thumb').first();
    await dayThumb.scrollIntoViewIfNeeded();
    await expect(dayThumb).not.toHaveAttribute('src', /^data:image\/gif/, { timeout: 5000 });

    await page.locator('.wpp-day-box--slot').first().click();
    const detailImg = page.locator('.wpp-detail-thumb');
    await expect(detailImg).toBeVisible();
    await detailImg.scrollIntoViewIfNeeded();
    // Esperar a que AuthImage (loading="lazy") dispare su fetch y resuelva la imagen real
    await expect(detailImg).not.toHaveAttribute('src', /^data:image\/gif/, { timeout: 5000 });
    await expect
      .poll(() => requestedThumbUrls.filter(u => u.includes('/api/posts/970/thumbnail')).length)
      .toBeGreaterThan(0);

    const post970Requests = requestedThumbUrls.filter(u => u.includes('/api/posts/970/thumbnail'));
    expect(
      post970Requests.some(u => u.includes('size=160')),
      `No debe pedir miniatura de 160 px para la foto desplegada: ${post970Requests.join(', ')}`,
    ).toBe(false);
    expect(
      post970Requests.every(u => u.includes('size=480')),
      `La foto desplegada debe pedir size=480 (peticiones: ${post970Requests.join(', ')})`,
    ).toBe(true);
  });
});
