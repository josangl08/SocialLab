import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import type { PerformanceInsight, WorkshopHubItem } from '../types';

describe('WorkshopsHub Component', () => {
  const mockItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'working',
      summary: 'Planificando semana',
      substep_progress: 'paso 2 de 5',
      session_id: 'sess-123',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'needs_review',
      summary: 'Esperando elección de ángulo',
      session_id: 'sess-456',
      queue_count: 0,
      stored_count: 1,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'failed',
      summary: 'Error al generar frames',
      session_id: 'sess-789',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 4,
      stored_count: 2,
      autorun: false,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'stored',
      summary: 'Directivas guardadas',
      session_id: null,
      queue_count: 0,
      stored_count: 3,
      autorun: true,
    },
  ];

  const mockInsights: PerformanceInsight[] = [
    {
      id: 10,
      account_id: 1,
      insight_type: 'algorithm_directive',
      insight_key: 'directive-1',
      title: 'Priorizar ganchos visuales',
      summary: 'Los reels con gancho visual en los primeros 3 segundos tienen un 40% más de retención.',
      metrics_payload: {},
      confidence_score: 0.9,
      generated_at: '2026-10-26T00:00:00Z',
      expires_at: '2026-11-09T00:00:00Z',
    },
    {
      id: 11,
      account_id: 2,
      insight_type: 'algorithm_directive',
      insight_key: 'directive-2',
      title: 'Directiva de otra cuenta',
      summary: 'No debe mostrarse para cuenta 1',
      metrics_payload: {},
      confidence_score: 0.8,
      generated_at: '2026-10-26T00:00:00Z',
      expires_at: '2026-11-09T00:00:00Z',
    },
  ];

  test('muestra estado de carga cuando isLoading es true', () => {
    render(<WorkshopsHub isLoading={true} items={[]} />);
    expect(screen.getByText('Cargando estado de la planta...')).toBeInTheDocument();
  });

  test('renderiza tarjetas de talleres con estados e indicadores visuales', () => {
    const { container } = render(
      <WorkshopsHub items={mockItems} activeAccountId={1} />
    );

    // Nombres de los talleres
    expect(screen.getByText('Editorial')).toBeInTheDocument();
    expect(screen.getByText('Reacción Rápida')).toBeInTheDocument();
    expect(screen.getByText('Stories Diarias')).toBeInTheDocument();
    expect(screen.getByText('Reciclaje')).toBeInTheDocument();
    expect(screen.getByText('Radar')).toBeInTheDocument();

    // Estados
    expect(screen.getByText('Trabajando')).toBeInTheDocument();
    expect(screen.getByText('Requiere revisión')).toBeInTheDocument();
    expect(screen.getByText('Fallo')).toBeInTheDocument();
    expect(screen.getByText('En espera')).toBeInTheDocument();
    expect(screen.getByText('En almacén')).toBeInTheDocument();

    // Progreso y humo para el taller trabajando
    expect(screen.getByText('paso 2 de 5')).toBeInTheDocument();
    expect(container.querySelector('.workshops-hub__smoke')).toBeInTheDocument();

    // Cola y almacén
    expect(screen.getByText('En cola: 4')).toBeInTheDocument();
    expect(screen.getByText('Almacén: 1')).toBeInTheDocument();
    expect(screen.getByText('Almacén: 2')).toBeInTheDocument();
    expect(screen.getByText('Almacén: 3')).toBeInTheDocument();
  });

  test('pulsar en una tarjeta abre la sesión si existe, o el taller si no', () => {
    const onSelectSession = vi.fn();
    const onSelectWorkshop = vi.fn();

    render(
      <WorkshopsHub
        items={mockItems}
        onSelectSession={onSelectSession}
        onSelectWorkshop={onSelectWorkshop}
      />
    );

    // Editorial tiene session_id 'sess-123'
    fireEvent.click(screen.getByText('Editorial'));
    expect(onSelectSession).toHaveBeenCalledWith('sess-123');
    expect(onSelectWorkshop).not.toHaveBeenCalled();

    // Reciclaje no tiene session_id
    fireEvent.click(screen.getByText('Reciclaje'));
    expect(onSelectWorkshop).toHaveBeenCalledWith('repurposing_evergreen');
  });

  test('activar una tarjeta con Enter o Espacio la abre igual que el click', () => {
    const onSelectSession = vi.fn();
    const onSelectWorkshop = vi.fn();
    render(
      <WorkshopsHub
        items={mockItems}
        onSelectSession={onSelectSession}
        onSelectWorkshop={onSelectWorkshop}
      />
    );

    const editorialCard = screen.getByText('Editorial');
    fireEvent.keyDown(editorialCard, { key: 'Enter' });
    expect(onSelectSession).toHaveBeenCalledWith('sess-123');

    const repurposingCard = screen.getByText('Reciclaje');
    fireEvent.keyDown(repurposingCard, { key: ' ' });
    expect(onSelectWorkshop).toHaveBeenCalledWith('repurposing_evergreen');
  });

  test('el interruptor de auto-ejecución llama a onToggleAutorun sin propagar el click a la tarjeta', () => {
    const onToggleAutorun = vi.fn();
    const onSelectSession = vi.fn();

    render(
      <WorkshopsHub
        items={mockItems}
        onToggleAutorun={onToggleAutorun}
        onSelectSession={onSelectSession}
      />
    );

    const switchInputs = screen.getAllByRole('switch', { name: /Automático/i });
    fireEvent.click(switchInputs[0]);

    expect(onToggleAutorun).toHaveBeenCalledWith('editorial_planner', false);
    expect(onSelectSession).not.toHaveBeenCalled();
  });

  test('botón Pieza suelta llama a onOpenPieceMode', () => {
    const onOpenPieceMode = vi.fn();
    render(<WorkshopsHub items={mockItems} onOpenPieceMode={onOpenPieceMode} />);

    const pieceBtn = screen.getByRole('button', { name: /\+ Pieza suelta/i });
    fireEvent.click(pieceBtn);
    expect(onOpenPieceMode).toHaveBeenCalledTimes(1);
  });

  test('renderiza directivas vigentes filtradas por cuenta y permite descartarlas', () => {
    const onDismissInsight = vi.fn();
    render(
      <WorkshopsHub
        items={mockItems}
        insights={mockInsights}
        activeAccountId={1}
        onDismissInsight={onDismissInsight}
      />
    );

    expect(screen.getByText('Directivas vigentes')).toBeInTheDocument();
    expect(screen.getByText('Priorizar ganchos visuales')).toBeInTheDocument();
    expect(screen.queryByText('Directiva de otra cuenta')).not.toBeInTheDocument();

    const dismissBtn = screen.getByRole('button', { name: /Descartar/i });
    fireEvent.click(dismissBtn);
    expect(onDismissInsight).toHaveBeenCalledWith(10);
  });
});
