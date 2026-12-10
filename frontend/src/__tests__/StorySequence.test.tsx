import { render, screen, fireEvent, within } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import StorySequence from '../components/studio/StorySequence';
import { contentApi } from '../api/content';

vi.mock('../api/content', () => ({
  contentApi: { generateStory: vi.fn() },
}));

vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {
    detail: string;
    constructor(_status: number, detail: string) {
      super(detail);
      this.detail = detail;
    }
  },
}));

describe('StorySequence', () => {
  beforeEach(() => vi.clearAllMocks());

  test('genera y muestra los frames en orden con su sticker', async () => {
    vi.mocked(contentApi.generateStory).mockResolvedValue({
      frames: [
        { index: 1, role: 'warmup', text: '¿Café o té?', sticker: 'poll', sticker_payload: { question: '¿Qué tomas?', options: ['Café', 'Té'] } },
        { index: 2, role: 'questions', text: 'Pregúntame lo que quieras', sticker: 'question' },
        { index: 3, role: 'dm', text: 'Escríbeme RUTINA por DM', sticker: 'dm_cta' },
      ],
    });
    render(<StorySequence accountId={7} />);

    fireEvent.change(screen.getByLabelText(/Tema de las Stories/i), { target: { value: 'Mañanas' } });
    fireEvent.click(screen.getByRole('button', { name: /Generar Stories del día/i }));

    const list = await screen.findByRole('list', { name: /Secuencia de Stories/i });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent('Encuesta');
    expect(items[0]).toHaveTextContent('¿Qué tomas? · Café / Té');
    expect(items[1]).toHaveTextContent('Caja de preguntas');
    expect(items[2]).toHaveTextContent('Llamada al DM');
    expect(contentApi.generateStory).toHaveBeenCalledWith({ account_id: 7, topic: 'Mañanas' });
  });

  test('sin tema no envía topic (el backend usa la campaña del mes)', async () => {
    vi.mocked(contentApi.generateStory).mockResolvedValue({ frames: [] });
    render(<StorySequence accountId={7} />);
    fireEvent.click(screen.getByRole('button', { name: /Generar Stories del día/i }));
    expect(contentApi.generateStory).toHaveBeenCalledWith({ account_id: 7, topic: undefined });
    expect(await screen.findByRole('button', { name: /Generar Stories del día/i })).toBeEnabled();
  });

  test('deshabilitado sin cuenta', () => {
    render(<StorySequence accountId={null} />);
    expect(screen.getByRole('button', { name: /Generar Stories del día/i })).toBeDisabled();
  });

  test('acepta y renderiza secuencia recibida desde prop sin llamar a la API', () => {
    const sequence = [
      { index: 1, role: 'warmup', text: 'Story inicial desde taller', sticker: 'none' as const },
      { index: 2, role: 'climax', text: 'Story secundaria', sticker: 'link' as const, sticker_payload: { url: 'https://example.com' } },
    ];
    render(<StorySequence accountId={7} sequence={sequence} />);

    expect(screen.queryByRole('button', { name: /Generar Stories del día/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Tema de las Stories/i)).not.toBeInTheDocument();

    const list = screen.getByRole('list', { name: /Secuencia de Stories/i });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('Story inicial desde taller');
    expect(items[1]).toHaveTextContent('Story secundaria');
    expect(contentApi.generateStory).not.toHaveBeenCalled();
  });
});

describe('StorySequence — zonas seguras (specs/zonas-seguras)', () => {
  const frames = [
    { index: 1, role: 'warmup', text: 'Uno', sticker: 'poll' },
    { index: 2, role: 'questions', text: 'Dos', sticker: 'question' },
    { index: 3, role: 'dm', text: 'Tres', sticker: 'dm_cta' },
  ] as const;

  test('apagadas por defecto; el interruptor marca arriba de cada fotograma y se puede apagar', () => {
    render(<StorySequence accountId={7} sequence={[...frames]} />);

    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    const overlays = screen.getAllByTestId('safe-zone-overlay');
    expect(overlays).toHaveLength(3);
    overlays.forEach((o) => expect(o).toHaveAttribute('data-kind', 'story'));
    expect(screen.getAllByTestId('safe-zone-top')).toHaveLength(3);
    expect(screen.queryByTestId('safe-zone-bottom')).not.toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-right')).not.toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: /Secuencia de Stories/i })).getAllByRole('listitem')).toHaveLength(3);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
  });

  test('sin fotogramas no hay interruptor', () => {
    render(<StorySequence accountId={7} />);
    expect(screen.queryByLabelText(/Zonas seguras/i)).not.toBeInTheDocument();
  });
});
