import { render, screen } from '@testing-library/react';
import { describe, test, expect } from 'vitest';
import SafeZoneOverlay from '../components/studio/SafeZoneOverlay';

describe('SafeZoneOverlay (specs/zonas-seguras)', () => {
  test('Reel: marca franja superior, inferior y lateral derecha', () => {
    render(<SafeZoneOverlay kind="reel" />);

    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'reel');
    expect(screen.getByTestId('safe-zone-top')).toBeInTheDocument();
    expect(screen.getByTestId('safe-zone-bottom')).toBeInTheDocument();
    expect(screen.getByTestId('safe-zone-right')).toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-feed-frame')).not.toBeInTheDocument();
  });

  test('Story: marca solo la franja superior', () => {
    render(<SafeZoneOverlay kind="story" />);

    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'story');
    expect(screen.getByTestId('safe-zone-top')).toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-bottom')).not.toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-right')).not.toBeInTheDocument();
  });

  test('Feed: dibuja el marco 4:5', () => {
    render(<SafeZoneOverlay kind="feed" />);

    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'feed');
    expect(screen.getByTestId('safe-zone-feed-frame')).toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-top')).not.toBeInTheDocument();
  });

  test('no captura clics ni se anuncia a lectores de pantalla (la imagen sigue pulsable)', () => {
    render(<SafeZoneOverlay kind="reel" />);

    const root = screen.getByTestId('safe-zone-overlay');
    expect(root).toHaveStyle({ pointerEvents: 'none' });
    expect(root).toHaveAttribute('aria-hidden', 'true');
  });
});
