import { render, screen } from '@testing-library/react';
import { describe, test, expect } from 'vitest';
import { BillyAvatar } from '../components/studio/BillyAvatar';

const normalizeGeometry = (svg: SVGSVGElement): string => {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  const all = [clone, ...Array.from(clone.querySelectorAll('*'))];
  for (const el of all) {
    el.removeAttribute('class');
    el.removeAttribute('style');
    el.removeAttribute('opacity');
    // Mantenemos fill="none" frente a relleno sólido para distinguir anillo hueco de círculo relleno,
    // pero normalizamos cualquier color concreto a "COLOR".
    const fill = el.getAttribute('fill');
    if (fill && fill !== 'none') {
      el.setAttribute('fill', 'COLOR');
    }
    const stroke = el.getAttribute('stroke');
    if (stroke && stroke !== 'none') {
      el.setAttribute('stroke', 'COLOR');
    }
  }
  return clone.innerHTML.replace(/\s+/g, ' ').trim();
};

describe('BillyAvatar (specs/billy-identity/spec.md · AD-6 y AD-9)', () => {
  test('muestra los cuatro estados con role="img" y aria-label "Billy: <estado>" y admite label opcional', () => {
    const cases = [
      { state: 'idle' as const, expectedLabel: 'Billy: en reposo' },
      { state: 'working' as const, expectedLabel: 'Billy: trabajando' },
      { state: 'waiting' as const, expectedLabel: 'Billy: esperando' },
      { state: 'failed' as const, expectedLabel: 'Billy: fallo' },
    ];

    const { rerender } = render(<BillyAvatar state="idle" />);

    for (const { state, expectedLabel } of cases) {
      rerender(<BillyAvatar state={state} />);
      expect(screen.getByRole('img', { name: expectedLabel })).toBeInTheDocument();
    }

    rerender(<BillyAvatar state="working" label="Billy: trabajando en Editorial" />);
    expect(screen.getByRole('img', { name: 'Billy: trabajando en Editorial' })).toBeInTheDocument();
  });

  test('el estado no se transmite solo por color: los cuatro estados tienen geometría facial distinta a tamaño normal (> 28 px)', () => {
    const states = ['idle', 'working', 'waiting', 'failed'] as const;
    const geometries: string[] = [];

    const { unmount } = render(<div />);
    unmount();

    for (const state of states) {
      const { container, unmount: unmountItem } = render(<BillyAvatar state={state} size={56} />);
      const svgs = container.querySelectorAll('svg');
      expect(svgs.length).toBe(1);
      geometries.push(normalizeGeometry(svgs[0]));
      unmountItem();
    }

    expect(new Set(geometries).size).toBe(4);
  });

  test('variante pequeña (size <= 28 px, incluido el borde 28 px) omite boca y mejillas y añade glifo de estado con forma distinta por estado (AD-9)', () => {
    const states = ['idle', 'working', 'waiting', 'failed'] as const;
    const glyphShapes: string[] = [];

    for (const state of states) {
      const { container: smallContainer, unmount: unmountSmall } = render(
        <BillyAvatar state={state} size={24} />
      );
      const smallSvgs = smallContainer.querySelectorAll('svg');
      // En tamaño <= 28 px debe haber el SVG del avatar + el SVG del glifo de estado adyacente
      expect(smallSvgs.length).toBe(2);

      const faceSvgSmall = smallSvgs[0];
      const glyphSvg = smallSvgs[1];

      // Sin mejillas ni boca elíptica en la cara simplificada
      expect(faceSvgSmall.querySelectorAll('ellipse')).toHaveLength(0);
      glyphShapes.push(normalizeGeometry(glyphSvg));
      unmountSmall();
    }

    // Los 4 glifos de estado tienen formas geométricas distintas (círculo, anillo hueco, rombo, triángulo)
    expect(new Set(glyphShapes).size).toBe(4);

    // Límite exacto: 28 px es variante pequeña (sin mejillas y con glifo), 29 px es variante completa (con mejillas y sin glifo adyacente)
    const { container: at28, unmount: unmount28 } = render(<BillyAvatar state="idle" size={28} />);
    expect(at28.querySelectorAll('svg')).toHaveLength(2);
    expect(at28.querySelectorAll('svg')[0].querySelectorAll('ellipse')).toHaveLength(0);
    unmount28();

    const { container: at29, unmount: unmount29 } = render(<BillyAvatar state="idle" size={29} />);
    expect(at29.querySelectorAll('svg')).toHaveLength(1);
    expect(at29.querySelectorAll('svg')[0].querySelectorAll('ellipse').length).toBeGreaterThanOrEqual(2);
    unmount29();
  });

  test('usa estado en reposo y tamaño por defecto (> 28 px) cuando no se pasan props, y respeta size explícito', () => {
    const { container, rerender } = render(<BillyAvatar />);

    const img = screen.getByRole('img', { name: 'Billy: en reposo' });
    expect(img).toBeInTheDocument();

    const svg = container.querySelector('svg');
    expect(svg).not.toBeNull();
    const defaultWidth = Number(svg?.getAttribute('width'));
    const defaultHeight = Number(svg?.getAttribute('height'));
    expect(defaultWidth).toBeGreaterThan(28);
    expect(defaultHeight).toBe(defaultWidth);

    rerender(<BillyAvatar state="idle" size={64} />);
    const resizedSvg = container.querySelector('svg');
    expect(resizedSvg?.getAttribute('width')).toBe('64');
    expect(resizedSvg?.getAttribute('height')).toBe('64');
  });

  test('no se rompe ante un estado desconocido en tiempo de ejecución y cae a estado en reposo', () => {
    const { container, rerender } = render(
      <BillyAvatar state={'unknown_corrupted_state' as never} size={40} />
    );

    expect(screen.getByRole('img', { name: 'Billy: en reposo' })).toBeInTheDocument();
    expect(container.querySelectorAll('svg')).toHaveLength(1);

    rerender(<BillyAvatar state={'' as never} size={24} />);
    expect(screen.getByRole('img', { name: 'Billy: en reposo' })).toBeInTheDocument();
    expect(container.querySelectorAll('svg')).toHaveLength(2);
  });
});
