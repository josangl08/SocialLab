import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import PieceEditor from '../components/studio/PieceEditor';
import type { ReelOut, CarouselSlide } from '../types';

vi.mock('../api/content', () => ({
  contentApi: {
    getHookFormulas: () => Promise.resolve([{ id: 1, name: 'Gancho prueba', template: 'Plantilla', best_for: [] }]),
    scoreHook: () => Promise.resolve({ score: 85, feedback: 'Buen gancho' }),
  },
}));

describe('PieceEditor Component', () => {
  const defaultProps = {
    format: 'post' as const,
    onFormatChange: vi.fn(),
    caption: 'Texto de prueba para el post',
    onCaptionChange: vi.fn(),
    mediaFile: null,
    onMediaFileChange: vi.fn(),
    mediaUrl: null,
    scheduledAt: '2026-10-30T10:00',
    onScheduledAtChange: vi.fn(),
    timezone: 'Europe/Madrid',
    secondaryTimezone: null,
    strategyMode: 'personal_storyline' as const,
    hasTelegram: false,
    onSave: vi.fn().mockResolvedValue(undefined),
    loading: false,
    reel: null,
    slides: null,
    onSlidesChange: vi.fn(),
  };

  test('renderiza FormatEditor, QualityInspector y slots origin / inspector', async () => {
    render(
      <PieceEditor
        {...defaultProps}
        origin={<div data-testid="custom-origin">Origen personalizado</div>}
        inspector={<div data-testid="custom-inspector">Inspector personalizado</div>}
      />
    );
    await screen.findByRole('option', { name: /Gancho prueba/i });

    expect(screen.getByTestId('custom-origin')).toHaveTextContent('Origen personalizado');
    expect(screen.getByTestId('custom-inspector')).toHaveTextContent('Inspector personalizado');
    expect(screen.getByDisplayValue('Texto de prueba para el post')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Programar/i })).toBeInTheDocument();
  });

  test('con formato reel y ganchos candidatos: muestra candidatos y al pulsar sustituye la primera línea', async () => {
    const onCaptionChange = vi.fn();
    const mockReel: ReelOut = {
      beats: { beats: [], total_s: 30, loops_to_hook: true },
      hooks: [
        { text: 'Gancho Ganador A', score: 92 },
        { text: 'Gancho Alternativo B', score: 84 },
      ],
      on_screen_text: [],
      caption: '',
      // PieceEditor no lee el informe de calidad del Reel
      report: {} as ReelOut['report'],
    };

    render(
      <PieceEditor
        {...defaultProps}
        format="reel"
        caption={'Gancho Ganador A\nSegunda línea de contenido'}
        onCaptionChange={onCaptionChange}
        reel={mockReel}
      />
    );
    await screen.findByRole('option', { name: /Gancho prueba/i });

    expect(screen.getByRole('group', { name: 'Ganchos candidatos' })).toBeInTheDocument();
    const btnA = screen.getByText('Gancho Ganador A').closest('button');
    const btnB = screen.getByText('Gancho Alternativo B').closest('button');
    expect(btnA).toHaveClass('active');
    expect(btnB).not.toHaveClass('active');

    fireEvent.click(btnB!);
    expect(onCaptionChange).toHaveBeenCalledWith('Gancho Alternativo B\nSegunda línea de contenido');
  });

  test('con formato carousel y slides: renderiza CarouselEditor', async () => {
    const mockSlides: CarouselSlide[] = [
      { index: 1, role: 'cover', text: 'Portada del carrusel', word_count: 3 },
      { index: 2, role: 'idea', text: 'Paso 1 importante', word_count: 3 },
    ];

    render(
      <PieceEditor
        {...defaultProps}
        format="carousel"
        slides={mockSlides}
      />
    );
    await screen.findByRole('option', { name: /Gancho prueba/i });

    expect(screen.getByDisplayValue('Portada del carrusel')).toBeInTheDocument();
  });

  test('en formato post no renderiza ganchos ni CarouselEditor', async () => {
    render(<PieceEditor {...defaultProps} format="post" reel={null} slides={null} />);
    await screen.findByRole('option', { name: /Gancho prueba/i });

    expect(screen.queryByRole('group', { name: 'Ganchos candidatos' })).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/Título de la diapositiva/i)).not.toBeInTheDocument();
  });
});
