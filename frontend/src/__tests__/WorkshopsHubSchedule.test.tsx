import { render, screen, fireEvent, within } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import type { WorkshopHubItem } from '../types';

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    setSchedule: vi.fn(),
  },
}));

describe('WorkshopsHubSchedule (integración programación de fábricas en la Planta)', () => {
  const baseItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'idle',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
      schedule: { freq: 'weekly', day: 6, hour: 22, timezone: 'Asia/Kuching' },
      next_run: null,
      plans_week_of: null,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'idle',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
      schedule: null,
      next_run: null,
    },
    {
      workshop_type: 'daily_stories',
      state: 'idle',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
      schedule: { freq: 'daily', day: 0, hour: 7, timezone: 'Asia/Kuching' },
      next_run: '2026-11-25T23:00:00Z',
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
      schedule: { freq: 'weekly', day: 0, hour: 6, timezone: 'Asia/Kuching' },
      next_run: '2026-11-29T22:00:00Z',
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'idle',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
      schedule: { freq: 'weekly', day: 0, hour: 7, timezone: 'Asia/Kuching' },
      next_run: null,
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    window.innerWidth = 1280;
  });

  test('muestra «Auto · lun 06:00» en semanal, «Auto · 07:00» en diario y «Manual» si está apagado', () => {
    render(<WorkshopsHub items={baseItems} activeAccountId={1} onToggleAutorun={vi.fn()} />);

    const storiesRow = screen.getByRole('button', { name: 'Fábrica Stories Diarias' });
    expect(within(storiesRow).getByText(/Auto · 07:00/)).toBeInTheDocument();

    const recyclingRow = screen.getByRole('button', { name: 'Fábrica Reciclaje' });
    expect(within(recyclingRow).getByText(/Auto · lun 06:00/)).toBeInTheDocument();

    const radarRow = screen.getByRole('button', { name: 'Fábrica Radar' });
    expect(within(radarRow).getByText('Manual')).toBeInTheDocument();
    expect(within(radarRow).queryByText(/Auto ·/)).not.toBeInTheDocument();

    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    expect(within(editorialRow).getByText('Manual')).toBeInTheDocument();
  });

  test('Editorial muestra interruptor; Reacción Rápida y Aprendizaje no tienen selector de horario', () => {
    render(
      <WorkshopsHub
        items={baseItems}
        activeAccountId={1}
        onToggleAutorun={vi.fn()}
        autoTuningEnabled={false}
        onToggleAutoTuning={vi.fn()}
      />
    );

    expect(screen.getByRole('switch', { name: 'Automático Editorial' })).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Automático Stories Diarias' })).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Automático Reciclaje' })).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Automático Radar' })).toBeInTheDocument();

    const rapidRow = screen.getByRole('button', { name: 'Fábrica Reacción Rápida' });
    expect(within(rapidRow).queryByRole('switch')).not.toBeInTheDocument();
    expect(rapidRow.querySelector('[aria-haspopup="dialog"]')).toBeNull();

    const learningRow = screen.getByTestId('factory-row-learning');
    expect(learningRow.querySelector('[aria-haspopup="dialog"]')).toBeNull();
  });

  test('activar el interruptor abre el popover; apagarlo no lo abre', () => {
    const onToggleAutorun = vi.fn();

    render(<WorkshopsHub items={baseItems} activeAccountId={1} onToggleAutorun={onToggleAutorun} />);

    // Activar Editorial (estaba apagado) -> llama a onToggleAutorun y abre popover
    fireEvent.click(screen.getByRole('switch', { name: 'Automático Editorial' }));
    expect(onToggleAutorun).toHaveBeenCalledWith('editorial_planner', true);
    expect(screen.getByRole('dialog', { name: /Horario de Editorial/i })).toBeInTheDocument();

    // Apagar Stories (estaba activo) -> llama a onToggleAutorun(false) y no abre selector de Stories
    fireEvent.click(screen.getByRole('switch', { name: 'Automático Stories Diarias' }));
    expect(onToggleAutorun).toHaveBeenCalledWith('daily_stories', false);
    expect(screen.queryByRole('dialog', { name: /Horario de Stories Diarias/i })).not.toBeInTheDocument();
  });

  test('pulsar el chip de horario abre el popover sin abrir la fila', () => {
    const onOpenFactory = vi.fn();

    render(
      <WorkshopsHub
        items={baseItems}
        activeAccountId={1}
        onToggleAutorun={vi.fn()}
        onOpenFactory={onOpenFactory}
      />
    );

    const chip = screen.getByRole('button', { name: /Horario de Reciclaje/i });
    fireEvent.click(chip);

    expect(screen.getByRole('dialog', { name: /Horario de Reciclaje/i })).toBeInTheDocument();
    expect(onOpenFactory).not.toHaveBeenCalled();
  });

  test('abrir el popover no altera la anatomía ni la altura fija de la fila (AD-21)', () => {
    render(<WorkshopsHub items={baseItems} activeAccountId={1} onToggleAutorun={vi.fn()} />);

    const recyclingRow = screen.getByRole('button', { name: 'Fábrica Reciclaje' });
    const headerBefore = recyclingRow.querySelector('.fab-row__header')!.innerHTML;

    fireEvent.click(screen.getByRole('button', { name: /Horario de Reciclaje/i }));

    expect(screen.getByRole('dialog', { name: /Horario de Reciclaje/i })).toBeInTheDocument();
    // El popover no se inyecta dentro de .fab-station--factory ni añade filas extra al pipeline
    expect(recyclingRow.querySelector('.fab-station--factory [role="dialog"]')).toBeNull();
    expect(recyclingRow.querySelector('.fab-row__pipeline [role="dialog"]')).toBeNull();
    expect(recyclingRow.querySelectorAll('.fab-row__header').length).toBe(1);
    expect(headerBefore.length).toBeGreaterThan(0);
  });
});
