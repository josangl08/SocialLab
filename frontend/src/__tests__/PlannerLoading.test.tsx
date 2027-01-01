import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import CalendarView from '../components/calendar/CalendarView';
import { AuthImage } from '../components/media/AuthImage';
import { MonthlyCampaignBlock } from '../components/planner/MonthlyCampaignBlock';
import { readCalendarMemory, saveCalendarMemory } from '../components/calendar/calendarMemory';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'test-token' }),
}));

describe('Carga del Planner con la forma de la pantalla', () => {
  beforeEach(() => {
    globalThis.fetch = vi.fn(() => new Promise<Response>(() => {})) as unknown as typeof fetch;
  });

  test('el calendario se pinta entero mientras llegan las publicaciones, sin anunciar que está vacío', () => {
    render(
      <MemoryRouter>
        <CalendarView date={new Date(2027, 0, 15)} view="month" timezone="UTC" />
      </MemoryRouter>,
    );

    expect(screen.getByRole('status')).toHaveTextContent('Cargando publicaciones');
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByLabelText('Leyenda del calendario')).toBeInTheDocument();
    expect(screen.queryByTestId('photo-placeholder')).not.toBeInTheDocument();
  });

  test('la campaña muestra sus cuatro semanas mientras se leen las cuentas', () => {
    render(
      <MemoryRouter>
        <MonthlyCampaignBlock accountId={null} pending currentDate={new Date(2027, 0, 15)} />
      </MemoryRouter>,
    );

    expect(screen.getByRole('status')).toHaveTextContent('Cargando la campaña de enero');
    expect(screen.getByText('1–7 ene')).toBeInTheDocument();
    expect(screen.getByText('22–31 ene')).toBeInTheDocument();
  });

  test('la ilustración de espera dura hasta que la foto se ha descargado', () => {
    const { container } = render(
      <AuthImage placeholderArt src="https://cdn.example.test/1.jpg" alt="foto" />,
    );
    const img = container.querySelector('img') as HTMLImageElement;

    expect(img).toHaveClass('sl-img-loading');
    fireEvent.load(img);
    expect(img).not.toHaveClass('sl-img-loading');
  });

  test('con la última visita recordada, sus días muestran la espera antes de que llegue la lista', () => {
    const token = `x.${btoa(JSON.stringify({ sub: 'u1' }))}.y`;
    saveCalendarMemory(token, [
      { status: 'scheduled', scheduled_at: '2027-01-12T10:00:00Z', created_at: '2027-01-01T00:00:00Z', content: 'secreto' } as Post,
    ]);

    expect(readCalendarMemory(token)).toEqual([{ at: '2027-01-12T10:00:00Z', status: 'scheduled', billy: false }]);
    expect(localStorage.getItem('sl-calendar-days:v1:u1')).not.toContain('secreto');
    expect(readCalendarMemory(`x.${btoa(JSON.stringify({ sub: 'otro' }))}.y`)).toEqual([]);
  });
});
