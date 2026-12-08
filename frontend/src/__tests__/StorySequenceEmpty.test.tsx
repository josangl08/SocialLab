import { render, screen } from '@testing-library/react';
import { describe, expect, test } from 'vitest';
import { StorySequence } from '../components/studio/StorySequence';
import type { StoryFrame } from '../types';

describe('StorySequence with empty sequence (StorySequenceEmpty)', () => {
  test('con sequence=[] muestra un aviso de que no hay frames y no el formulario de generar', () => {
    render(<StorySequence accountId={1} sequence={[]} />);

    // No debe mostrar el formulario ni el botón de generar
    expect(screen.queryByRole('button', { name: /generar stories del día/i })).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/tema del día/i)).not.toBeInTheDocument();

    // No debe renderizar la lista de frames
    expect(screen.queryByRole('list', { name: /secuencia de stories/i })).not.toBeInTheDocument();

    // Debe mostrar el aviso de que no hay frames en la secuencia
    expect(screen.getByText(/sin frames en esta secuencia/i)).toBeInTheDocument();
  });

  test('sin prop sequence muestra el formulario de generación y no el aviso de secuencia vacía', () => {
    render(<StorySequence accountId={1} />);

    expect(screen.getByRole('button', { name: /generar stories del día/i })).toBeInTheDocument();
    expect(screen.queryByText(/sin frames en esta secuencia/i)).not.toBeInTheDocument();
  });

  test('con sequence con frames renderiza los frames y no el aviso de vacío ni el formulario', () => {
    const mockFrames: StoryFrame[] = [
      {
        index: 1,
        role: 'hook',
        text: 'Primer frame de la historia',
        sticker: 'none',
        sticker_payload: null,
      },
    ];

    render(<StorySequence accountId={1} sequence={mockFrames} />);

    expect(screen.queryByRole('button', { name: /generar stories del día/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/sin frames en esta secuencia/i)).not.toBeInTheDocument();
    expect(screen.getByRole('list', { name: /secuencia de stories/i })).toBeInTheDocument();
    expect(screen.getByText('Primer frame de la historia')).toBeInTheDocument();
  });
});
