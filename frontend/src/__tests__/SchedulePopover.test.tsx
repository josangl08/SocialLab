import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach, onTestFinished } from 'vitest';
import { SchedulePopover } from '../components/studio/SchedulePopover';
import { workshopsApi } from '../api/workshops';
import { ApiError } from '../api/client';

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    setSchedule: vi.fn(),
  },
}));

describe('SchedulePopover (spec programacion-fabricas, Variante C)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.innerWidth = 1280;
  });

  afterEach(() => {
    window.innerWidth = 1024;
    window.dispatchEvent(new Event('resize'));
  });

  test('muestra solo las frecuencias permitidas por fábrica (las no permitidas no se renderizan)', () => {
    const { rerender } = render(
      <SchedulePopover
        accountId={1}
        workshopType="editorial_planner"
        schedule={{ freq: 'weekly', day: 6, hour: 22, timezone: 'Asia/Kuching' }}
        enabled={true}
        onClose={vi.fn()}
      />
    );

    expect(screen.getByRole('radio', { name: 'Cada semana' })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Cada 2 semanas' })).toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: 'Cada día' })).not.toBeInTheDocument();

    rerender(
      <SchedulePopover
        accountId={1}
        workshopType="daily_stories"
        schedule={{ freq: 'daily', day: 0, hour: 7, timezone: 'Asia/Kuching' }}
        enabled={true}
        onClose={vi.fn()}
      />
    );

    expect(screen.getByRole('radio', { name: 'Cada día' })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Cada semana' })).toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: 'Cada 2 semanas' })).not.toBeInTheDocument();

    rerender(
      <SchedulePopover
        accountId={1}
        workshopType="repurposing_evergreen"
        schedule={{ freq: 'weekly', day: 0, hour: 6, timezone: 'UTC' }}
        enabled={true}
        onClose={vi.fn()}
      />
    );
    expect(screen.queryByRole('radio', { name: 'Cada día' })).not.toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Cada semana' })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Cada 2 semanas' })).toBeInTheDocument();
  });

  test('chips de día ocultos en diario y un único día seleccionable en semanal', () => {
    render(
      <SchedulePopover
        accountId={1}
        workshopType="daily_stories"
        schedule={{ freq: 'daily', day: 0, hour: 7, timezone: 'Asia/Kuching' }}
        enabled={true}
        onClose={vi.fn()}
      />
    );

    expect(screen.queryByRole('radiogroup', { name: /día/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('radio', { name: 'Cada semana' }));

    const dayGroup = screen.getByRole('radiogroup', { name: /día/i });
    expect(dayGroup).toBeInTheDocument();

    const monday = screen.getByRole('radio', { name: /lunes/i });
    const friday = screen.getByRole('radio', { name: /viernes/i });
    expect(monday).toHaveAttribute('aria-checked', 'true');
    expect(friday).toHaveAttribute('aria-checked', 'false');

    fireEvent.click(friday);
    expect(friday).toHaveAttribute('aria-checked', 'true');
    expect(monday).toHaveAttribute('aria-checked', 'false');
  });

  test('deslizador de hora entera, zona de la cuenta visible y tira de 14 días', () => {
    // Reloj fijo (lunes 7 dic 2026, 10:00 en Kuching): con la fecha real, un viernes
    // después de las 18:00 la tira solo tendría una ejecución futura.
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-07T02:00:00Z'));
    onTestFinished(() => {
      vi.useRealTimers();
    });

    render(
      <SchedulePopover
        accountId={1}
        workshopType="editorial_planner"
        schedule={{ freq: 'weekly', day: 4, hour: 18, timezone: 'Asia/Kuching' }}
        enabled={true}
        onClose={vi.fn()}
      />
    );

    const slider = screen.getByRole('slider', { name: /hora/i });
    expect(slider).toHaveAttribute('min', '0');
    expect(slider).toHaveAttribute('max', '23');
    expect(slider).toHaveAttribute('step', '1');
    expect(slider).toHaveValue('18');
    expect(screen.getByText('18:00')).toBeInTheDocument();

    fireEvent.change(slider, { target: { value: '20' } });
    expect(screen.getByText('20:00')).toBeInTheDocument();

    expect(screen.getByText(/Asia\/Kuching|Kuching/i)).toBeInTheDocument();

    const strip = screen.getByRole('img', { name: /próximas ejecuciones|14 días/i });
    expect(strip).toBeInTheDocument();
    expect(strip.querySelectorAll('.cell, [data-testid="strip-day"]').length).toBe(14);
    expect(strip.querySelectorAll('.run, [data-run="true"]').length).toBeGreaterThanOrEqual(2);
    expect(strip.querySelectorAll('.plan, [data-plan="true"]').length).toBe(7);
  });

  test('muestra Próxima ejecución y en el Editorial indica la semana que planifica y avisa si cae en lunes', () => {
    render(
      <SchedulePopover
        accountId={1}
        workshopType="editorial_planner"
        schedule={{ freq: 'weekly', day: 4, hour: 18, timezone: 'Asia/Kuching' }}
        enabled={true}
        onClose={vi.fn()}
      />
    );

    expect(screen.getByText(/Próxima ejecución:/i)).toBeInTheDocument();
    expect(screen.getByText(/Planificar[áa] la semana del/i)).toBeInTheDocument();
    expect(screen.getByText(/viernes a domingo/i)).toBeInTheDocument();
    expect(screen.queryByText(/la semana ya ha empezado/i)).not.toBeInTheDocument();

    // Al elegir lunes (day=0), avisa de que la semana ya habrá empezado
    fireEvent.click(screen.getByRole('radio', { name: /lunes/i }));
    expect(screen.getByText(/la semana ya ha empezado/i)).toBeInTheDocument();
  });

  test('con interruptor apagado indica Sin próxima ejecución', () => {
    render(
      <SchedulePopover
        accountId={1}
        workshopType="radar_intelligence"
        schedule={{ freq: 'weekly', day: 0, hour: 7, timezone: 'UTC' }}
        enabled={false}
        onClose={vi.fn()}
      />
    );

    expect(screen.getByText(/Sin próxima ejecución/i)).toBeInTheDocument();
  });

  test('muestra nota ámbar si la fábrica tiene algo sin revisar', () => {
    const { rerender } = render(
      <SchedulePopover
        accountId={1}
        workshopType="daily_stories"
        schedule={{ freq: 'daily', day: 0, hour: 7, timezone: 'UTC' }}
        enabled={true}
        hasPendingWork={true}
        onClose={vi.fn()}
      />
    );

    expect(screen.getByText(/tiene algo sin revisar/i)).toBeInTheDocument();
    expect(screen.getByText(/Telegram/i)).toBeInTheDocument();

    rerender(
      <SchedulePopover
        accountId={1}
        workshopType="daily_stories"
        schedule={{ freq: 'daily', day: 0, hour: 7, timezone: 'UTC' }}
        enabled={true}
        hasPendingWork={false}
        onClose={vi.fn()}
      />
    );

    expect(screen.queryByText(/tiene algo sin revisar/i)).not.toBeInTheDocument();
  });

  test('Guardar llama a workshopsApi.setSchedule con el cuerpo esperado y avisa al padre', async () => {
    const savedPayload = {
      workshop_type: 'editorial_planner' as const,
      schedule: { freq: 'weekly' as const, day: 4, hour: 19 },
      next_run: '2026-11-27T11:00:00Z',
      plans_week_of: '2026-11-30',
    };
    vi.mocked(workshopsApi.setSchedule).mockResolvedValueOnce(savedPayload);
    const onSaved = vi.fn();
    const onClose = vi.fn();

    render(
      <SchedulePopover
        accountId={7}
        workshopType="editorial_planner"
        schedule={{ freq: 'weekly', day: 6, hour: 22, timezone: 'Asia/Kuching' }}
        enabled={true}
        onSaved={onSaved}
        onClose={onClose}
      />
    );

    fireEvent.click(screen.getByRole('radio', { name: /viernes/i }));
    fireEvent.change(screen.getByRole('slider', { name: /hora/i }), { target: { value: '19' } });
    fireEvent.click(screen.getByRole('button', { name: /Guardar/i }));

    await waitFor(() => {
      expect(workshopsApi.setSchedule).toHaveBeenCalledWith({
        account_id: 7,
        workshop_type: 'editorial_planner',
        freq: 'weekly',
        day: 4,
        hour: 19,
      });
    });
    expect(onSaved).toHaveBeenCalledWith(savedPayload);
    expect(onClose).toHaveBeenCalled();
  });

  test('error 422 al guardar muestra alerta visible y mantiene el popover abierto', async () => {
    vi.mocked(workshopsApi.setSchedule).mockRejectedValueOnce(
      new ApiError(422, 'Frecuencia no permitida para esta fábrica')
    );
    const onClose = vi.fn();

    render(
      <SchedulePopover
        accountId={1}
        workshopType="editorial_planner"
        schedule={{ freq: 'weekly', day: 6, hour: 22, timezone: 'UTC' }}
        enabled={true}
        onClose={onClose}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Guardar/i }));

    const alert = await screen.findByRole('alert');
    expect(alert).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  test('en móvil se presenta como bottom sheet modal y en escritorio como popover', () => {
    window.innerWidth = 375;
    const onClose = vi.fn();
    const { container, rerender } = render(
      <SchedulePopover
        accountId={1}
        workshopType="daily_stories"
        schedule={{ freq: 'daily', day: 0, hour: 7, timezone: 'UTC' }}
        enabled={true}
        onClose={onClose}
      />
    );

    const dialogMobile = screen.getByRole('dialog');
    expect(dialogMobile).toHaveAttribute('aria-modal', 'true');
    expect(container.querySelector('.schedule-sheet, .sheet, [data-variant="sheet"]')).toBeTruthy();

    window.innerWidth = 1280;
    window.dispatchEvent(new Event('resize'));
    rerender(
      <SchedulePopover
        accountId={1}
        workshopType="daily_stories"
        schedule={{ freq: 'daily', day: 0, hour: 7, timezone: 'UTC' }}
        enabled={true}
        onClose={onClose}
      />
    );

    const dialogDesktop = screen.getByRole('dialog');
    expect(dialogDesktop).not.toHaveAttribute('aria-modal', 'true');
  });

  test('pulsar Escape cierra el popover', () => {
    const onClose = vi.fn();

    render(
      <SchedulePopover
        accountId={1}
        workshopType="daily_stories"
        schedule={{ freq: 'daily', day: 0, hour: 7, timezone: 'UTC' }}
        enabled={true}
        onClose={onClose}
      />
    );

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  test('AD-9: Editorial en lunes limita la hora a 0-6, ajusta una hora mayor y explica el motivo', async () => {
    vi.mocked(workshopsApi.setSchedule).mockResolvedValueOnce({
      workshop_type: 'editorial_planner',
      schedule: { freq: 'weekly', day: 0, hour: 6 },
      next_run: '2026-12-14T06:00:00Z',
      plans_week_of: '2026-12-14',
    });

    const { rerender } = render(
      <SchedulePopover
        accountId={1}
        workshopType="editorial_planner"
        schedule={{ freq: 'weekly', day: 6, hour: 22, timezone: 'UTC' }}
        enabled={true}
        onClose={vi.fn()}
      />
    );

    const slider = screen.getByRole('slider', { name: /hora/i });
    expect(slider).toHaveAttribute('max', '23');

    // Al elegir lunes (day=0), la hora 22 se ajusta a 6 (06:00), el máximo pasa a 6 y explica el motivo
    fireEvent.click(screen.getByRole('radio', { name: /lunes/i }));
    expect(slider).toHaveAttribute('min', '0');
    expect(slider).toHaveAttribute('max', '6');
    expect(slider).toHaveValue('6');
    expect(screen.getByText('06:00')).toBeInTheDocument();
    expect(screen.getByText(/00:00.*06:00|hasta las 06:00/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Guardar/i }));
    await waitFor(() => {
      expect(workshopsApi.setSchedule).toHaveBeenCalledWith(
        expect.objectContaining({
          workshop_type: 'editorial_planner',
          day: 0,
          hour: 6,
        })
      );
    });

    // Al volver a viernes, recupera el rango 0-23
    fireEvent.click(screen.getByRole('radio', { name: /viernes/i }));
    expect(screen.getByRole('slider', { name: /hora/i })).toHaveAttribute('max', '23');

    // En otra fábrica (Radar) el lunes sigue permitiendo hasta las 23:00
    rerender(
      <SchedulePopover
        accountId={1}
        workshopType="radar_intelligence"
        schedule={{ freq: 'weekly', day: 0, hour: 22, timezone: 'UTC' }}
        enabled={true}
        onClose={vi.fn()}
      />
    );
    const radarSlider = screen.getByRole('slider', { name: /hora/i });
    expect(radarSlider).toHaveAttribute('max', '23');
    expect(radarSlider).toHaveValue('22');
  });
});
