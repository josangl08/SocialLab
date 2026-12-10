import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect } from 'vitest';
import MediaSafeZonePreview from '../components/studio/MediaSafeZonePreview';

describe('MediaSafeZonePreview — Story (specs/zonas-seguras, AD-12)', () => {
  test('Story: marco 9:16 visible desde el inicio; al activar muestra solo la franja superior', () => {
    render(<MediaSafeZonePreview src="https://s.test/a.jpg" kind="story" />);

    const frame = screen.getByTestId('safe-zone-media-frame');
    expect(frame).toHaveAttribute('data-kind', 'story');
    expect(frame.style.aspectRatio.replace(/\s/g, '')).toBe('9/16');
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(frame).toContainElement(screen.getByTestId('safe-zone-overlay'));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'story');
    expect(screen.getByTestId('safe-zone-top')).toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-bottom')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
    expect(screen.getByTestId('safe-zone-media-frame')).toBeInTheDocument();
  });
});
