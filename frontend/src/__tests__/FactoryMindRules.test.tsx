import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import { workshopsApi } from '../api/workshops';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    listRules: vi.fn(),
    deactivateRule: vi.fn(),
    getMind: vi.fn(),
    listMindDecisions: vi.fn(),
    getMindContextStats: vi.fn(),
    getDecisionContext: vi.fn(),
    overrideDecision: vi.fn(),
    regeneratePieceWithComment: vi.fn(),
  },
}));

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof RO }).ResizeObserver = RO;

describe('FactoryMind Rules and Context Stats Loading (AD-17 / K9)', () => {
  const mockRules = [
    {
      id: 101,
      rule_text: 'Ganchos con cifra en primera línea',
      rule_type: 'hook',
      workshop_type: 'rapid_reaction',
      is_active: true,
    },
    {
      id: 102,
      rule_text: 'Tono profesional sin tecnicismos',
      rule_type: 'tone',
      workshop_type: null,
      is_active: true,
    },
  ];

  const mockContextStats = [
    {
      block_id: 'blk-i1',
      group: 'invest',
      title: 'Priorizar ganchos cuantitativos',
      text: 'Los ganchos con cifras aumentan el guardado.',
      uses: 5,
      good: 4,
      bad: 1,
      decision_ids: [11],
    },
    {
      block_id: 'blk-l1',
      group: 'leccion',
      title: 'Evitar tecnicismos en economía',
      text: 'El lenguaje llano retiene más.',
      uses: 3,
      good: 3,
      bad: 0,
      decision_ids: [11],
    },
    {
      block_id: 'blk-c1',
      group: 'correccion',
      title: 'Ganchos con cifra en primera línea',
      text: 'Empieza cada pieza con un dato concreto.',
      uses: 4,
      good: 3,
      bad: 1,
      decision_ids: [11],
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('FactoryMind sin props carga reglas y estadísticas de contexto, notifica onStats y muestra la vista Contexto', async () => {
    const onStats = vi.fn();
    vi.mocked(workshopsApi.listRules).mockResolvedValueOnce(mockRules);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({
      data: [
        {
          id: 11,
          decision_type: 'rapid_piece',
          confidence_score: null,
          rationale: 'Carrusel con cifra inicial.',
          status: 'active',
          created_at: '2026-11-18T10:00:00Z',
        },
      ],
      meta: { total: 1, limit: 20 },
    });
    vi.mocked(workshopsApi.getMindContextStats).mockResolvedValueOnce({ data: mockContextStats });

    render(<FactoryMind accountId={1} factory="rapid_reaction" onStats={onStats} />);

    await waitFor(() => {
      expect(workshopsApi.listRules).toHaveBeenCalledWith(1, 'rapid_reaction');
      expect(workshopsApi.getMindContextStats).toHaveBeenCalledWith(1, 'rapid_reaction');
    });

    await waitFor(() => {
      expect(onStats).toHaveBeenCalledWith({ decisions: 1, rules: 2 });
    });

    fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));

    expect(await screen.findByText('Priorizar ganchos cuantitativos')).toBeInTheDocument();
    expect(screen.getByText('Evitar tecnicismos en economía')).toBeInTheDocument();
    expect(screen.getByText('Ganchos con cifra en primera línea')).toBeInTheDocument();
  });

  test('onStats descuenta las reglas con is_active=false y solo cuenta las activas', async () => {
    const onStats = vi.fn();
    vi.mocked(workshopsApi.listRules).mockResolvedValueOnce([
      { ...mockRules[0], is_active: true },
      { ...mockRules[1], is_active: false },
    ]);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({ data: [], meta: { total: 0, limit: 20 } });
    vi.mocked(workshopsApi.getMindContextStats).mockResolvedValueOnce({ data: [] });

    render(<FactoryMind accountId={1} factory="rapid_reaction" onStats={onStats} />);

    await waitFor(() => {
      expect(onStats).toHaveBeenCalledWith({ decisions: 0, rules: 1 });
    });
  });

  test('en la vista Contexto, pulsar Filtrar vuelve a Decisiones filtrando las que recibieron ese elemento', async () => {
    vi.mocked(workshopsApi.listRules).mockResolvedValueOnce(mockRules);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({
      data: [
        {
          id: 11,
          decision_type: 'rapid_piece',
          confidence_score: null,
          rationale: 'Carrusel con cifra inicial.',
          status: 'active',
          created_at: '2026-11-18T10:00:00Z',
        },
        {
          id: 12,
          decision_type: 'rapid_extract',
          confidence_score: null,
          rationale: 'Extracto base sin reglas.',
          status: 'active',
          created_at: '2026-11-18T09:00:00Z',
        },
      ],
      meta: { total: 2, limit: 20 },
    });
    vi.mocked(workshopsApi.getMindContextStats).mockResolvedValueOnce({ data: mockContextStats });

    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Extracto base sin reglas.');
    fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));

    await screen.findByText('Ganchos con cifra en primera línea');
    const filterButtons = screen.getAllByRole('button', { name: /^Filtrar$/i });
    fireEvent.click(filterButtons[2]);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /^Decisiones$/i })).toHaveAttribute('aria-pressed', 'true');
    });
    expect(screen.getByText('Carrusel con cifra inicial.')).toBeInTheDocument();
    expect(screen.queryByText('Extracto base sin reglas.')).not.toBeInTheDocument();
  });
});
