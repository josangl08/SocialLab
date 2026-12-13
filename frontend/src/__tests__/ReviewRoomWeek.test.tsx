import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { apiClient } from '../api/client';
import type { WorkshopSession } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn().mockResolvedValue({}),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: ({ caption, saveActions }: { caption?: string; saveActions?: React.ReactNode }) => (
    <div data-testid="piece-editor">
      <span>Editor de Pieza: {caption}</span>
      {saveActions}
    </div>
  ),
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: ({ sequence }: { sequence: unknown[] }) => (
    <div data-testid="story-sequence">
      <span>Secuencia de Stories ({sequence.length} frames)</span>
    </div>
  ),
}));

describe('ReviewRoom Week Navigation and Format Details', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({});
  });
  const create7SlotSession = (): WorkshopSession => ({
    id: 'sess-editorial-7-slots',
    account_id: 1,
    workshop_type: 'editorial_planner',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: {},
    substeps: [
      {
        id: 1,
        session_id: 'sess-editorial-7-slots',
        step_key: 'produce',
        position: 3,
        status: 'done',
        payload: {
          slots: [
            { day: 'Monday', post_id: 11, post_type: 'post', caption: 'Caption Post 1 Lunes', drive_file_id: 'd-1' },
            {
              day: 'Tuesday',
              post_id: 12,
              post_type: 'carousel',
              caption: 'Caption Carrusel Martes',
              drive_file_id: 'd-2',
              slides: [
                { index: 0, role: 'cover', text: 'Portada carrusel martes', word_count: 3 },
                { index: 1, role: 'idea', text: 'Idea 1 carrusel martes', word_count: 4 },
              ],
            },
            {
              day: 'Wednesday',
              post_id: 13,
              post_type: 'reel',
              caption: 'Caption Reel Miércoles',
              drive_file_id: 'd-3',
              hooks: ['Gancho 1 del reel', 'Gancho 2 del reel'],
              beats: ['Beat 1 planteamiento', 'Beat 2 desarrollo'],
            },
            {
              day: 'Thursday',
              post_id: 14,
              post_type: 'story',
              caption: 'Caption Story Jueves',
              drive_file_id: 'd-4',
              frames: [
                { index: 0, text: 'Frame 1 story' },
                { index: 1, text: 'Frame 2 story' },
                { index: 2, text: 'Frame 3 story' },
              ],
            },
            { day: 'Friday', post_id: 15, post_type: 'post', caption: 'Caption Post 2 Viernes', drive_file_id: 'd-5' },
            { day: 'Saturday', post_id: 16, post_type: 'post', caption: 'Caption Post 3 Sábado', drive_file_id: 'd-6' },
            { day: 'Sunday', post_id: 17, post_type: 'story', caption: 'Caption Story Domingo', drive_file_id: 'd-7', frames: [{ index: 0, text: 'Frame dom 1' }] },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-editorial-7-slots',
        step_key: 'control',
        position: 4,
        status: 'done',
        payload: {
          pieces: [
            { post_id: 11, issues: [] },
            { post_id: 12, issues: [] },
            { post_id: 13, issues: [] },
            { post_id: 14, issues: [] },
            { post_id: 15, issues: [] },
            { post_id: 16, issues: [] },
            { post_id: 17, issues: [] },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:05Z',
      },
    ],
    review_comments: [],
    metadata: {},
    created_at: '2026-11-10T10:00:00Z',
    updated_at: '2026-11-10T10:00:00Z',
  });

  test('semana de 7 piezas renderiza la rejilla de semana y detalle de una sola pieza a la vez', async () => {
    const session = create7SlotSession();
    render(<ReviewRoom session={session} accountId={1} />);

    // La vista de semana está presente
    const weekGrid = screen.getByRole('region', { name: /Vista semanal|Semana de revisión/i });
    expect(weekGrid).toBeInTheDocument();

    // El detalle muestra únicamente la pieza seleccionada (primera por defecto)
    expect(screen.getByText('Caption Post 1 Lunes')).toBeInTheDocument();
    expect(screen.queryByText('Caption Post 2 Viernes')).toBeNull();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/17'));
  });

  test('flechas anterior y siguiente navegan entre piezas contiguas sin scroll largo', async () => {
    const session = create7SlotSession();
    render(<ReviewRoom session={session} accountId={1} />);

    const nextBtn = screen.getByRole('button', { name: /Siguiente|siguiente →|→/i });
    const prevBtn = screen.getByRole('button', { name: /Anterior|← anterior|←/i });

    // En la primera pieza, anterior está deshabilitado
    expect(prevBtn).toBeDisabled();

    // Avanzar a la pieza 1 (Martes Carrusel)
    fireEvent.click(nextBtn);
    expect(screen.getByText('Caption Carrusel Martes')).toBeInTheDocument();
    expect(screen.queryByText('Caption Post 1 Lunes')).toBeNull();
    expect(prevBtn).not.toBeDisabled();

    // Retroceder a la pieza 0 (Lunes)
    fireEvent.click(prevBtn);
    expect(screen.getByText('Caption Post 1 Lunes')).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/17'));
  });

  test('atajos de teclado (ArrowRight y ArrowLeft) navegan entre piezas', async () => {
    const session = create7SlotSession();
    render(<ReviewRoom session={session} accountId={1} />);

    // Inicialmente Lunes visible, Martes no visible
    expect(screen.getByText('Caption Post 1 Lunes')).toBeInTheDocument();
    expect(screen.queryByText('Caption Carrusel Martes')).toBeNull();

    // Presionar tecla flecha derecha
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(screen.getByText('Caption Carrusel Martes')).toBeInTheDocument();
    expect(screen.queryByText('Caption Post 1 Lunes')).toBeNull();

    // Presionar tecla flecha izquierda
    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(screen.getByText('Caption Post 1 Lunes')).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/17'));
  });

  test('detalle de carrusel muestra sus láminas al seleccionar esa pieza', async () => {
    const session = create7SlotSession();
    render(<ReviewRoom session={session} accountId={1} />);

    // Inicialmente (Lunes seleccionado), las láminas del carrusel de Martes NO deben verse
    expect(screen.queryByText('Portada carrusel martes')).toBeNull();

    // Navegar a la pieza de carrusel (Martes)
    const nextBtn = screen.getByRole('button', { name: /Siguiente|siguiente →|→/i });
    fireEvent.click(nextBtn);

    expect(screen.getByText('Portada carrusel martes')).toBeInTheDocument();
    expect(screen.getByText('Idea 1 carrusel martes')).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/17'));
  });

  test('detalle de reel muestra hook y beats', async () => {
    const session = create7SlotSession();
    render(<ReviewRoom session={session} accountId={1} />);

    // Navegar dos veces hasta Miércoles (Reel)
    const nextBtn = screen.getByRole('button', { name: /Siguiente|siguiente →|→/i });
    fireEvent.click(nextBtn);
    fireEvent.click(nextBtn);

    expect(screen.getByText('Caption Reel Miércoles')).toBeInTheDocument();
    expect(screen.getByText(/Gancho 1 del reel/i)).toBeInTheDocument();
    expect(screen.getByText(/Beat 1 planteamiento/i)).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/17'));
  });

  test('detalle de story muestra su foto vertical y aviso, sin secuencia de frames ni caption', async () => {
    const session = create7SlotSession();
    render(<ReviewRoom session={session} accountId={1} />);

    // Navegar hasta Jueves (Story, índice 3)
    const nextBtn = screen.getByRole('button', { name: /Siguiente|siguiente →|→/i });
    fireEvent.click(nextBtn);
    fireEvent.click(nextBtn);
    fireEvent.click(nextBtn);

    // No debe renderizar StorySequence ni caption de feed
    expect(screen.queryByTestId('story-sequence')).toBeNull();
    expect(screen.queryByText(/Secuencia de Stories/i)).toBeNull();
    expect(screen.queryByText('Caption Story Jueves')).toBeNull();

    // Debe mostrar el aviso de Instagram
    expect(screen.getByText(/En Instagram se publica solo la foto/i)).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/17'));
  });
});
