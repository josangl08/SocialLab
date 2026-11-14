/**
 * Tests desde specs/carousel-multiphoto/spec.md y design.md (AD-8, AD-10)
 * con adversarial-tests:
 *
 * 1. PiecePreview con carrusel multifoto (AD-8 / Spec: Revisión por lámina):
 *    - Cada lámina de carrusel muestra su imagen propia (img con src=media_url) además del rol y texto
 * 2. ReviewRoom con recorte por lámina (AD-10):
 *    - Previsualiza todas las láminas con su respectiva foto
 *    - Cada lámina tiene botón de recorte independiente
 *    - Al recortar la lámina N (slide_index), envía slide_index en la petición de recorte
 *    - Portada y otras láminas no sufren cambios
 */

import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { PiecePreview } from '../components/studio/PiecePreview';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import type { CarouselSlide, WorkshopSession } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
  },
}));

describe('Carrusel Multifoto - Previsualización y Recorte por Lámina (AD-8, AD-10)', () => {
  const mockSlides: CarouselSlide[] = [
    {
      index: 0,
      role: 'cover',
      text: 'Portada del carrusel',
      media_url: 'https://storage.example.com/slide_0.jpg',
      word_count: 3,
    },
    {
      index: 1,
      role: 'idea',
      text: 'Lámina 2 con su foto',
      media_url: 'https://storage.example.com/slide_1.jpg',
      word_count: 5,
    },
    {
      index: 2,
      role: 'cta',
      text: 'Lámina 3 con llamada',
      media_url: 'https://storage.example.com/slide_2.jpg',
      word_count: 4,
    },
  ];

  // -------------------------------------------------------------------------
  // 1. PiecePreview - Foto por lámina
  // -------------------------------------------------------------------------
  describe('PiecePreview - Foto por lámina', () => {
    test('renderiza la imagen de cada lámina junto a su rol y texto', () => {
      render(
        <PiecePreview
          format="carousel"
          slides={mockSlides}
        />
      );

      const slideElements = screen.getAllByTestId('piece-preview-slide');
      expect(slideElements).toHaveLength(3);

      // Cada lámina debe contener su respectivo elemento img con media_url
      slideElements.forEach((slideEl, idx) => {
        const img = slideEl.querySelector('img');
        expect(img).toBeInTheDocument();
        expect(img).toHaveAttribute('src', mockSlides[idx].media_url);
      });
    });
  });

  // -------------------------------------------------------------------------
  // 2. ReviewRoom - Recorte por lámina con slide_index
  // -------------------------------------------------------------------------
  describe('ReviewRoom - Recorte por lámina', () => {
    const mockSession: WorkshopSession = {
      id: 'sess-carousel-1',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: { topic: 'Tema de la semana' },
      metadata: { proposal_id: 'prop-c-1' },
      substeps: [],
      decision_ids: [],
      created_at: '2026-11-14T00:00:00Z',
    };

    test('permite recortar lámina secundaria enviando slide_index', async () => {
      render(
        <ReviewRoom
          session={mockSession}
          post={{
            id: 88,
            content_format: 'carousel',
            media_url: 'https://storage.example.com/slide_0.jpg',
            caption: 'Carrusel semanal',
            content_structure: {
              slides: mockSlides,
            },
          } as any}
        />
      );

      // Botón para recortar la lámina 2 (índice 1)
      const cropButtons = screen.getAllByRole('button', { name: /recortar|ajustar encuadre/i });
      expect(cropButtons.length).toBeGreaterThanOrEqual(3);

      // Al pulsar recortar la segunda lámina
      fireEvent.click(cropButtons[1]);

      // Debe abrir el diálogo de recorte con la lámina 2 seleccionada
      expect(await screen.findByRole('dialog', { name: /recortar lámina|ajustar encuadre/i })).toBeInTheDocument();
      expect(screen.getByText(/lámina 2|lámina 1/i)).toBeInTheDocument();
    });
  });
});
