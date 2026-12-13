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

const fileInput = (container: HTMLElement) => container.querySelector('input[type="file"]') as HTMLInputElement;

describe('FormatEditor — Story (specs/zonas-seguras, Story como formato manual)', () => {
  test('ofrece el formato Story y lo notifica al elegirlo', async () => {
    const onFormatChange = vi.fn();
    await renderEditor({ onFormatChange });

    fireEvent.click(screen.getByRole('button', { name: /^Story$/i }));
    expect(onFormatChange).toHaveBeenCalledWith('story');
  });

  test('con Story acepta foto y vídeo', async () => {
    const { container } = await renderEditor({ format: 'story' });

    expect(fileInput(container).getAttribute('accept')).toContain('image');
    expect(fileInput(container).getAttribute('accept')).toContain('video');
  });

  test('con Story: caption y fórmula de gancho desactivados, conservando el texto', async () => {
    await renderEditor({ format: 'story', caption: 'Texto que no se pierde' });

    const textarea = screen.getByLabelText(/Texto del Caption/i);
    expect(textarea).toBeDisabled();
    expect(textarea).toHaveValue('Texto que no se pierde');
    expect(screen.getByRole('combobox', { name: /gancho/i })).toBeDisabled();
    expect(screen.getByText(/El caption no se publica en las Stories/i)).toBeInTheDocument();
  });

  test('con Post el caption y el gancho siguen activos y sin el aviso', async () => {
    await renderEditor({ format: 'post' });

    expect(screen.getByLabelText(/Texto del Caption/i)).toBeEnabled();
    expect(screen.getByRole('combobox', { name: /gancho/i })).toBeEnabled();
    expect(screen.queryByText(/El caption no se publica en las Stories/i)).not.toBeInTheDocument();
  });

  test('allowStory={false} no ofrece el formato Story', async () => {
    await renderEditor({ allowStory: false });

    expect(screen.queryByRole('button', { name: /^Story$/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Reel$/i })).toBeInTheDocument();
  });

  test('con Story las zonas seguras usan el marco 9:16 de Story', async () => {
    await renderEditor({ format: 'story' });

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-media-frame')).toHaveAttribute('data-kind', 'story');
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'story');
  });
});
