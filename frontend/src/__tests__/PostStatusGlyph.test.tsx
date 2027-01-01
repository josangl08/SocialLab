import { render, screen } from '@testing-library/react';
import { describe, expect, test } from 'vitest';
import PostStatusGlyph from '../components/posts/PostStatusGlyph';

const DISTINCT_STATUSES: Array<{ status: string; label: string }> = [
  { status: 'proposal', label: 'Propuesta por revisar' },
  { status: 'draft', label: 'Borrador' },
  { status: 'scheduled', label: 'Programada' },
  { status: 'published', label: 'Publicada' },
  { status: 'failed', label: 'No publicada' },
  { status: 'publish_uncertain', label: 'Sin confirmar' },
  { status: 'sent_to_telegram', label: 'Enviada a Telegram' },
];

describe('PostStatusGlyph (Estado con forma y texto)', () => {
  test('cada estado tiene un glifo SVG con forma distinta y su nombre accesible', () => {
    const shapes = new Map<string, string>();

    for (const { status, label } of DISTINCT_STATUSES) {
      const { container, unmount } = render(<PostStatusGlyph status={status} />);
      const svg = container.querySelector('svg');
      expect(svg).not.toBeNull();
      expect(screen.getByRole('img', { name: label })).toBeInTheDocument();

      const markup = svg!.innerHTML.replace(/\s+/g, ' ').trim();
      expect(markup.length).toBeGreaterThan(0);
      shapes.set(status, markup);
      unmount();
    }

    // Todos los glifos son distintos entre sí (no dependen solo del color)
    const uniqueShapes = new Set(shapes.values());
    expect(uniqueShapes.size).toBe(DISTINCT_STATUSES.length);
  });

  test('sequence_done comparte glifo y etiqueta "Publicada" con published', () => {
    const pub = render(<PostStatusGlyph status="published" />);
    const pubShape = pub.container.querySelector('svg')!.innerHTML.replace(/\s+/g, ' ').trim();
    pub.unmount();

    const seq = render(<PostStatusGlyph status="sequence_done" />);
    expect(screen.getByRole('img', { name: 'Publicada' })).toBeInTheDocument();
    const seqShape = seq.container.querySelector('svg')!.innerHTML.replace(/\s+/g, ' ').trim();
    expect(seqShape).toBe(pubShape);
  });

  test('un estado desconocido cae a "Borrador" con el mismo glifo neutro', () => {
    const draft = render(<PostStatusGlyph status="draft" />);
    const draftShape = draft.container.querySelector('svg')!.innerHTML.replace(/\s+/g, ' ').trim();
    draft.unmount();

    const unknown = render(<PostStatusGlyph status="estado_desconocido" />);
    expect(screen.getByRole('img', { name: 'Borrador' })).toBeInTheDocument();
    const unknownShape = unknown.container.querySelector('svg')!.innerHTML.replace(/\s+/g, ' ').trim();
    expect(unknownShape).toBe(draftShape);
  });

  test('draft con isAiGenerated se muestra como "Propuesta por revisar"', () => {
    render(<PostStatusGlyph status="draft" isAiGenerated showLabel />);
    expect(screen.getByText('Propuesta por revisar')).toBeInTheDocument();
  });

  test.each(DISTINCT_STATUSES)('con showLabel muestra el texto "$label" para $status', ({ status, label }) => {
    render(<PostStatusGlyph status={status} showLabel />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});
