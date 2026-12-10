// Porcentajes de la zona que tapa la interfaz de Instagram. Medidos sobre capturas de un
// iPhone 13 (2026-12-10); Meta solo publica la guía cualitativa para anuncios
// (design.md AD-8). Orientativos, no un contrato.
export const SAFE_ZONES = {
  // Dentro del marco 9:16 de la Story solo hay interfaz arriba (progreso, usuario, cerrar);
  // la barra de respuesta queda por debajo del marco.
  story: { top: 8 },
  reel: { top: 11, bottom: 25, right: 12 },
  // Recorte central que muestra la cuadrícula del perfil (3:4) sobre una imagen 4:5.
  feed: { aspect: '3 / 4' },
} as const;

export type SafeZoneKind = 'reel' | 'story' | 'feed';
