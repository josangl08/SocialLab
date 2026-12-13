import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import MediaSafeZonePreview from '../components/studio/MediaSafeZonePreview';
import FormatEditor from '../components/studio/FormatEditor';

vi.mock('../api/content', () => ({
  contentApi: {
    getHookFormulas: () => Promise.resolve([{ id: 1, name: 'Gancho prueba', template: 'Plantilla', best_for: [] }]),
  },
}));

const IMG = 'https://s.test/a.jpg';
const centered = { zoom: 1, x: 0.5, y: 0.5 };
const ratio = () => screen.getByTestId('safe-zone-media-frame').style.aspectRatio.replace(/\s/g, '');

describe('Previsualizador único (specs/zonas-seguras)', () => {
  test.each([
    ['feed', '4/5'],
    ['reel', '9/16'],
    ['story', '9/16'],
  ] as const)('%s: el marco se ve sin activar nada, con proporción %s y zonas ocultas', (kind, expected) => {
    const { container } = render(<MediaSafeZonePreview src={IMG} kind={kind} />);

    expect(ratio()).toBe(expected);
    expect(container.querySelectorAll('img')).toHaveLength(1);
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
  });

  test('las zonas seguras se superponen sobre ese mismo marco, sin duplicar la imagen', () => {
    const { container } = render(<MediaSafeZonePreview src={IMG} kind="reel" />);
    const frame = screen.getByTestId('safe-zone-media-frame');

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));

    expect(frame).toContainElement(screen.getByTestId('safe-zone-overlay'));
    expect(screen.getAllByTestId('safe-zone-media-frame')).toHaveLength(1);
    expect(container.querySelectorAll('img')).toHaveLength(1);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();
    expect(screen.getByTestId('safe-zone-media-frame')).toBeInTheDocument();
  });
});

describe('Controles de encuadre', () => {
  test('el control Zoom va de 1 a 4 y notifica el nuevo encuadre', () => {
    const onChange = vi.fn();
    render(<MediaSafeZonePreview src={IMG} kind="feed" framing={centered} onFramingChange={onChange} />);
    const zoom = screen.getByRole('slider', { name: /Zoom/i });

    expect(zoom).toHaveAttribute('min', '1');
    expect(zoom).toHaveAttribute('max', '4');
    fireEvent.change(zoom, { target: { value: '2' } });

    expect(onChange).toHaveBeenLastCalledWith({ zoom: 2, x: 0.5, y: 0.5 });
  });

  test.each([
    ['ArrowRight', 0.55, 0.5],
    ['ArrowLeft', 0.45, 0.5],
    ['ArrowDown', 0.5, 0.55],
    ['ArrowUp', 0.5, 0.45],
  ])('%s sobre el marco desplaza el encuadre', (key, x, y) => {
    const onChange = vi.fn();
    render(<MediaSafeZonePreview src={IMG} kind="feed" framing={centered} onFramingChange={onChange} />);

    fireEvent.keyDown(screen.getByTestId('safe-zone-media-frame'), { key });

    const next = onChange.mock.calls.at(-1)![0];
    expect(next.x).toBeCloseTo(x);
    expect(next.y).toBeCloseTo(y);
  });

  test('en el borde no se puede desplazar más allá', () => {
    const onChange = vi.fn();
    render(<MediaSafeZonePreview src={IMG} kind="feed" framing={{ zoom: 1, x: 1, y: 0 }} onFramingChange={onChange} />);
    const frame = screen.getByTestId('safe-zone-media-frame');

    fireEvent.keyDown(frame, { key: 'ArrowRight' });
    fireEvent.keyDown(frame, { key: 'ArrowUp' });

    for (const [next] of onChange.mock.calls) {
      expect(next.x).toBe(1);
      expect(next.y).toBe(0);
    }
  });

  test('un vídeo no tiene controles de encuadre', () => {
    render(<MediaSafeZonePreview src="https://s.test/a.mp4" isVideo kind="reel" onFramingChange={vi.fn()} />);

    expect(screen.getByTestId('safe-zone-media-frame').querySelector('video')).not.toBeNull();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
  });

  test('sin onFramingChange no hay controles de encuadre', () => {
    render(<MediaSafeZonePreview src={IMG} kind="feed" />);

    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
  });
});

describe('FormatEditor con previsualizador único', () => {
  const editor = (props: Partial<React.ComponentProps<typeof FormatEditor>> = {}) => (
    <FormatEditor
      format="post"
      onFormatChange={vi.fn()}
      caption="Caption"
      onCaptionChange={vi.fn()}
      mediaFile={null}
      onMediaFileChange={vi.fn()}
      mediaUrl={IMG}
      scheduledAt=""
      onScheduledAtChange={vi.fn()}
      strategyMode="personal_storyline"
      hasTelegram={false}
      onSave={vi.fn().mockResolvedValue(undefined)}
      {...props}
    />
  );

  test('la imagen aparece una sola vez y el marco sigue al formato elegido', async () => {
    const { container, rerender } = render(editor());
    await screen.findByRole('option', { name: /Gancho prueba/i });

    expect(container.querySelectorAll('img')).toHaveLength(1);
    expect(ratio()).toBe('4/5');
    rerender(editor({ format: 'story' }));
    expect(ratio()).toBe('9/16');
    rerender(editor({ format: 'carousel' }));
    expect(ratio()).toBe('4/5');
  });

  test('el botón de eliminar no tapa la superficie de arrastre', async () => {
    render(editor());
    await screen.findByRole('option', { name: /Gancho prueba/i });

    expect(screen.getByTestId('safe-zone-media-frame')).not.toContainElement(
      screen.getByRole('button', { name: /Eliminar imagen/i })
    );
  });

  test('en la Sala de Revisión (saveActions) no hay controles de encuadre', async () => {
    render(editor({ saveActions: <button type="button">Guardar</button> }));
    await screen.findByRole('option', { name: /Gancho prueba/i });

    expect(screen.getByTestId('safe-zone-media-frame')).toBeInTheDocument();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
  });
});
