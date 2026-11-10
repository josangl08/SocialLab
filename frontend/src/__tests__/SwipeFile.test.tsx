import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { SwipeFile } from '../components/studio/SwipeFile';
import { contentApi } from '../api/content';

vi.mock('../api/content', () => ({
  contentApi: {
    getSwipeFile: vi.fn(),
  },
}));

describe('SwipeFile Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('renders loading state initially', () => {
    vi.mocked(contentApi.getSwipeFile).mockReturnValue(new Promise(() => {}));
    render(<SwipeFile accountId={1} />);
    expect(screen.getByText('Cargando Swipe File...')).toBeInTheDocument();
  });

  test('renders empty state when no items', async () => {
    vi.mocked(contentApi.getSwipeFile).mockResolvedValue({
      items: [],
      by_formula: [],
    });

    render(<SwipeFile accountId={1} />);

    await waitFor(() => {
      expect(
        screen.getByText('No hay ganchos registrados en el Swipe File.')
      ).toBeInTheDocument();
    });
  });

  test('renders error state on API failure', async () => {
    vi.mocked(contentApi.getSwipeFile).mockRejectedValue(new Error('Network Error'));

    render(<SwipeFile accountId={1} />);

    await waitFor(() => {
      expect(screen.getByText('Network Error')).toBeInTheDocument();
    });
  });

  test('renders hooks with outlier multiple, formula, and sends/reach', async () => {
    vi.mocked(contentApi.getSwipeFile).mockResolvedValue({
      items: [
        {
          post_id: 101,
          hook_text: 'Perdí 18.000€ en un contrato con un cliente tóxico',
          formula_id: 3,
          formula_name: 'Pérdida cuantificada',
          outlier_multiple: 5.2,
          sends_per_reach: 0.042,
        },
        {
          post_id: 102,
          hook_text: '3 errores que cometes al presupuestar software',
          formula_id: 1,
          formula_name: 'Lista de errores',
          outlier_multiple: null,
          sends_per_reach: null,
        },
      ],
      by_formula: [
        {
          formula_id: 3,
          formula_name: 'Pérdida cuantificada',
          count: 4,
          avg_outlier: 3.8,
        },
      ],
    });

    render(<SwipeFile accountId={1} />);

    await waitFor(() => {
      expect(screen.getByTestId('swipe-file-panel')).toBeInTheDocument();
    });

    // Header and formula badge
    expect(screen.getByText('Swipe File')).toBeInTheDocument();
    expect(screen.getByText(/Pérdida cuantificada · 4 posts · 3.8×/)).toBeInTheDocument();

    // Hook 1: text, formula, outlier multiple, and sends per reach formatted (4.2%)
    expect(
      screen.getByText('Perdí 18.000€ en un contrato con un cliente tóxico')
    ).toBeInTheDocument();
    expect(screen.getByText('Pérdida cuantificada')).toBeInTheDocument();
    expect(screen.getByText('5.2×')).toBeInTheDocument();
    expect(screen.getByText('4.2%')).toBeInTheDocument();

    // Hook 2: null outlier -> 'Datos insuficientes', null sends/reach -> '—'
    expect(
      screen.getByText('3 errores que cometes al presupuestar software')
    ).toBeInTheDocument();
    expect(screen.getByText('Lista de errores')).toBeInTheDocument();
    expect(screen.getByText('Datos insuficientes')).toBeInTheDocument();
    expect(screen.getByText('—')).toBeInTheDocument();
  });

  test('marks Trial Reels with their 3-second skip rate', async () => {
    vi.mocked(contentApi.getSwipeFile).mockResolvedValue({
      items: [
        {
          post_id: 7,
          hook_text: 'Nadie te cuenta esto del onboarding',
          formula_id: 5,
          formula_name: 'Secreto',
          outlier_multiple: 1.4,
          sends_per_reach: 0.01,
          is_trial: true,
          reels_skip_rate: 38.5,
        },
      ],
      by_formula: [],
    });

    render(<SwipeFile accountId={1} />);

    expect(await screen.findByText(/Trial Reel · salto 3 s: 38.5%/)).toBeInTheDocument();
  });

  test('filters own / competitors / all and marks competitor posts', async () => {
    vi.mocked(contentApi.getSwipeFile).mockImplementation((_id: number, opts?: { source?: string }) =>
      Promise.resolve(opts?.source === 'competitors'
        ? {
            items: [{ post_id: null, hook_text: 'Gancho del referente', formula_name: 'Curiosidad', outlier_multiple: 3,
                      is_competitor: true, reference_username: 'chef_pro', permalink: 'https://instagram.com/p/x' }],
            by_formula: [],
          }
        : { items: [{ post_id: 1, hook_text: 'Mi gancho', outlier_multiple: 1 }], by_formula: [] })
    );

    render(<SwipeFile accountId={1} />);
    expect(await screen.findByText('Mi gancho')).toBeInTheDocument();
    expect(contentApi.getSwipeFile).toHaveBeenLastCalledWith(1, { source: 'own' });

    fireEvent.click(screen.getByRole('button', { name: 'Competencia' }));
    expect(await screen.findByText('@chef_pro')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Gancho del referente' })).toHaveAttribute('href', 'https://instagram.com/p/x');
    expect(contentApi.getSwipeFile).toHaveBeenLastCalledWith(1, { source: 'competitors' });

    fireEvent.click(screen.getByRole('button', { name: 'Todos' }));
    await waitFor(() => expect(contentApi.getSwipeFile).toHaveBeenLastCalledWith(1, { source: 'all' }));
  });

  test('con onPick, el botón Elegir entrega el gancho completo', async () => {
    const onPick = vi.fn();
    vi.mocked(contentApi.getSwipeFile).mockResolvedValue({
      items: [
        {
          post_id: 101,
          hook_text: 'Gancho seleccionable para reutilizar',
          formula_id: 1,
          formula_name: 'Fórmula 1',
          outlier_multiple: 2.5,
        },
      ],
      by_formula: [],
    });

    render(<SwipeFile accountId={1} onPick={onPick} />);
    const pick = await screen.findByRole('button', { name: 'Elegir: Gancho seleccionable para reutilizar' });
    fireEvent.click(pick);

    expect(onPick).toHaveBeenCalledTimes(1);
    expect(onPick).toHaveBeenCalledWith(
      expect.objectContaining({ post_id: 101, hook_text: 'Gancho seleccionable para reutilizar' })
    );
  });

  test('sin onPick no hay botón Elegir', async () => {
    vi.mocked(contentApi.getSwipeFile).mockResolvedValue({
      items: [{ post_id: 101, hook_text: 'Gancho sin selección' }],
      by_formula: [],
    });

    render(<SwipeFile accountId={1} />);
    await screen.findByText('Gancho sin selección');

    expect(screen.queryByRole('button', { name: /^Elegir/ })).not.toBeInTheDocument();
  });

  test('pulsar el enlace del gancho no lo elige', async () => {
    const onPick = vi.fn();
    vi.mocked(contentApi.getSwipeFile).mockResolvedValue({
      items: [
        {
          post_id: 102,
          hook_text: 'Gancho con enlace externo',
          permalink: 'https://instagram.com/p/abc123xyz',
        },
      ],
      by_formula: [],
    });

    render(<SwipeFile accountId={1} onPick={onPick} />);
    const link = await screen.findByRole('link', { name: 'Gancho con enlace externo' });
    fireEvent.click(link);
    fireEvent.keyDown(link, { key: 'Enter' });

    expect(onPick).not.toHaveBeenCalled();
  });
});
