import React, { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { useLocation } from 'react-router-dom';
import Sidebar from './Sidebar';
import './MainLayout.css'; // Para estilos específicos del layout

interface MainLayoutProps {
  children: ReactNode;
}

const MainLayout: React.FC<MainLayoutProps> = ({ children }) => {
  // Solo en móvil: la barra lateral se abre desde la barra superior
  const [navOpen, setNavOpen] = useState(false);
  const closeNav = () => setNavOpen(false);
  // La rejilla de puntos del fondo solo se pinta en Studio
  const isStudio = useLocation().pathname.startsWith('/studio');

  useEffect(() => {
    if (!navOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setNavOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [navOpen]);

  return (
    <div className={`d-flex main-layout-container${isStudio ? ' main-layout-container--grid' : ''}`}>
      <header className="mobile-topbar d-md-none">
        <button
          type="button"
          className="mobile-topbar__toggle"
          aria-label="Abrir menú"
          aria-controls="main-sidebar"
          aria-expanded={navOpen}
          onClick={() => setNavOpen(true)}
        >
          <i className="bi bi-list" />
        </button>
        <span className="mobile-topbar__brand fw-bold">SocialLab</span>
      </header>
      <Sidebar open={navOpen} onNavigate={closeNav} />
      {navOpen && <div className="sidebar-backdrop d-md-none" data-testid="sidebar-backdrop" onClick={closeNav} />}
      <main className="content-area p-4 flex-grow-1">
        {children}
      </main>
    </div>
  );
};

export default MainLayout;
