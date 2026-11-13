import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import { FabricationZone } from '../components/studio/zones/FabricationZone';
import type { WorkshopSession } from '../types';

// Forma real del paso Plan: día y formato en inglés (los usa la Producción)
const editorialSession = {
  id: '1',
  workshop_type: 'editorial_planner',
  status: 'paused',
  stage: 'fabrication',
  substeps: [
    {
      id: 1,
      step_key: 'plan',
      status: 'review',
      payload: {
        slots: [
          { day: 'Monday', time: '20:00', content_type: 'carousel', topic: 'A', pillar: 'P' },
          { day: 'Friday', time: '21:00', content_type: 'story', topic: 'B', pillar: 'P' },
        ],
      },
    },
  ],
} as unknown as WorkshopSession;

const rapidSession = {
  id: '2',
  workshop_type: 'rapid_reaction',
  status: 'paused',
  stage: 'fabrication',
  substeps: [
    {
      id: 10,
      step_key: 'angles',
      status: 'review',
      payload: { best: [{ format: 'carousel', angle: 'Guía paso a paso' }], chosen: 0 },
    },
  ],
} as unknown as WorkshopSession;

describe('Editor del plan en español', () => {
  test('día y formato se leen en español y se guardan con la clave en inglés', () => {
    const onContinue = vi.fn();
    render(<FabricationZone session={editorialSession} onContinue={onContinue} />);

    const days = screen.getAllByRole('combobox', { name: 'Día' });
    const formats = screen.getAllByRole('combobox', { name: 'Formato' });
    expect((days[0] as HTMLSelectElement).selectedOptions[0].textContent).toBe('Lunes');
    expect((formats[0] as HTMLSelectElement).selectedOptions[0].textContent).toBe('Carrusel');
    expect((days[1] as HTMLSelectElement).selectedOptions[0].textContent).toBe('Viernes');
    expect(screen.queryByDisplayValue('Monday')).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('carousel')).not.toBeInTheDocument();

    fireEvent.change(days[0], { target: { value: 'Wednesday' } });
    fireEvent.change(formats[0], { target: { value: 'reel' } });
    fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));

    const sent = onContinue.mock.calls[0][0] as { slots: Record<string, unknown>[] };
    expect(sent.slots[0]).toMatchObject({ day: 'Wednesday', content_type: 'reel' });
  });

  test('cada slot se llama "Pieza N" y sus botones hablan de piezas', () => {
    render(<FabricationZone session={editorialSession} onContinue={vi.fn()} />);

    expect(screen.getByText('Pieza 1')).toBeInTheDocument();
    expect(screen.queryByText(/Slot/)).not.toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Quitar pieza' })).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /slot/i })).not.toBeInTheDocument();
  });

  test('el formato del ángulo de Reacción Rápida se lee en español', () => {
    render(<FabricationZone session={rapidSession} onContinue={vi.fn()} />);

    expect(screen.getByText('Carrusel')).toBeInTheDocument();
    expect(screen.queryByText('carousel')).not.toBeInTheDocument();
  });
});
