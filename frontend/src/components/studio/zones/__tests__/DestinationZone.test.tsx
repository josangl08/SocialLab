import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import { DestinationZone } from '../DestinationZone';
import type { WorkshopSession } from '../../../../types';

const createSession = (workshopType: WorkshopSession['workshop_type']): WorkshopSession => ({
  id: 'session-123',
  workshop_type: workshopType,
  status: 'ready',
  stage: 'destination',
  trigger: 'manual',
  account_id: 1,
  input: {},
  metadata: {},
  created_at: new Date().toISOString(),
  updated_at: new Date().toISOString(),
});

describe('DestinationZone', () => {
  test('Lote Editorial: solo ofrece Programar en calendario y Guardar en almacén; sin Publicar ahora ni En 2 h', () => {
    const onDispatch = vi.fn();
    render(<DestinationZone session={createSession('editorial_planner')} onDispatch={onDispatch} />);

    expect(screen.getByRole('button', { name: 'Programar en calendario' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar en almacén' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publicar ahora' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publicar en 2 h' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Programar en calendario' }));
    expect(onDispatch).toHaveBeenCalledWith('calendar');
  });

  test('Lote Stories: solo ofrece Programar en calendario y Guardar en almacén; sin Publicar ahora ni En 2 h', () => {
    render(<DestinationZone session={createSession('daily_stories')} onDispatch={vi.fn()} />);

    expect(screen.getByRole('button', { name: 'Programar en calendario' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar en almacén' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publicar ahora' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publicar en 2 h' })).not.toBeInTheDocument();
  });

  test('Reacción Rápida ofrece las 4 acciones de destino', () => {
    const onDispatch = vi.fn();
    render(<DestinationZone session={createSession('rapid_reaction')} onDispatch={onDispatch} />);

    expect(screen.getByRole('button', { name: 'Programar en calendario' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Publicar ahora' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Publicar en 2 h' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar en almacén' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Publicar ahora' }));
    expect(onDispatch).toHaveBeenCalledWith('publish_now');
  });

  test('Reciclaje ofrece publicar ahora pero no En 2 h', () => {
    render(<DestinationZone session={createSession('repurposing_evergreen')} onDispatch={vi.fn()} />);

    expect(screen.getByRole('button', { name: 'Programar en calendario' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Publicar ahora' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar en almacén' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publicar en 2 h' })).not.toBeInTheDocument();
  });

  test('encadenamiento según matriz: Editorial encadena a Stories y Reciclaje', () => {
    const onChain = vi.fn();
    render(<DestinationZone session={createSession('editorial_planner')} onChain={onChain} />);

    expect(screen.getByRole('button', { name: 'Encadenar a Stories Diarias' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Encadenar a Reciclaje' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Encadenar a Stories Diarias' }));
    expect(onChain).toHaveBeenCalledWith('daily_stories', 0);
  });

  test('encadenamiento según matriz: Stories no encadena a otros talleres', () => {
    render(<DestinationZone session={createSession('daily_stories')} onChain={vi.fn()} />);

    expect(screen.getByText('Esta fábrica no encadena a otras.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Encadenar a/ })).not.toBeInTheDocument();
  });

  test('encadenamiento según matriz: Radar permite elegir directiva y encadenar a Reacción Rápida o Editorial', () => {
    const onChain = vi.fn();
    const session = {
      ...createSession('radar_intelligence'),
      substeps: [
        {
          id: 1, session_id: 'session-123', position: 0, step_key: 'synthesis', status: 'done' as const,
          payload: { directives: [{ title: 'Directiva A' }, { title: 'Directiva B' }, { title: 'Directiva C' }] },
          decision_ids: [],
        },
      ],
    };
    render(<DestinationZone session={session} onChain={onChain} />);

    expect(screen.getByRole('button', { name: 'Encadenar a Reacción Rápida' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Encadenar a Editorial' })).toBeInTheDocument();

    const select = screen.getByLabelText(/Investigación elegida/i);
    expect(select).toBeInTheDocument();
    expect(select).toHaveTextContent('Directiva A');
    expect(select).toHaveTextContent('Directiva B');
    expect(select).toHaveTextContent('Directiva C');
    fireEvent.change(select, { target: { value: '2' } });

    fireEvent.click(screen.getByRole('button', { name: 'Encadenar a Editorial' }));
    expect(onChain).toHaveBeenCalledWith('editorial_planner', 2);
  });

  test('encadenamiento según matriz: Reciclaje encadena a Editorial y Reacción Rápida a Stories', () => {
    const onChain = vi.fn();
    const { rerender } = render(<DestinationZone session={createSession('repurposing_evergreen')} onChain={onChain} />);

    expect(screen.getByRole('button', { name: 'Encadenar a Editorial' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Encadenar a Editorial' }));
    expect(onChain).toHaveBeenCalledWith('editorial_planner', 0);

    rerender(<DestinationZone session={createSession('rapid_reaction')} onChain={onChain} />);
    expect(screen.getByRole('button', { name: 'Encadenar a Stories Diarias' })).toBeInTheDocument();
  });

  test('permite descartar la sesión y deshabilita botones durante el procesamiento', () => {
    const onDiscard = vi.fn();
    const { rerender } = render(
      <DestinationZone session={createSession('editorial_planner')} onDiscard={onDiscard} onDispatch={vi.fn()} isProcessing={false} />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Descartar sesión' }));
    fireEvent.click(screen.getByRole('button', { name: /Sí, descartar/i }));
    expect(onDiscard).toHaveBeenCalledTimes(1);

    rerender(
      <DestinationZone session={createSession('editorial_planner')} onDiscard={onDiscard} onDispatch={vi.fn()} isProcessing={true} />
    );
    expect(screen.getByRole('button', { name: 'Descartar sesión' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Programar en calendario' })).toBeDisabled();
  });
});
