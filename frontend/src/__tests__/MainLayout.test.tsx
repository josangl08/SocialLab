import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi } from 'vitest';
import MainLayout from '../components/layout/MainLayout';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ logout: vi.fn() }),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

const renderLayout = (path = '/dashboard') =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <MainLayout>
        <p>Contenido</p>
      </MainLayout>
    </MemoryRouter>
  );

const nav = () => screen.getByRole('navigation', { name: 'Navegación principal' });

describe('MainLayout en móvil', () => {
  test('el botón de menú abre la barra lateral', () => {
    renderLayout();
    const toggle = screen.getByRole('button', { name: 'Abrir menú' });

    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(nav()).not.toHaveClass('sidebar--open');

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(nav()).toHaveClass('sidebar--open');
  });

  test('pulsar el fondo, Escape o un enlace cierran la barra lateral', () => {
    renderLayout();
    const toggle = screen.getByRole('button', { name: 'Abrir menú' });

    fireEvent.click(toggle);
    fireEvent.click(screen.getByTestId('sidebar-backdrop'));
    expect(nav()).not.toHaveClass('sidebar--open');

    fireEvent.click(toggle);
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(nav()).not.toHaveClass('sidebar--open');

    fireEvent.click(toggle);
    fireEvent.click(screen.getByRole('link', { name: 'Studio' }));
    expect(nav()).not.toHaveClass('sidebar--open');
    expect(screen.queryByTestId('sidebar-backdrop')).toBeNull();
  });
});

describe('MainLayout rejilla de fondo', () => {
  test('la rejilla de puntos solo se aplica en Studio', () => {
    const { container, unmount } = renderLayout('/studio');
    expect(container.querySelector('.main-layout-container')).toHaveClass('main-layout-container--grid');
    unmount();

    const other = renderLayout('/dashboard');
    expect(other.container.querySelector('.main-layout-container')).not.toHaveClass('main-layout-container--grid');
  });
});
