import { render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { ReviewWeek, type ReviewWeekPiece } from '../components/studio/zones/ReviewWeek';

describe('ReviewWeek Component', () => {
  const mockPieces: ReviewWeekPiece[] = [
    {
      ref: 'produce:0',
      stepKey: 'produce',
      slotIndex: 0,
      title: 'Monday · Post de producto',
      format: 'post',
      caption: 'Caption lunes',
      piece: { day: 'Monday', drive_file_id: 'drive-1' },
      issues: [],
    },
    {
      ref: 'produce:1',
      stepKey: 'produce',
      slotIndex: 1,
      title: 'Tuesday · Carrusel educativo',
      format: 'carousel',
      caption: 'Caption martes',
      piece: { day: 'Tuesday', drive_file_id: 'drive-2' },
      issues: ['4:5 aspect ratio required'],
    },
    {
      ref: 'produce:2',
      stepKey: 'produce',
      slotIndex: 2,
      title: 'Wednesday · Reel opinión',
      format: 'reel',
      caption: 'Caption miércoles mañana',
      piece: { day: 'Wednesday', drive_file_id: 'drive-3' },
      issues: [],
    },
    {
      ref: 'produce:3',
      stepKey: 'produce',
      slotIndex: 3,
      title: 'Wednesday · Story flash',
      format: 'story',
      caption: 'Caption miércoles tarde',
      piece: { day: 'Wednesday', drive_file_id: 'drive-4' },
      issues: [],
    },
    {
      ref: 'produce:4',
      stepKey: 'produce',
      slotIndex: 4,
      title: 'Thursday · Post testimonio',
      format: 'post',
      caption: 'Caption jueves',
      piece: { day: 'Thursday', drive_file_id: 'drive-5' },
      issues: [],
    },
    {
      ref: 'produce:5',
      stepKey: 'produce',
      slotIndex: 5,
      title: 'Friday · Post tip',
      format: 'post',
      caption: 'Caption viernes',
      piece: { day: 'Friday', drive_file_id: 'drive-6' },
      issues: [],
    },
    {
      ref: 'produce:6',
      stepKey: 'produce',
      slotIndex: 6,
      title: 'Sunday · Story resumen',
      format: 'story',
      caption: 'Caption domingo',
      piece: { day: 'Sunday', drive_file_id: 'drive-7' },
      issues: [],
    },
  ];

  test('renderiza 7 columnas para los días de la semana (Lun a Dom)', () => {
    render(<ReviewWeek pieces={mockPieces} selectedRef="produce:0" onSelectPiece={vi.fn()} />);

    // Rejilla de semana con prefijo rvw-
    const grid = screen.getByRole('region', { name: /Vista semanal|Semana de revisión/i });
    expect(grid).toBeInTheDocument();

    // Comprueba encabezados de los 7 días
    expect(screen.getByText(/Lun/i)).toBeInTheDocument();
    expect(screen.getByText(/Mar/i)).toBeInTheDocument();
    expect(screen.getByText(/Mié/i)).toBeInTheDocument();
    expect(screen.getByText(/Jue/i)).toBeInTheDocument();
    expect(screen.getByText(/Vie/i)).toBeInTheDocument();
    expect(screen.getByText(/Sáb/i)).toBeInTheDocument();
    expect(screen.getByText(/Dom/i)).toBeInTheDocument();

    // 7 celdas para las 7 piezas
    const cells = screen.getAllByTestId('rvw-cell');
    expect(cells).toHaveLength(7);
  });

  test('muestra miniatura, formato y estado en cada celda', () => {
    render(<ReviewWeek pieces={mockPieces} selectedRef="produce:0" onSelectPiece={vi.fn()} />);

    // Insignias de formato presentes
    expect(screen.getAllByText(/post/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/carrusel/i)).toBeInTheDocument();
    expect(screen.getByText(/reel/i)).toBeInTheDocument();
    expect(screen.getAllByText(/story/i).length).toBeGreaterThan(0);

    // Estado con incidencias señalado en la pieza con issues
    expect(screen.getByText(/incidencia/i)).toBeInTheDocument();
  });

  test('pulsar una celda llama a onSelectPiece con su ref', () => {
    const onSelectPiece = vi.fn();
    render(<ReviewWeek pieces={mockPieces} selectedRef="produce:0" onSelectPiece={onSelectPiece} />);

    const cells = screen.getAllByTestId('rvw-cell');
    fireEvent.click(cells[2]); // Miércoles reel

    expect(onSelectPiece).toHaveBeenCalledWith('produce:2');
  });

  test('resalta la celda seleccionada con indicador activo', () => {
    render(<ReviewWeek pieces={mockPieces} selectedRef="produce:1" onSelectPiece={vi.fn()} />);

    const cells = screen.getAllByTestId('rvw-cell');
    // La celda seleccionada debe tener la clase rvw-cell--selected o aria-selected=true
    expect(cells[1]).toHaveAttribute('aria-selected', 'true');
    expect(cells[0]).not.toHaveAttribute('aria-selected', 'true');
  });

  test('varias piezas el mismo día se apilan dentro de la misma columna', () => {
    render(<ReviewWeek pieces={mockPieces} selectedRef="produce:2" onSelectPiece={vi.fn()} />);

    const wednesdayCol = screen.getByTestId('rvw-day-col-wednesday');
    expect(wednesdayCol).toBeInTheDocument();
    // Miércoles tiene dos piezas (produce:2 reel y produce:3 story)
    const wednesdayCells = wednesdayCol.querySelectorAll('[data-testid="rvw-cell"]');
    expect(wednesdayCells).toHaveLength(2);
  });

  test('una sola pieza sigue funcionando sin romper la estructura de 7 días', () => {
    render(<ReviewWeek pieces={[mockPieces[0]]} selectedRef="produce:0" onSelectPiece={vi.fn()} />);

    expect(screen.getByText(/Lun/i)).toBeInTheDocument();
    expect(screen.getByText(/Dom/i)).toBeInTheDocument();
    expect(screen.getAllByTestId('rvw-cell')).toHaveLength(1);
  });
});
