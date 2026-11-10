import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, test, vi, beforeEach } from 'vitest';
import { InputZone } from '../components/studio/zones/InputZone';
import { contentApi } from '../api/content';
import { workshopsApi } from '../api/workshops';
import type { WorkshopSession } from '../types';

vi.mock('../api/content', () => ({
  contentApi: {
    getSwipeFile: vi.fn(),
  },
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getQueue: vi.fn(),
    patchQueue: vi.fn(),
  },
}));

describe('Recycle InputZone with SwipeFile integration (RecycleSwipePick)', () => {
  const mockSwipeData = {
    items: [
      {
        hook_text: '3 errores que cometes al grabar Reels',
        post_id: 101,
        post_type: 'reel' as const,
        formula_name: '3 errores',
        outlier_multiple: 2.8,
        sends_per_reach: 0.15,
        permalink: 'https://instagram.com/p/reel1',
      },
      {
        hook_text: 'Cómo duplicar tus ventas con historias',
        post_id: 102,
        post_type: 'carousel' as const,
        formula_name: 'Guía paso a paso',
        outlier_multiple: 1.9,
        sends_per_reach: 0.08,
        permalink: 'https://instagram.com/p/car1',
      },
      {
        hook_text: 'Gancho sin tipo explícito',
        post_id: 103,
        outlier_multiple: 1.2,
      },
    ],
    by_formula: [],
  };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.getQueue).mockResolvedValue([]);
    vi.mocked(contentApi.getSwipeFile).mockResolvedValue(mockSwipeData);
  });

  test('renderiza SwipeFile en Entrada de Reciclaje y "Elegir" lleva el gancho elegido al taller', async () => {
    const onStart = vi.fn();
    render(
      <InputZone
        workshopType="repurposing_evergreen"
        accountId={10}
        onStart={onStart}
      />
    );

    // Espera a que SwipeFile termine de cargar y renderice los ganchos
    expect(await screen.findByText('3 errores que cometes al grabar Reels')).toBeInTheDocument();
    expect(screen.getByText('Cómo duplicar tus ventas con historias')).toBeInTheDocument();

    // El botón Elegir del primer gancho
    const pickButtons = screen.getAllByRole('button', { name: /^Elegir:/i });
    expect(pickButtons).toHaveLength(3);

    // Elegir el primer gancho (reel)
    fireEvent.click(pickButtons[0]);

    // Iniciar el taller
    const startButton = screen.getByRole('button', { name: 'Comenzar Fabricación' });
    fireEvent.click(startButton);

    expect(onStart).toHaveBeenCalledTimes(1);
    expect(onStart).toHaveBeenCalledWith({
      source_post: '3 errores que cometes al grabar Reels',
      original_post_type: 'reel',
    });
  });

  test('elegir un segundo gancho actualiza la selección antes de iniciar el taller', async () => {
    const onStart = vi.fn();
    render(
      <InputZone
        workshopType="repurposing_evergreen"
        accountId={10}
        onStart={onStart}
      />
    );

    expect(await screen.findByText('3 errores que cometes al grabar Reels')).toBeInTheDocument();
    const pickButtons = screen.getAllByRole('button', { name: /^Elegir:/i });

    // Clic en el primero, luego en el segundo (carousel)
    fireEvent.click(pickButtons[0]);
    fireEvent.click(pickButtons[1]);

    fireEvent.click(screen.getByRole('button', { name: 'Comenzar Fabricación' }));

    expect(onStart).toHaveBeenCalledWith({
      source_post: 'Cómo duplicar tus ventas con historias',
      original_post_type: 'carousel',
    });
  });

  test('gancho sin post_type asigna post por defecto', async () => {
    const onStart = vi.fn();
    render(
      <InputZone
        workshopType="repurposing_evergreen"
        accountId={10}
        onStart={onStart}
      />
    );

    expect(await screen.findByText('Gancho sin tipo explícito')).toBeInTheDocument();
    const pickButtons = screen.getAllByRole('button', { name: /^Elegir:/i });

    // Elegir el tercer gancho (sin post_type)
    fireEvent.click(pickButtons[2]);

    fireEvent.click(screen.getByRole('button', { name: 'Comenzar Fabricación' }));

    expect(onStart).toHaveBeenCalledWith({
      source_post: 'Gancho sin tipo explícito',
      original_post_type: 'post',
    });
  });

  test('con sesión activa no renderiza SwipeFile', async () => {
    const session = {
      id: 'sess-rec-1',
      workshop_type: 'repurposing_evergreen',
      status: 'running',
      input: { source_post: 'Post existente', original_post_type: 'reel' },
    } as unknown as WorkshopSession;

    render(
      <InputZone
        workshopType="repurposing_evergreen"
        session={session}
        accountId={10}
        onStart={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.queryByText('3 errores que cometes al grabar Reels')).not.toBeInTheDocument();
    });
    expect(screen.queryByRole('button', { name: /^Elegir:/i })).not.toBeInTheDocument();
  });
});
