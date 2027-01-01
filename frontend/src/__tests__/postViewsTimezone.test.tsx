import { render, screen } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import MediaLightbox from '../components/media/MediaLightbox';
import PostDetailModal from '../components/posts/PostDetailModal';
import type { Post } from '../types';
import { toDatetimeLocalValue, fromWallClock, formatInZones } from '../utils/timezone';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'test-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn().mockResolvedValue(null), post: vi.fn(), putForm: vi.fn(), delete: vi.fn(), getUrl: (p: string) => p },
  ApiError: class ApiError extends Error {},
}));

describe('Vistas secundarias con zonas horarias (AD-6, AD-9, AD-10)', () => {
  const sampleIso = '2026-10-14T18:00:00Z';

  test('formatInZones muestra fecha/hora en la zona principal y secundaria', () => {
    const formatted = formatInZones(sampleIso, {
      primary: 'Europe/Madrid',
      secondary: 'Asia/Kuching',
    });
    // Miércoles 14 a las 20:00 Madrid y Jueves 15 a las 02:00 Kuching
    expect(formatted).toContain('14 · 20:00 Madrid');
    expect(formatted).toContain('15 · 02:00 Kuching');
  });

  test('toDatetimeLocalValue inicializa el input en la hora de pared de la cuenta', () => {
    // Para 18:00 UTC con cuenta en Europe/Madrid (UTC+2) -> "2026-10-14T20:00"
    const localVal = toDatetimeLocalValue(sampleIso, 'Europe/Madrid');
    expect(localVal).toBe('2026-10-14T20:00');

    // Para 18:00 UTC con cuenta en Asia/Kuching (UTC+8) -> "2026-10-15T02:00"
    const kuchingVal = toDatetimeLocalValue(sampleIso, 'Asia/Kuching');
    expect(kuchingVal).toBe('2026-10-15T02:00');
  });

  test('fromWallClock convierte el valor editado de pared a UTC ISO al guardar', () => {
    // El usuario selecciona 2026-10-14 20:00 en Madrid -> debe guardarse como 18:00 UTC
    const dateInput = new Date(2026, 9, 14, 20, 0, 0);
    const utcIso = fromWallClock(dateInput, 'Europe/Madrid');
    expect(utcIso).toBe('2026-10-14T18:00:00.000Z');

    // Cruzando el cambio de horario (26-oct-2026 20:00 Madrid, CET UTC+1) -> 19:00 UTC
    const dstDateInput = new Date(2026, 9, 26, 20, 0, 0);
    const dstUtcIso = fromWallClock(dstDateInput, 'Europe/Madrid');
    expect(dstUtcIso).toBe('2026-10-26T19:00:00.000Z');
  });

  test('MediaLightbox muestra fecha en la zona cuando se proporciona la zona de la cuenta', () => {
    const testPost: Post = {
      id: 53946,
      user_id: 'u1',
      content: 'Contenido test',
      media_url: 'https://s.test/photo.jpg',
      post_type: 'post',
      status: 'scheduled',
      scheduled_at: sampleIso,
      created_at: '2026-10-01T10:00:00Z',
    };

    render(
      <MediaLightbox
        posts={[testPost]}
        startIndex={0}
        onClose={vi.fn()}
        onDetails={vi.fn()}
        zonesFor={() => ({ primary: 'Europe/Madrid', secondary: 'Asia/Kuching' })}
      />
    );

    expect(screen.getByTestId('media-lightbox')).toBeInTheDocument();
    expect(screen.getByTestId('lightbox-date')).toHaveTextContent('Mié 14 · 20:00 Madrid · Jue 15 · 02:00 Kuching');
  });

  test('PostDetailModal muestra la fecha en la zona principal y la secundaria de la cuenta', () => {
    const testPost: Post = {
      id: 53946,
      user_id: 'u1',
      content: 'Contenido test',
      media_url: null,
      post_type: 'post',
      status: 'scheduled',
      scheduled_at: sampleIso,
      created_at: '2026-10-01T10:00:00Z',
    };

    render(
      <PostDetailModal
        show
        onHide={vi.fn()}
        post={testPost}
        zones={{ primary: 'Europe/Madrid', secondary: 'Asia/Kuching' }}
      />
    );

    const clocks = screen.getByTestId('detail-clocks');
    expect(clocks).toHaveTextContent('Madrid, publica');
    expect(clocks).toHaveTextContent('20:00');
    expect(clocks).toHaveTextContent('mié 14 oct');
    expect(clocks).toHaveTextContent('Kuching, tú');
    expect(clocks).toHaveTextContent('02:00');
    expect(clocks).toHaveTextContent('jue 15 oct');
    expect(document.querySelector('.pdm-meta')?.textContent ?? '').not.toContain('Programada');
  });

  test.each([
    ['published', false, 'Publicada'],
    ['scheduled', false, 'Programada'],
    ['failed', false, 'No publicada'],
    ['publish_uncertain', false, 'Sin confirmar'],
    ['sent_to_telegram', false, 'Enviada a Telegram'],
    ['draft', true, 'Propuesta por revisar'],
    ['sequence_done', false, 'Publicada'],
  ])('MediaLightbox muestra el estado "%s" con su glifo y etiqueta "%s"', (status, isAi, expectedLabel) => {
    const testPost: Post = {
      id: 53949,
      user_id: 'u1',
      content: 'Contenido test',
      media_url: 'https://s.test/photo.jpg',
      post_type: 'post',
      status: status as Post['status'],
      is_ai_generated: isAi,
      scheduled_at: sampleIso,
      created_at: '2026-10-01T10:00:00Z',
    };

    render(
      <MediaLightbox
        posts={[testPost]}
        startIndex={0}
        onClose={vi.fn()}
        onDetails={vi.fn()}
      />
    );

    expect(screen.getByText(expectedLabel)).toBeInTheDocument();
  });
});
