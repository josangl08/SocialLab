import { render } from '@testing-library/react';
import { describe, test, expect } from 'vitest';
import { verbFor, type DecisionSummary } from '../components/studio/mind/types';
import { ExpedienteCard } from '../components/studio/mind/ExpedienteCard';
import { DecisionOrbit } from '../components/studio/mind/DecisionOrbit';

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver = ResizeObserverMock;

describe('Verbos en español para decisiones de talleres (AD-17 / 7.79)', () => {
  const baseDecision: Omit<DecisionSummary, 'id' | 'decision_type'> = {
    confidence_score: 0.85,
    rationale: 'Razón de prueba para la decisión',
    status: 'active',
    created_at: '2026-11-06T10:00:00Z',
    target_label: 'Objetivo',
    applied_rule_labels: ['Regla de prueba'],
    tool_args: {},
  };

  describe('verbFor función pura', () => {
    test('rapid_panel devuelve "Consultó al panel" y nunca la clave cruda', () => {
      const verb = verbFor('rapid_panel');
      expect(verb).not.toBe('rapid_panel');
      expect(verb).not.toContain('_');
      expect(verb).toBe('Consultó al panel');
    });

    test('stories_sequence devuelve "Creó la secuencia" y nunca la clave cruda', () => {
      const verb = verbFor('stories_sequence');
      expect(verb).not.toBe('stories_sequence');
      expect(verb).not.toContain('_');
      expect(verb).toBe('Creó la secuencia');
    });

    test('repurposing_piece devuelve "Reformuló la pieza" y nunca la clave cruda', () => {
      const verb = verbFor('repurposing_piece');
      expect(verb).not.toBe('repurposing_piece');
      expect(verb).not.toContain('_');
      expect(verb).toBe('Reformuló la pieza');
    });
  });

  describe('ExpedienteCard', () => {
    test('muestra "Consultó al panel" para rapid_panel y no muestra "rapid_panel"', () => {
      const decision: DecisionSummary = {
        ...baseDecision,
        id: 101,
        decision_type: 'rapid_panel',
      };
      const { container } = render(<ExpedienteCard decision={decision} />);
      const verbEl = container.querySelector('.exp-verb');
      expect(verbEl).not.toBeNull();
      expect(verbEl?.textContent).toBe('Consultó al panel');
      expect(container.textContent).not.toContain('rapid_panel');
    });

    test('muestra "Creó la secuencia" para stories_sequence y no muestra "stories_sequence"', () => {
      const decision: DecisionSummary = {
        ...baseDecision,
        id: 102,
        decision_type: 'stories_sequence',
      };
      const { container } = render(<ExpedienteCard decision={decision} />);
      const verbEl = container.querySelector('.exp-verb');
      expect(verbEl).not.toBeNull();
      expect(verbEl?.textContent).toBe('Creó la secuencia');
      expect(container.textContent).not.toContain('stories_sequence');
    });

    test('muestra "Reformuló la pieza" para repurposing_piece y no muestra "repurposing_piece"', () => {
      const decision: DecisionSummary = {
        ...baseDecision,
        id: 103,
        decision_type: 'repurposing_piece',
      };
      const { container } = render(<ExpedienteCard decision={decision} />);
      const verbEl = container.querySelector('.exp-verb');
      expect(verbEl).not.toBeNull();
      expect(verbEl?.textContent).toBe('Reformuló la pieza');
      expect(container.textContent).not.toContain('repurposing_piece');
    });
  });

  describe('DecisionOrbit', () => {
    test('muestra "Consultó al panel" en el anillo de la Órbita para rapid_panel', () => {
      const decision: DecisionSummary = {
        ...baseDecision,
        id: 201,
        decision_type: 'rapid_panel',
      };
      const { container } = render(<DecisionOrbit decision={decision} />);
      const verbEl = container.querySelector('.decision-orbit__verb');
      expect(verbEl).not.toBeNull();
      expect(verbEl?.textContent).toBe('Consultó al panel');
      expect(container.textContent).not.toContain('rapid_panel');
    });

    test('muestra "Creó la secuencia" en el anillo de la Órbita para stories_sequence', () => {
      const decision: DecisionSummary = {
        ...baseDecision,
        id: 202,
        decision_type: 'stories_sequence',
      };
      const { container } = render(<DecisionOrbit decision={decision} />);
      const verbEl = container.querySelector('.decision-orbit__verb');
      expect(verbEl).not.toBeNull();
      expect(verbEl?.textContent).toBe('Creó la secuencia');
      expect(container.textContent).not.toContain('stories_sequence');
    });

    test('muestra "Reformuló la pieza" en el anillo de la Órbita para repurposing_piece', () => {
      const decision: DecisionSummary = {
        ...baseDecision,
        id: 203,
        decision_type: 'repurposing_piece',
      };
      const { container } = render(<DecisionOrbit decision={decision} />);
      const verbEl = container.querySelector('.decision-orbit__verb');
      expect(verbEl).not.toBeNull();
      expect(verbEl?.textContent).toBe('Reformuló la pieza');
      expect(container.textContent).not.toContain('repurposing_piece');
    });
  });
});
