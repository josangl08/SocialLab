import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, test, vi, beforeEach } from 'vitest';
import { InputZone } from '../InputZone';
import { workshopsApi } from '../../../../api/workshops';
import type { WorkshopSession } from '../../../../types';

vi.mock('../../../../api/workshops', () => ({
  workshopsApi: { getQueue: vi.fn(), patchQueue: vi.fn(), startWorkshop: vi.fn() },
}));
vi.mock('../../SwipeFile', () => ({
  SwipeFile: ({ onPick }: { onPick: (item: unknown) => void }) => (
    <button onClick={() => onPick({ post_id: 12, hook_text: 'Post outlier', post_type: 'reel' })}>Pick</button>
  ),
}));

describe('InputZone', () => {
  beforeEach(() => {
    vi.mocked(workshopsApi.getQueue).mockResolvedValue([
      { id: 'q2', input: { source_post: 'Segundo' }, queue_position: 2, status: 'queued' },
      { id: 'q1', input: { source_post: 'Primero' }, queue_position: 1, status: 'queued' },
    ]);
    vi.mocked(workshopsApi.patchQueue).mockResolvedValue({ queue: [] });
  });

  test('Reacción Rápida envía el material como input.topic', async () => {
    const onStart = vi.fn();
    render(<InputZone workshopType="rapid_reaction" onStart={onStart} />);
    fireEvent.change(await screen.findByPlaceholderText(/enlace, texto/i), { target: { value: 'Enlace del post' } });
    fireEvent.click(screen.getByRole('button', { name: 'Comenzar Fabricación' }));
    expect(onStart).toHaveBeenCalledWith({ topic: 'Enlace del post' });
  });

  test('Stories Diarias envía la idea opcional como input.topic', () => {
    const onStart = vi.fn();
    render(<InputZone workshopType="daily_stories" onStart={onStart} />);
    fireEvent.change(screen.getByPlaceholderText(/último post publicado/i), { target: { value: 'Idea' } });
    fireEvent.click(screen.getByRole('button', { name: 'Comenzar Fabricación' }));
    expect(onStart).toHaveBeenCalledWith({ topic: 'Idea' });
  });

  test('Stories Diarias sin idea envía topic vacío para usar el último post', () => {
    const onStart = vi.fn();
    render(<InputZone workshopType="daily_stories" onStart={onStart} />);
    fireEvent.click(screen.getByRole('button', { name: 'Comenzar Fabricación' }));
    expect(onStart).toHaveBeenCalledWith({ topic: '' });
  });

  test('Reciclaje usa el post_type real del Swipe File', async () => {
    const onStart = vi.fn();
    render(<InputZone workshopType="repurposing_evergreen" accountId={7} onStart={onStart} />);
    fireEvent.click(await screen.findByText('Pick'));
    fireEvent.click(screen.getByRole('button', { name: 'Comenzar Fabricación' }));
    expect(onStart).toHaveBeenCalledWith({ source_post: 'Post outlier', original_post_type: 'reel' });
  });

  test('la cola de Reciclaje lista, reordena y quita candidatos', async () => {
    const onContinueQueued = vi.fn();
    render(<InputZone workshopType="repurposing_evergreen" accountId={7} onContinueQueued={onContinueQueued} />);
    expect(await screen.findByText('Segundo')).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: 'Bajar' })[0]);
    await waitFor(() => expect(workshopsApi.patchQueue).toHaveBeenCalledWith('q2', { position: 2 }));
    expect(workshopsApi.getQueue).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getAllByRole('button', { name: 'Quitar' })[0]);
    await waitFor(() => expect(workshopsApi.patchQueue).toHaveBeenCalledWith('q2', { remove: true }));

    fireEvent.click(screen.getAllByRole('button', { name: 'Continuar' })[0]);
    expect(onContinueQueued).toHaveBeenCalledWith('q2');
  });

  test('muestra badge de estado cuando hay sesión activa', () => {
    const session = {
      id: 's-1',
      workshop_type: 'editorial_planner',
      status: 'running',
    } as unknown as WorkshopSession;
    render(<InputZone workshopType="editorial_planner" session={session} />);
    expect(screen.getByTestId('input-zone-status')).toHaveTextContent('Estado: trabajando');
  });

  test('muestra aviso si el candidato proviene de la cola de Reciclaje', () => {
    const session = {
      id: 's-2',
      workshop_type: 'repurposing_evergreen',
      status: 'paused',
      trigger: 'queue',
      input: { source_post: 'Post en cola' },
    } as unknown as WorkshopSession;
    render(<InputZone workshopType="repurposing_evergreen" session={session} />);
    expect(screen.getByText(/Candidato preseleccionado por la cola de Reciclaje/i)).toBeInTheDocument();
  });

  test('deshabilita el botón de inicio cuando isLoading es true', () => {
    render(<InputZone workshopType="editorial_planner" onStart={vi.fn()} isLoading={true} />);
    expect(screen.getByRole('button', { name: 'Iniciando...' })).toBeDisabled();
  });
});
