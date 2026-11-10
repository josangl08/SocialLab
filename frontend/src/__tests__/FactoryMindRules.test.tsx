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

describe('FactoryMind Rules and Influences Loading (AD-17)', () => {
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

  const mockMindSummary = {
    rapid_reaction: {
      latest: null,
      influences: {
        directives: [{ id: 'dir-1', title: 'Priorizar ganchos cuantitativos' }],
        lessons: [{ id: 'les-1', title: 'Evitar tecnicismos en economía' }],
        rules: [],
      },
      influence_counts: { directive: 1, lesson: 1 },
      rule_count: 2,
    },
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('FactoryMind sin props rules ni influences carga las reglas desde la API con su etiqueta de taller ("Global" si workshop_type es nulo) y muestra títulos en lo que la influye', async () => {
    vi.mocked(workshopsApi.listRules).mockResolvedValueOnce(mockRules);
    vi.mocked(workshopsApi.getMind).mockResolvedValueOnce(mockMindSummary);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({ data: [], meta: { total: 0, limit: 20 } });

    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    // Verifica que se consultan las reglas por API al no pasarse por props
    await waitFor(() => {
      expect(workshopsApi.listRules).toHaveBeenCalledWith(1, expect.anything());
    });

    // Ambas reglas se renderizan
    expect(await screen.findByText('Ganchos con cifra en primera línea')).toBeInTheDocument();
    expect(screen.getByText('Tono profesional sin tecnicismos')).toBeInTheDocument();

    // Etiqueta de taller ("Reacción Rápida") para la regla del taller y "Global" para workshop_type = null
    expect(screen.getByText(/Reacción Rápida/i)).toBeInTheDocument();
    expect(screen.getByText(/Global/i)).toBeInTheDocument();

    // "Lo que la influye" muestra los títulos, no solo los IDs
    expect(await screen.findByText('Priorizar ganchos cuantitativos')).toBeInTheDocument();
    expect(screen.getByText('Evitar tecnicismos en economía')).toBeInTheDocument();
    expect(screen.queryByText('dir-1')).toBeNull();
  });

  test('Desactivar muestra el error si la API falla y no la marca inactiva', async () => {
    vi.mocked(workshopsApi.listRules).mockResolvedValueOnce(mockRules);
    vi.mocked(workshopsApi.getMind).mockResolvedValueOnce(mockMindSummary);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({ data: [], meta: { total: 0, limit: 20 } });
    vi.mocked(workshopsApi.deactivateRule).mockRejectedValueOnce(new Error('Fallo al desactivar la regla'));

    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Ganchos con cifra en primera línea');

    const deactivateButtons = screen.getAllByRole('button', { name: /Desactivar/i });
    expect(deactivateButtons.length).toBeGreaterThanOrEqual(1);

    // Intentar desactivar la primera regla
    fireEvent.click(deactivateButtons[0]);

    // Llama a workshopsApi.deactivateRule
    await waitFor(() => {
      expect(workshopsApi.deactivateRule).toHaveBeenCalledWith(101);
    });

    // Muestra el error
    expect(await screen.findByText(/Fallo al desactivar la regla/i)).toBeInTheDocument();

    // No la marca inactiva: el botón Desactivar sigue presente para esa regla
    const remainingButtons = screen.getAllByRole('button', { name: /Desactivar/i });
    expect(remainingButtons.length).toBe(deactivateButtons.length);
  });

  test('Desactivar una regla exitosamente llama a workshopsApi.deactivateRule y la marca inactiva', async () => {
    vi.mocked(workshopsApi.listRules).mockResolvedValueOnce(mockRules);
    vi.mocked(workshopsApi.getMind).mockResolvedValueOnce(mockMindSummary);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({ data: [], meta: { total: 0, limit: 20 } });
    vi.mocked(workshopsApi.deactivateRule).mockResolvedValueOnce({ success: true });

    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Ganchos con cifra en primera línea');

    const deactivateButtons = screen.getAllByRole('button', { name: /Desactivar/i });
    const initialCount = deactivateButtons.length;

    fireEvent.click(deactivateButtons[0]);

    await waitFor(() => {
      expect(workshopsApi.deactivateRule).toHaveBeenCalledWith(101);
    });

    // Tras desactivar con éxito, el botón de desactivar de esa regla desaparece o se marca inactiva
    await waitFor(() => {
      const currentButtons = screen.queryAllByRole('button', { name: /Desactivar/i });
      expect(currentButtons.length).toBe(initialCount - 1);
    });
  });
});
