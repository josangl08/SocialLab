import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { InputZone } from '../components/studio/zones/InputZone';
import { ExpedienteCard } from '../components/studio/mind/ExpedienteCard';
import { verbFor, type DecisionSummary } from '../components/studio/mind/types';
import { apiClient } from '../api/client';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getQueue: vi.fn().mockResolvedValue([]),
    patchQueue: vi.fn().mockResolvedValue({}),
  },
}));

const panelDecision: DecisionSummary = {
  id: 1,
  decision_type: 'editorial_panel',
  confidence_score: 0.61,
  // Forma real guardada por el paso Panel
  rationale: 'Monday: Panel 5.7/10: Pasaría de largo | Tuesday: Panel 6.7/10: Lo guardaría',
  status: 'active',
  created_at: '2026-11-13T07:53:18Z',
  target_label: null,
  applied_rule_labels: [],
  tool_args: {},
};

describe('Textos del Editorial (smoke 2026-11-13 (3))', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('la razón del panel se ve con una línea por día, sin " | "', () => {
    render(<ExpedienteCard decision={panelDecision} />);

    expect(screen.getByText('lun · 5.7/10 · Pasaría de largo')).toBeInTheDocument();
    expect(screen.getByText('mar · 6.7/10 · Lo guardaría')).toBeInTheDocument();
    expect(screen.queryByText(/\|/)).not.toBeInTheDocument();
  });

  test('las decisiones del plan se leen en español', () => {
    expect(verbFor('editorial_plan_slot')).toBe('Planificó una pieza');
  });

  test('la Entrada concuerda en singular: "1 pieza", "1 hueco libre", "1 foto"', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      week_start: '2026-11-16',
      week_end: '2026-11-22',
      pieces_per_week: 1,
      mix: '1 post',
      days: ['Jueves'],
      free_slots: 1,
      drive_candidates: 1,
    });

    render(<InputZone workshopType="editorial_planner" accountId={1} onStart={vi.fn()} />);

    await waitFor(() => expect(screen.getByText('1 pieza')).toBeInTheDocument());
    expect(screen.getByText('1 hueco libre')).toBeInTheDocument();
    expect(screen.getByText('1 foto')).toBeInTheDocument();
  });
});
