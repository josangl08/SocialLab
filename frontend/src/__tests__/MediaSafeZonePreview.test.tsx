import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect } from 'vitest';
import MediaSafeZonePreview from '../components/studio/MediaSafeZonePreview';

describe('MediaSafeZonePreview (specs/zonas-seguras, previsualizador único AD-12)', () => {
  test('estado inicial: marco 4:5 e imagen visibles, interruptor apagado y overlay oculto', () => {
    render(<MediaSafeZonePreview src="https://s.test/a.jpg" kind="feed" />);

    const frame = screen.getByTestId('safe-zone-media-frame');
    expect(frame).toHaveAttribute('data-kind', 'feed');
    expect(frame.style.aspectRatio.replace(/\s/g, '')).toBe('4/5');
    expect(frame.querySelector('img')).toHaveAttribute('src', 'https://s.test/a.jpg');
    expect(screen.getByLabelText(/Zonas seguras/i)).toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
  });

  test('Feed: encender añade el marco 3:4 sobre el mismo frame; apagar quita solo el overlay', () => {
    const { container } = render(<MediaSafeZonePreview src="https://s.test/a.jpg" kind="feed" />);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    const frame = screen.getByTestId('safe-zone-media-frame');
    expect(frame).toContainElement(screen.getByTestId('safe-zone-overlay'));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'feed');
    expect(screen.getByTestId('safe-zone-feed-frame')).toBeInTheDocument();
    expect(screen.getAllByTestId('safe-zone-media-frame')).toHaveLength(1);
    expect(container.querySelectorAll('img')).toHaveLength(1);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
    expect(screen.getByTestId('safe-zone-media-frame')).toBeInTheDocument();
    expect(container.querySelectorAll('img')).toHaveLength(1);
  });

  test('Reel: marco 9:16 visible desde el inicio con franjas superior, inferior y lateral derecha al activar', () => {
    render(<MediaSafeZonePreview src="https://s.test/a.jpg" kind="reel" />);

    const frame = screen.getByTestId('safe-zone-media-frame');
    expect(frame).toHaveAttribute('data-kind', 'reel');
    expect(frame.style.aspectRatio.replace(/\s/g, '')).toBe('9/16');
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(frame).toContainElement(screen.getByTestId('safe-zone-top'));
    expect(frame).toContainElement(screen.getByTestId('safe-zone-bottom'));
    expect(frame).toContainElement(screen.getByTestId('safe-zone-right'));
  });

  test('un vídeo se muestra como <video> silenciado dentro del marco único desde el inicio', () => {
    render(<MediaSafeZonePreview src="https://s.test/a.mp4" isVideo kind="reel" />);

    const frame = screen.getByTestId('safe-zone-media-frame');
    const video = frame.querySelector('video');
    expect(video).not.toBeNull();
    expect(video).toHaveAttribute('src', 'https://s.test/a.mp4');
    expect(video?.muted).toBe(true);
    expect(frame.querySelector('img')).toBeNull();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(frame).toContainElement(screen.getByTestId('safe-zone-overlay'));
    expect(frame.querySelector('video')).toBe(video);
  });
});
