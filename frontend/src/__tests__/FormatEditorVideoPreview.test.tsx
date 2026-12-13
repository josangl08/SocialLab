import { render, screen } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import FormatEditor from '../components/studio/FormatEditor';

vi.mock('../api/content', () => ({
  contentApi: {
    getHookFormulas: () => Promise.resolve([{ id: 1, name: 'Gancho prueba', template: 'Plantilla', best_for: [] }]),
  },
}));

const renderEditor = async (mediaUrl: string) => {
  const utils = render(
    <FormatEditor
      format="reel"
      onFormatChange={vi.fn()}
      caption=""
      onCaptionChange={vi.fn()}
      mediaFile={null}
      onMediaFileChange={vi.fn()}
      mediaUrl={mediaUrl}
      scheduledAt=""
      onScheduledAtChange={vi.fn()}
      strategyMode="personal_storyline"
      hasTelegram={false}
      onSave={vi.fn().mockResolvedValue(undefined)}
    />
  );
  await screen.findByRole('option', { name: /Gancho prueba/i });
  return utils;
};

describe('FormatEditor — previsualización del medio (AD-12)', () => {
  test('un vídeo se muestra con <video> silenciado dentro del único previsualizador, sin <img>', async () => {
    const { container } = await renderEditor('https://s.test/a.mp4');

    const frame = screen.getByTestId('safe-zone-media-frame');
    const video = frame.querySelector('video');
    expect(video).not.toBeNull();
    expect(video).toHaveAttribute('src', 'https://s.test/a.mp4');
    expect(video?.muted).toBe(true);
    expect(container.querySelectorAll('img')).toHaveLength(0);
  });

  test('una imagen se muestra con <img> dentro del único previsualizador, sin <video>', async () => {
    const { container } = await renderEditor('https://s.test/a.jpg');

    const frame = screen.getByTestId('safe-zone-media-frame');
    expect(frame.querySelector('img')).toHaveAttribute('src', 'https://s.test/a.jpg');
    expect(container.querySelectorAll('img')).toHaveLength(1);
    expect(container.querySelector('video')).toBeNull();
  });
});
