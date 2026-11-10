import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import { FabricationZone } from '../FabricationZone';
import type { WorkshopSession } from '../../../../types';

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
          { day: 'Lunes', time: '10:00', content_type: 'post', topic: 'A', pillar: 'P', drive_file_id: 21, panel: { score: 8, comment: 'Buen gancho' } },
          { day: 'Martes', time: '11:00', content_type: 'reel', topic: 'B', pillar: 'P' },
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
      payload: {
        best: [
          { format: 'reel', angle: 'Ángulo polémico sobre IA', panel: { score: 9, comment: 'Alta retención' } },
          { format: 'carousel', angle: 'Guía paso a paso', panel: { score: 7, comment: 'Muy educativo' } },
        ],
        chosen: 0,
      },
    },
  ],
} as unknown as WorkshopSession;

describe('FabricationZone', () => {
  describe('Plan Editorial', () => {
    test('edita campos, reordena y quita slots antes de continuar', () => {
      const onContinue = vi.fn();
      render(<FabricationZone session={editorialSession} onContinue={onContinue} />);

      expect(screen.getAllByText(/Slot/)).toHaveLength(2);
      expect(screen.getByText('Foto candidata: 21')).toBeInTheDocument();
      expect(screen.getByText('Panel: 8/10')).toBeInTheDocument();
      expect(screen.getByText('Buen gancho')).toBeInTheDocument();

      // Cambiar un campo
      const inputs = screen.getAllByRole('textbox');
      fireEvent.change(inputs[0], { target: { value: 'Miércoles' } });

      // Reordenar y quitar
      fireEvent.click(screen.getAllByRole('button', { name: 'Subir slot' })[1]);
      fireEvent.click(screen.getAllByRole('button', { name: 'Quitar slot' })[0]);
      fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));

      expect(onContinue).toHaveBeenCalledWith({
        slots: [
          { day: 'Miércoles', time: '10:00', content_type: 'post', topic: 'A', pillar: 'P', drive_file_id: 21, panel: { score: 8, comment: 'Buen gancho' } },
        ],
      });
    });
  });

  describe('Elección de ángulo en Reacción Rápida', () => {
    test('muestra candidatos con opinión del panel, permite seleccionar ángulo y continuar', () => {
      const onContinue = vi.fn();
      render(<FabricationZone session={rapidSession} onContinue={onContinue} />);

      expect(screen.getByText(/Ángulo elegido/i)).toBeInTheDocument();
      expect(screen.getByText(/Ángulo polémico sobre IA/)).toBeInTheDocument();
      expect(screen.getByText(/Guía paso a paso/)).toBeInTheDocument();
      expect(screen.getByText('Alta retención')).toBeInTheDocument();
      expect(screen.getByText('Muy educativo')).toBeInTheDocument();

      const radios = screen.getAllByRole('radio');
      expect(radios).toHaveLength(2);
      expect(radios[0]).toBeChecked();

      // Elegir el segundo ángulo
      fireEvent.click(radios[1]);
      expect(radios[1]).toBeChecked();

      fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));
      expect(onContinue).toHaveBeenCalledWith({ chosen: 1 });
    });

    test('sin elección previa marca la propuesta mejor puntuada por el panel', () => {
      const onContinue = vi.fn();
      const unchosen = {
        ...rapidSession,
        substeps: [{
          id: 10,
          step_key: 'panel',
          status: 'review',
          payload: {
            best: [
              { format: 'reel', angle: 'Reel flojo', panel: { score: 5.3 } },
              { format: 'carousel', angle: 'Carrusel top', panel: { score: 8.7 } },
              { format: 'post', angle: 'Post', panel: { score: 8.0 } },
            ],
          },
        }],
      } as unknown as WorkshopSession;
      render(<FabricationZone session={unchosen} onContinue={onContinue} />);

      expect(screen.getAllByRole('radio')[1]).toBeChecked();
      fireEvent.click(screen.getByRole('button', { name: 'Continuar' }));
      expect(onContinue).toHaveBeenCalledWith({ chosen: 1 });
    });

    test('avisa si el panel aún no tiene candidatos', () => {
      const emptyRapidSession = {
        ...rapidSession,
        substeps: [{ id: 10, step_key: 'angles', status: 'review', payload: { best: [] } }],
      } as unknown as WorkshopSession;

      render(<FabricationZone session={emptyRapidSession} onContinue={vi.fn()} />);
      expect(screen.getByText('El panel aún no ha generado candidatos.')).toBeInTheDocument();
    });
  });

  describe('Controles de subpasos', () => {
    test('abre el Drawer de razón y solicita regenerar subpaso', () => {
      const onOpenDrawer = vi.fn();
      const onRegenerateSubstep = vi.fn();

      render(
        <FabricationZone
          session={rapidSession}
          onOpenDrawer={onOpenDrawer}
          onRegenerateSubstep={onRegenerateSubstep}
        />
      );

      fireEvent.click(screen.getByRole('button', { name: 'Ver razón' }));
      expect(onOpenDrawer).toHaveBeenCalledWith(10);

      fireEvent.click(screen.getByRole('button', { name: 'Regenerar' }));
      expect(onRegenerateSubstep).toHaveBeenCalledWith('angles');
    });

    test('deshabilita botones cuando isProcessing es true', () => {
      render(<FabricationZone session={rapidSession} onContinue={vi.fn()} onRegenerateSubstep={vi.fn()} isProcessing={true} />);

      expect(screen.getByRole('button', { name: 'Continuar' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Regenerar' })).toBeDisabled();
    });
  });
});
