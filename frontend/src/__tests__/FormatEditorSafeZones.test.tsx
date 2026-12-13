import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import FormatEditor from '../components/studio/FormatEditor';

vi.mock('../api/content', () => ({
  contentApi: {
    getHookFormulas: () => Promise.resolve([{ id: 1, name: 'Gancho prueba', template: 'Plantilla', best_for: [] }]),
  },
}));

const renderEditor = async (props: Partial<React.ComponentProps<typeof FormatEditor>> = {}) => {
  const utils = render(
    <FormatEditor
      format="post"
      onFormatChange={vi.fn()}
      caption="Caption"
      onCaptionChange={vi.fn()}
      mediaFile={null}
      onMediaFileChange={vi.fn()}
      mediaUrl="https://s.test/a.jpg"
      scheduledAt="2030-10-15T18:00"
      onScheduledAtChange={vi.fn()}
      strategyMode="personal_storyline"
      hasTelegram={false}
      onSave={vi.fn().mockResolvedValue(undefined)}
      {...props}
    />
  );
  await screen.findByRole('option', { name: /Gancho prueba/i });
  return utils;
};

describe('FormatEditor — zonas seguras (specs/zonas-seguras, AD-12)', () => {
  test('con medio: previsualizador único visible desde el inicio y zonas apagadas; en Post dibuja guía de Feed', async () => {
    const { container } = await renderEditor();

    expect(screen.getByTestId('safe-zone-media-frame')).toHaveAttribute('data-kind', 'feed');
    expect(container.querySelectorAll('img')).toHaveLength(1);
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'feed');
    expect(container.querySelectorAll('img')).toHaveLength(1);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
    expect(screen.getByTestId('safe-zone-media-frame')).toBeInTheDocument();
  });

  test('en Reel muestra marco 9:16 y al activar dibuja las franjas del Reel', async () => {
    await renderEditor({ format: 'reel' });

    expect(screen.getByTestId('safe-zone-media-frame')).toHaveAttribute('data-kind', 'reel');
    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'reel');
  });

  test('en Carrusel muestra marco 4:5 y usa la guía de Feed', async () => {
    await renderEditor({ format: 'carousel' });

    expect(screen.getByTestId('safe-zone-media-frame')).toHaveAttribute('data-kind', 'feed');
    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'feed');
  });

  test('en Story muestra marco 9:16 y solo la franja superior', async () => {
    await renderEditor({ format: 'story' });

    expect(screen.getByTestId('safe-zone-media-frame')).toHaveAttribute('data-kind', 'story');
    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'story');
    expect(screen.getByTestId('safe-zone-top')).toBeInTheDocument();
    expect(screen.queryByTestId('safe-zone-bottom')).not.toBeInTheDocument();
  });

  test('sin medio no hay ni marco ni interruptor', async () => {
    await renderEditor({ mediaUrl: null });

    expect(screen.queryByTestId('safe-zone-media-frame')).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Zonas seguras/i)).not.toBeInTheDocument();
  });

  test('sin zona de medios (showMedia=false) no hay ni marco ni interruptor', async () => {
    await renderEditor({ showMedia: false });

    expect(screen.queryByTestId('safe-zone-media-frame')).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Zonas seguras/i)).not.toBeInTheDocument();
  });
});
