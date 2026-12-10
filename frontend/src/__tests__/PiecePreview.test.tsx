import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect } from 'vitest';
import { PiecePreview } from '../components/studio/PiecePreview';
import type { CarouselSlide, BeatsResponse, ReelHookCandidate } from '../types';

describe('PiecePreview Component (AD-16 / Spec: Revisar piezas)', () => {
  describe('Carrusel', () => {
    const disorderedSlides: CarouselSlide[] = [
      {
        index: 2,
        role: 'idea',
        text: 'La consistencia supera al talento en creación de contenido.',
        word_count: 9,
      },
      {
        index: 0,
        role: 'cover',
        text: 'Domina Instagram en 3 pasos',
        word_count: 5,
      },
      {
        index: 1,
        role: 'stake',
        text: 'La mayoría de creadores abandonan antes de los 3 meses.',
        word_count: 9,
      },
    ];

    test('renderiza las láminas en orden de index aunque lleguen desordenadas', () => {
      render(
        <PiecePreview
          format="carousel"
          slides={disorderedSlides}
        />
      );

      const slideElements = screen.getAllByTestId('piece-preview-slide');
      expect(slideElements).toHaveLength(3);

      // Verificamos el orden según el index (0 -> 1 -> 2)
      expect(slideElements[0]).toHaveTextContent('Domina Instagram en 3 pasos');
      expect(slideElements[1]).toHaveTextContent('La mayoría de creadores abandonan antes de los 3 meses.');
      expect(slideElements[2]).toHaveTextContent('La consistencia supera al talento en creación de contenido.');
    });

    test('muestra el rol, el texto y las palabras ("N palabras") en cada lámina de carrusel', () => {
      render(
        <PiecePreview
          format="carousel"
          piece={{
            slides: [
              { index: 0, role: 'cover', text: 'Portada breve y directa', word_count: 4 },
              { index: 1, role: 'cta', text: 'Guarda esta guía', word_count: 3 },
            ],
          }}
        />
      );

      // Portada
      expect(screen.getByText(/portada/i)).toBeInTheDocument();
      expect(screen.getByText('Portada breve y directa')).toBeInTheDocument();
      expect(screen.getByText('4 palabras')).toBeInTheDocument();

      // CTA / Cierre
      expect(screen.getByText(/llamada a la acción|cierre|cta/i)).toBeInTheDocument();
      expect(screen.getByText('Guarda esta guía')).toBeInTheDocument();
      expect(screen.getByText('3 palabras')).toBeInTheDocument();
    });

    test('obtiene las láminas desde contentStructure si se proporciona', () => {
      render(
        <PiecePreview
          format="carousel"
          contentStructure={{
            slides: [
              { index: 0, role: 'cover', text: 'Slide desde content_structure', word_count: 4 },
            ],
          }}
        />
      );

      expect(screen.getByText('Slide desde content_structure')).toBeInTheDocument();
      expect(screen.getByText('4 palabras')).toBeInTheDocument();
    });
  });

  describe('Reel', () => {
    const mockHooks: ReelHookCandidate[] = [
      { text: 'Gancho principal seleccionado para el reel', score: 92 },
      { text: 'Segundo gancho descartado', score: 70 },
    ];

    const mockBeats: BeatsResponse = {
      beats: [
        { label: 'Escena 1 - Gancho', text: 'Detén el scroll ahora mismo', start_s: 0, end_s: 3, duration_s: 3 },
        { label: 'Escena 2 - Desarrollo', text: 'Aquí está la estrategia que nadie te cuenta', start_s: 3, end_s: 8, duration_s: 5 },
        { label: 'Escena 3 - CTA final', text: 'Comenta GUIA para recibir el PDF', start_s: 8, end_s: 12, duration_s: 4 },
      ],
      total_s: 12,
      loops_to_hook: false,
    };

    const mockOnScreenText = [
      'Texto en pantalla 1: Atención',
      'Texto en pantalla 2: 3 Pasos Clave',
    ];

    test('renderiza el gancho elegido (el primero de hooks), escenas de beats en orden y textos en pantalla', () => {
      render(
        <PiecePreview
          format="reel"
          piece={{
            hooks: mockHooks,
            beats: mockBeats,
            on_screen_text: mockOnScreenText,
          }}
        />
      );

      // Gancho elegido (primer hook)
      expect(screen.getByText('Gancho principal seleccionado para el reel')).toBeInTheDocument();
      expect(screen.queryByText('Segundo gancho descartado')).not.toBeInTheDocument();

      // Escenas en orden
      const sceneElements = screen.getAllByTestId('piece-preview-beat');
      expect(sceneElements).toHaveLength(3);
      expect(sceneElements[0]).toHaveTextContent('Escena 1 - Gancho');
      expect(sceneElements[0]).toHaveTextContent('Detén el scroll ahora mismo');
      expect(sceneElements[1]).toHaveTextContent('Escena 2 - Desarrollo');
      expect(sceneElements[2]).toHaveTextContent('Escena 3 - CTA final');

      // Textos en pantalla
      expect(screen.getByText('Texto en pantalla 1: Atención')).toBeInTheDocument();
      expect(screen.getByText('Texto en pantalla 2: 3 Pasos Clave')).toBeInTheDocument();
    });

    test('obtiene hooks, beats y textos en pantalla desde contentStructure si se proporciona', () => {
      render(
        <PiecePreview
          format="reel"
          contentStructure={{
            hooks: [{ text: 'Gancho desde structure', score: 88 }],
            beats: {
              beats: [{ label: 'Escena única', text: 'Todo en un beat', start_s: 0, end_s: 5, duration_s: 5 }],
              total_s: 5,
              loops_to_hook: false,
            },
            on_screen_text: ['Texto overlay structure'],
          }}
        />
      );

      expect(screen.getByText('Gancho desde structure')).toBeInTheDocument();
      expect(screen.getByText('Escena única')).toBeInTheDocument();
      expect(screen.getByText('Texto overlay structure')).toBeInTheDocument();
    });
  });

  describe('Casos vacíos y no aplicables', () => {
    test('sin slides en carrusel no pinta nada ni lanza error', () => {
      const { container } = render(
        <PiecePreview format="carousel" piece={{ slides: [] }} />
      );
      expect(container.firstChild).toBeNull();
    });

    test('sin beats en reel no pinta nada ni lanza error', () => {
      const { container } = render(
        <PiecePreview format="reel" piece={{ hooks: [] }} />
      );
      expect(container.firstChild).toBeNull();
    });

    test('con formato post o story no pinta nada ni rompe', () => {
      const { container: containerPost } = render(
        <PiecePreview format="post" piece={{ caption: 'Post normal' }} />
      );
      expect(containerPost.firstChild).toBeNull();

      const { container: containerStory } = render(
        <PiecePreview format="story" piece={{ frames: [{ index: 0, text: 'Frame' }] }} />
      );
      expect(containerStory.firstChild).toBeNull();
    });

    test('sin props o con payload nulo no lanza error y no renderiza nada', () => {
      const { container: c1 } = render(<PiecePreview />);
      expect(c1.firstChild).toBeNull();

      const { container: c2 } = render(<PiecePreview piece={null} />);
      expect(c2.firstChild).toBeNull();
    });
  });
});

