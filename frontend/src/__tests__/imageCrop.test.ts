import { describe, test, expect, vi, afterEach } from 'vitest';
import { CENTERED_FRAMING, computeCropRect, cropImageFile } from '../utils/imageCrop';

const FEED = 4 / 5;

describe('computeCropRect (specs/zonas-seguras, encuadre)', () => {
  test('imagen apaisada: cubre todo el alto, centrada', () => {
    expect(computeCropRect(2000, 1000, FEED, CENTERED_FRAMING)).toEqual({ sx: 600, sy: 0, sw: 800, sh: 1000 });
  });

  test('imagen muy vertical: cubre todo el ancho, centrada', () => {
    expect(computeCropRect(1000, 2000, FEED, CENTERED_FRAMING)).toEqual({ sx: 0, sy: 375, sw: 1000, sh: 1250 });
  });

  test('zoom 2 recorta la mitad en cada eje alrededor del centro', () => {
    expect(computeCropRect(2000, 1000, FEED, { zoom: 2, x: 0.5, y: 0.5 })).toEqual({ sx: 800, sy: 250, sw: 400, sh: 500 });
  });

  test('desplazar a los extremos llega al borde sin salirse', () => {
    expect(computeCropRect(2000, 1000, FEED, { zoom: 1, x: 0, y: 0.5 }).sx).toBe(0);
    expect(computeCropRect(2000, 1000, FEED, { zoom: 1, x: 1, y: 0.5 }).sx).toBe(1200);
  });

  test('zoom menor que 1 (dejaría bandas vacías) se trata como 1', () => {
    expect(computeCropRect(2000, 1000, FEED, { zoom: 0.2, x: 0.5, y: 0.5 })).toEqual({ sx: 600, sy: 0, sw: 800, sh: 1000 });
  });

  test('zoom se limita a 4 y la posición a 0–1', () => {
    expect(computeCropRect(2000, 1000, FEED, { zoom: 10, x: -3, y: 7 })).toEqual({ sx: 0, sy: 750, sw: 200, sh: 250 });
  });
});

describe('cropImageFile', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  const stubCanvas = () => {
    const drawImage = vi.fn();
    const sizes: Array<[number, number, string | undefined]> = [];
    vi.stubGlobal('createImageBitmap', vi.fn().mockResolvedValue({ width: 2000, height: 1000, close: vi.fn() }));
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ drawImage } as never);
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(function (
      this: HTMLCanvasElement,
      cb: BlobCallback,
      type?: string,
    ) {
      sizes.push([this.width, this.height, type]);
      cb(new Blob(['x'], { type }));
    });
    return { drawImage, sizes };
  };

  const png = () => new File(['x'], 'foto.png', { type: 'image/png' });

  test('Post: JPEG 1080×1350 con el recorte centrado', async () => {
    const { drawImage, sizes } = stubCanvas();

    const out = await cropImageFile(png(), 'feed', CENTERED_FRAMING);

    expect(out.name).toBe('foto.jpg');
    expect(out.type).toBe('image/jpeg');
    expect(sizes).toEqual([[1080, 1350, 'image/jpeg']]);
    expect(drawImage.mock.calls[0].slice(1)).toEqual([600, 0, 800, 1000, 0, 0, 1080, 1350]);
  });

  test.each(['reel', 'story'] as const)('%s: salida 1080×1920', async (kind) => {
    const { sizes } = stubCanvas();

    await cropImageFile(png(), kind, CENTERED_FRAMING);

    expect(sizes).toEqual([[1080, 1920, 'image/jpeg']]);
  });

  test('un vídeo se devuelve sin modificar', async () => {
    stubCanvas();
    const video = new File(['x'], 'clip.mp4', { type: 'video/mp4' });

    await expect(cropImageFile(video, 'reel', CENTERED_FRAMING)).resolves.toBe(video);
  });

  test('si el navegador no puede decodificar la imagen, devuelve el original', async () => {
    vi.stubGlobal('createImageBitmap', vi.fn().mockRejectedValue(new Error('formato no soportado')));
    const heic = new File(['x'], 'foto.heic', { type: 'image/heic' });

    await expect(cropImageFile(heic, 'feed', CENTERED_FRAMING)).resolves.toBe(heic);
  });

  test('si el recorte falla al generar el JPEG, no se sube la imagen sin recortar en silencio', async () => {
    stubCanvas();
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((cb: BlobCallback) => cb(null));

    await expect(cropImageFile(png(), 'feed', CENTERED_FRAMING)).rejects.toThrow();
  });
});
