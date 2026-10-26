import React from 'react';
import { render, screen, within, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi } from 'vitest';
import Sidebar from '../components/layout/Sidebar';

const mockLogout = vi.fn();
const mockNavigate = vi.fn();

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ logout: mockLogout }),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

describe('Sidebar', () => {
  test('muestra los 7 ítems de navegación en orden con enlace a Studio', () => {
    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <Sidebar />
      </MemoryRouter>
    );

    const items = within(screen.getByRole('list')).getAllByRole('link');
    expect(items.map((item) => item.textContent)).toEqual([
      'Dashboard', 'Planner', 'Studio', 'Analytics', 'Hermes Mind', 'Estrategia', 'Settings',
    ]);
    const studioLink = screen.getByRole('link', { name: 'Studio' });
    expect(studioLink).toHaveAttribute('href', '/studio');
    expect(studioLink.querySelector('i')).toHaveClass('bi-palette2');
  });

  test('marca la clase active en el enlace de Studio cuando la ruta es /studio', () => {
    render(
      <MemoryRouter initialEntries={['/studio']}>
        <Sidebar />
      </MemoryRouter>
    );

    const studioLink = screen.getByRole('link', { name: 'Studio' });
    expect(studioLink).toHaveClass('active');

    const plannerLink = screen.getByRole('link', { name: 'Planner' });
    expect(plannerLink).not.toHaveClass('active');
  });

  test('botón Cerrar Sesión ejecuta logout y navega a /login', () => {
    render(
      <MemoryRouter>
        <Sidebar />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /Cerrar Sesión/i }));
    expect(mockLogout).toHaveBeenCalledTimes(1);
    expect(mockNavigate).toHaveBeenCalledWith('/login');
  });
});
