import { render, screen, fireEvent, within } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import type { WorkshopHubItem } from '../types';

describe('WorkshopsHub - Review Banner (Fase 7 septies / 7.63)', () => {
  const baseItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
  ];

  test('sesión needs_review parada en un paso de decisión (sin piezas en la Sala) dice "Tienes 1 decisión pendiente" y abre Fábrica', () => {
    const onOpenStation = vi.fn();
    const items: WorkshopHubItem[] = baseItems.map((item) =>
      item.workshop_type === 'rapid_reaction'
        ? {
            ...item,
            state: 'needs_review',
            stage: 'fabrication',
            summary: 'Esperando decisión en rapid_panel',
          }
        : item
    );

    render(<WorkshopsHub items={items} onOpenStation={onOpenStation} />);

    const banner = screen.getByRole('region', { name: /piezas para revisar|decisi/i });
    expect(banner).toHaveTextContent(/Tienes 1 decisión pendiente/i);
    expect(banner).not.toHaveTextContent(/pieza/i);
    expect(banner).toHaveTextContent('Reacción Rápida');

    const actionBtn = within(banner).getByRole('button', { name: /ver lista/i });
    fireEvent.click(actionBtn);

    expect(onOpenStation).toHaveBeenCalledWith('rapid_reaction', 'fabrication');
  });

  test('sesión con piezas que revisar sigue diciendo "pieza(s) para revisar" y abre Revisión', () => {
    const onOpenStation = vi.fn();
    const items: WorkshopHubItem[] = baseItems.map((item) =>
      item.workshop_type === 'editorial_planner'
        ? {
            ...item,
            state: 'needs_review',
            stage: 'review',
            summary: 'Pieza lista para revisar',
          }
        : item
    );

    render(<WorkshopsHub items={items} onOpenStation={onOpenStation} />);

    const banner = screen.getByRole('region', { name: /piezas para revisar|decisi/i });
    expect(banner).toHaveTextContent(/Tienes 1 pieza para revisar/i);
    expect(banner).not.toHaveTextContent(/decisión/i);
    expect(banner).toHaveTextContent('Editorial');

    const actionBtn = within(banner).getByRole('button', { name: /ver lista/i });
    fireEvent.click(actionBtn);

    expect(onOpenStation).toHaveBeenCalledWith('editorial_planner', 'review');
  });

  test('múltiples sesiones con piezas que revisar pluralizan "piezas para revisar"', () => {
    const items: WorkshopHubItem[] = baseItems.map((item) => {
      if (item.workshop_type === 'editorial_planner' || item.workshop_type === 'daily_stories') {
        return {
          ...item,
          state: 'needs_review',
          stage: 'review',
        };
      }
      return item;
    });

    render(<WorkshopsHub items={items} />);

    const banner = screen.getByRole('region', { name: /piezas para revisar|decisi/i });
    expect(banner).toHaveTextContent(/Tienes 2 piezas para revisar/i);
    expect(banner).toHaveTextContent('Editorial');
    expect(banner).toHaveTextContent('Stories Diarias');
  });

  test('sesión ready abre Destino', () => {
    const onOpenStation = vi.fn();
    const items: WorkshopHubItem[] = baseItems.map((item) =>
      item.workshop_type === 'daily_stories'
        ? {
            ...item,
            state: 'ready',
            stage: 'destination',
            summary: 'Lista para publicar',
          }
        : item
    );

    render(<WorkshopsHub items={items} onOpenStation={onOpenStation} />);

    const banner = screen.getByRole('region', { name: /piezas para revisar|decisi/i });
    const actionBtn = within(banner).getByRole('button', { name: /ver lista/i });
    fireEvent.click(actionBtn);

    expect(onOpenStation).toHaveBeenCalledWith('daily_stories', 'destination');
  });

  test('con una decisión y una pieza a la vez cuenta ambas sin mezclarlas', () => {
    const onOpenStation = vi.fn();
    // rapid_reaction: paso de decisión (fabrication)
    // daily_stories: pieza para revisar (review)
    // editorial_planner: idle
    const items: WorkshopHubItem[] = baseItems.map((item) => {
      if (item.workshop_type === 'rapid_reaction') {
        return {
          ...item,
          state: 'needs_review',
          stage: 'fabrication',
          summary: 'Esperando decisión en rapid_panel',
        };
      }
      if (item.workshop_type === 'daily_stories') {
        return {
          ...item,
          state: 'needs_review',
          stage: 'review',
          summary: 'Story para revisar',
        };
      }
      return item;
    });

    render(<WorkshopsHub items={items} onOpenStation={onOpenStation} />);

    const banner = screen.getByRole('region', { name: /piezas para revisar|decisi/i });
    // Cuenta ambas sin mezclarlas en un solo total
    expect(banner).toHaveTextContent(/1 decisión pendiente/i);
    expect(banner).toHaveTextContent(/1 pieza para revisar/i);
    expect(banner).not.toHaveTextContent(/2 piezas para revisar/i);
    expect(banner).not.toHaveTextContent(/2 decisiones pendientes/i);

    // Muestra los talleres afectados
    expect(banner).toHaveTextContent('Reacción Rápida');
    expect(banner).toHaveTextContent('Stories Diarias');

    // La primera según FACTORY_ORDER es rapid_reaction (índice 1 vs daily_stories índice 2)
    // Al ser un paso de decisión, abre Fábrica
    const actionBtn = within(banner).getByRole('button', { name: /ver lista/i });
    fireEvent.click(actionBtn);

    expect(onOpenStation).toHaveBeenCalledWith('rapid_reaction', 'fabrication');
  });

  test('dos decisiones pendientes se pluralizan como "2 decisiones pendientes"', () => {
    const items: WorkshopHubItem[] = baseItems.map((item) => {
      if (item.workshop_type === 'rapid_reaction' || item.workshop_type === 'editorial_planner') {
        return {
          ...item,
          state: 'needs_review',
          stage: 'fabrication',
        };
      }
      return item;
    });

    render(<WorkshopsHub items={items} />);

    const banner = screen.getByRole('region', { name: /piezas para revisar|decisi/i });
    expect(banner).toHaveTextContent(/Tienes 2 decisiones pendientes/i);
    expect(banner).not.toHaveTextContent(/pieza/i);
  });

  test('sin sesiones pendientes no se muestra el aviso de revisión', () => {
    render(<WorkshopsHub items={baseItems} />);
    expect(screen.queryByRole('region', { name: /piezas para revisar|decisi/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /ver lista/i })).not.toBeInTheDocument();
  });
});