describe('PiecePreview — zonas seguras (specs/zonas-seguras)', () => {
  const reelPiece = {
    hooks: [{ text: 'Gancho elegido', score: 90 }],
    beats: { beats: [{ label: 'Escena 1', text: 'Hola', start_s: 0, end_s: 3, duration_s: 3 }], total_s: 3, loops_to_hook: false },
  };
  const carouselSlides: CarouselSlide[] = [
    { index: 0, role: 'cover', text: 'Portada', word_count: 1 },
    { index: 1, role: 'cta', text: 'Cierre', word_count: 1 },
  ];

  test('estado inicial: apagadas en Reel y en carrusel, con el interruptor visible', () => {
    const { unmount } = render(<PiecePreview format="reel" piece={reelPiece} />);
    expect(screen.getByLabelText(/Zonas seguras/i)).toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
    unmount();

    render(<PiecePreview format="carousel" slides={carouselSlides} />);
    expect(screen.getByLabelText(/Zonas seguras/i)).toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
  });

  test('Reel: el interruptor activa y desactiva las zonas (arriba, abajo y lateral)', () => {
    render(<PiecePreview format="reel" piece={reelPiece} />);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'reel');
    expect(screen.getByTestId('safe-zone-top')).toBeInTheDocument();
    expect(screen.getByTestId('safe-zone-bottom')).toBeInTheDocument();
    expect(screen.getByTestId('safe-zone-right')).toBeInTheDocument();
    expect(screen.getByText('Gancho elegido')).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
  });

  test('carrusel (Feed): el interruptor dibuja el marco 4:5 sobre cada lámina', () => {
    render(<PiecePreview format="carousel" slides={carouselSlides} />);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));

    const overlays = screen.getAllByTestId('safe-zone-overlay');
    expect(overlays).toHaveLength(carouselSlides.length);
    overlays.forEach((o) => expect(o).toHaveAttribute('data-kind', 'feed'));
    expect(screen.getAllByTestId('safe-zone-feed-frame')).toHaveLength(carouselSlides.length);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
  });
});
