import { useEffect, useLayoutEffect, useRef } from 'react';
import type React from 'react';

interface UseAccountModalBehaviorOptions {
  submitting: boolean;
  onClose: () => void;
}

/** Comportamiento común de los modales de cuenta: foco inicial seguro, Escape y trampa de Tab. */
export function useAccountModalBehavior({ submitting, onClose }: UseAccountModalBehaviorOptions) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const keepBtnRef = useRef<HTMLButtonElement>(null);

  // En el commit, para que el foco ya esté puesto cuando el modal aparece en pantalla.
  useLayoutEffect(() => {
    keepBtnRef.current?.focus();
  }, []);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [submitting, onClose]);

  const handleDialogKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'Tab' || !dialogRef.current) return;
    const focusables = Array.from(
      dialogRef.current.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled)')
    );
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  const handleScrimClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (e.target === e.currentTarget && !submitting) {
      onClose();
    }
  };

  return { dialogRef, keepBtnRef, handleDialogKeyDown, handleScrimClick };
}
