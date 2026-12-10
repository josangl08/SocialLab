import type { SafeZoneKind } from '../components/studio/safeZones';

export interface Framing {
  zoom: number;
  x: number;
  y: number;
}

export interface CropRect {
  sx: number;
  sy: number;
  sw: number;
  sh: number;
}

export const CENTERED_FRAMING: Framing = { zoom: 1, x: 0.5, y: 0.5 };

const MIN_ZOOM = 1;
const MAX_ZOOM = 4;

export function clampFraming(framing: Framing): Framing {
  return {
    zoom: Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, framing.zoom)),
    x: Math.min(1, Math.max(0, framing.x)),
    y: Math.min(1, Math.max(0, framing.y)),
  };
}

/**
 * Calcula el rectángulo de recorte en píxeles de la imagen original para cubrir
 * la proporción `aspect` (ancho/alto) sin dejar bandas vacías.
 */
export function computeCropRect(
  width: number,
  height: number,
  aspect: number,
  framing: Framing,
): CropRect {
  const { zoom, x, y } = clampFraming(framing);
  const imageAspect = width / height;

  const baseW = imageAspect > aspect ? height * aspect : width;
  const baseH = imageAspect > aspect ? height : width / aspect;

  const sw = baseW / zoom;
  const sh = baseH / zoom;
  const sx = (width - sw) * x;
  const sy = (height - sh) * y;

  return { sx, sy, sw, sh };
}

function outputSizeForKind(kind: SafeZoneKind): { width: number; height: number; aspect: number } {
  if (kind === 'feed') {
    return { width: 1080, height: 1350, aspect: 4 / 5 };
  }
  return { width: 1080, height: 1920, aspect: 9 / 16 };
}

function toJpegFileName(name: string): string {
  const stripped = name.replace(/\.[^.]+$/, '');
  return `${stripped || 'media'}.jpg`;
}

/**
 * Recorta una imagen al encuadre elegido y la exporta en JPEG (1080×1350 o 1080×1920).
 * Si no es imagen o el navegador no puede decodificarla, devuelve el archivo original.
 */
export async function cropImageFile(
  file: File,
  kind: SafeZoneKind,
  framing: Framing,
): Promise<File> {
  if (!file.type.startsWith('image/') || typeof createImageBitmap !== 'function') {
    return file;
  }

  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
  } catch {
    return file;
  }

  const { width, height, aspect } = outputSizeForKind(kind);
  const { sx, sy, sw, sh } = computeCropRect(bitmap.width, bitmap.height, aspect, framing);

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  if (!ctx) {
    bitmap.close?.();
    throw new Error('No se ha podido preparar el recorte de la imagen.');
  }

  try {
    ctx.drawImage(bitmap, sx, sy, sw, sh, 0, 0, width, height);
  } finally {
    bitmap.close?.();
  }

  const blob = await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(
      (result) => {
        if (result) {
          resolve(result);
        } else {
          reject(new Error('No se ha podido exportar la imagen recortada.'));
        }
      },
      'image/jpeg',
      0.92,
    );
  });

  return new File([blob], toJpegFileName(file.name), { type: 'image/jpeg' });
}
