import { render, screen, fireEvent, within } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import type { PerformanceInsight, WorkshopHubItem } from '../types';

describe('WorkshopsHub Component', () => {
  const mockItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'working',
      summary: 'Planificando semana',
      substep_progress: 'paso 2 de 5',
      session_id: 'sess-123',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'needs_review',
      summary: 'Esperando elección de ángulo',
      session_id: 'sess-456',
      queue_count: 0,
      stored_count: 1,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'failed',
      summary: 'Error al generar frames',
      session_id: 'sess-789',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 4,
      stored_count: 2,
      autorun: false,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'stored',
      summary: 'Directivas guardadas',
      session_id: null,
      queue_count: 0,
      stored_count: 3,
      autorun: true,
    },
  ];

  const mockInsights: PerformanceInsight[] = [
    {
      id: 10,
      account_id: 1,
      insight_type: 'algorithm_directive',
      insight_key: 'directive-1',
      title: 'Priorizar ganchos visuales',
      summary: 'Los reels con gancho visual en los primeros 3 segundos tienen un 40% más de retención.',
      metrics_payload: {},
      confidence_score: 0.9,
      generated_at: '2026-10-26T00:00:00Z',
      expires_at: '2026-11-09T00:00:00Z',
    },
    {
      id: 11,
      account_id: 2,
      insight_type: 'algorithm_directive',
      insight_key: 'directive-2',
      title: 'Directiva de otra cuenta',
      summary: 'No debe mostrarse para cuenta 1',
      metrics_payload: {},
      confidence_score: 0.8,
      generated_at: '2026-10-26T00:00:00Z',
      expires_at: '2026-11-09T00:00:00Z',
    },
  ];

  test('muestra estado de carga cuando isLoading es true', () => {
    render(<WorkshopsHub isLoading={true} items={[]} />);
    expect(screen.getByText('Cargando estado de la planta...')).toBeInTheDocument();
  });

  test('cabecera con hora de actualización y contadores de la planta', () => {
    render(<WorkshopsHub items={mockItems} updatedAt={new Date(2026, 9, 21, 11, 30)} />);

    expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument();
    expect(screen.getByText('11:30').closest('p')).toHaveTextContent('Actualizado a las 11:30 · 21/10');
    const badges = screen.getByText('en marcha').parentElement?.parentElement;
    expect(badges).toHaveTextContent('1 en marcha');
    expect(badges).toHaveTextContent('2 en espera');
    expect(badges).toHaveTextContent('1 por revisar');
    expect(badges).toHaveTextContent('1 con fallo');
    expect(badges).toHaveTextContent('6 en almacén');
  });

  test('cada taller es una fila Entrada → Fábrica → Revisión → Destino en orden fijo', () => {
    render(<WorkshopsHub items={[...mockItems].reverse()} />);

    const rows = screen.getAllByRole('button', { name: /^Fábrica / });
    expect(rows.map((r) => r.getAttribute('aria-label'))).toEqual([
      'Fábrica Editorial',
      'Fábrica Reacción Rápida',
      'Fábrica Stories Diarias',
      'Fábrica Reciclaje',
      'Fábrica Radar',
    ]);

    const stories = within(screen.getByRole('button', { name: 'Fábrica Stories Diarias' }));
    expect(stories.getByText('Último post o tema del día')).toBeInTheDocument();
    expect(stories.getByText('Revisas si falla')).toBeInTheDocument();
    expect(stories.getByText('Stories')).toBeInTheDocument();
  });

  test('la línea de estado de cada fábrica refleja lo que está haciendo', () => {
    const { container } = render(<WorkshopsHub items={mockItems} />);
    const row = (name: string) => within(screen.getByRole('button', { name: `Fábrica ${name}` }));

    expect(row('Editorial').getByText('Trabajando · paso 2 de 5')).toBeInTheDocument();
    expect(container.querySelector('.factory-cube__smoke')).toBeInTheDocument();
    expect(row('Reacción Rápida').getByText('Esperando tu revisión')).toBeInTheDocument();
    expect(row('Stories Diarias').getByText('Fallo · ábrela para reintentar')).toBeInTheDocument();
    // Reciclaje tiene job programado pero el automático está apagado
    expect(row('Reciclaje').getByText('Manual')).toBeInTheDocument();
    expect(row('Radar').getByText('Auto')).toBeInTheDocument();
    expect(row('Reciclaje').getByText('2 en almacén')).toBeInTheDocument();
    expect(row('Editorial').queryByText(/en almacén/)).not.toBeInTheDocument();
  });

  test('pulsar una fila (click, Enter o Espacio) abre su fábrica', () => {
    const onOpenFactory = vi.fn();
    render(<WorkshopsHub items={mockItems} onOpenFactory={onOpenFactory} />);

    fireEvent.click(screen.getByRole('heading', { name: 'Editorial' }));
    expect(onOpenFactory).toHaveBeenLastCalledWith('editorial_planner');

    fireEvent.keyDown(screen.getByRole('button', { name: 'Fábrica Reciclaje' }), { key: 'Enter' });
    expect(onOpenFactory).toHaveBeenLastCalledWith('repurposing_evergreen');

    fireEvent.keyDown(screen.getByRole('button', { name: 'Fábrica Radar' }), { key: ' ' });
    expect(onOpenFactory).toHaveBeenLastCalledWith('radar_intelligence');
  });

  test('solo las fábricas con job programado tienen interruptor y no abren la fila', () => {
    const onToggleAutorun = vi.fn();
    const onOpenFactory = vi.fn();
    render(<WorkshopsHub items={mockItems} onToggleAutorun={onToggleAutorun} onOpenFactory={onOpenFactory} />);

    expect(screen.getAllByRole('switch').map((s) => s.getAttribute('aria-label'))).toEqual([
      'Automático Stories Diarias',
      'Automático Reciclaje',
      'Automático Radar',
    ]);

    fireEvent.click(screen.getByRole('switch', { name: 'Automático Reciclaje' }));
    expect(onToggleAutorun).toHaveBeenCalledWith('repurposing_evergreen', true);
    expect(onOpenFactory).not.toHaveBeenCalled();
  });

  test('servicios del estudio: Sala de Revisión abre la sesión pendiente y la cola abre Reciclaje', () => {
    const onOpenLine = vi.fn();
    render(<WorkshopsHub items={mockItems} onOpenLine={onOpenLine} />);
    const services = within(screen.getByRole('region', { name: 'Servicios del Estudio' }));

    expect(services.getByText('1 pendiente')).toBeInTheDocument();
    expect(services.getByText('6 guardadas')).toBeInTheDocument();
    expect(services.getByText('4 en cola')).toBeInTheDocument();

    fireEvent.click(services.getByRole('button', { name: /Sala de Revisión/ }));
    expect(onOpenLine).toHaveBeenCalledWith('rapid_reaction', 'sess-456');

    fireEvent.click(services.getByRole('button', { name: /Cola de Reciclaje/ }));
    expect(onOpenLine).toHaveBeenCalledWith('repurposing_evergreen', null);
  });

  test('Sala de Revisión desactivada si no hay nada pendiente', () => {
    render(<WorkshopsHub items={[mockItems[3], mockItems[4]]} />);
    expect(screen.getByRole('button', { name: /Sala de Revisión/ })).toBeDisabled();
    expect(screen.getByText('Siempre encendida')).toBeInTheDocument();
  });

  test('botón Pieza suelta llama a onOpenPieceMode', () => {
    const onOpenPieceMode = vi.fn();
    render(<WorkshopsHub items={mockItems} onOpenPieceMode={onOpenPieceMode} />);

    fireEvent.click(screen.getByRole('button', { name: /\+ Pieza suelta/i }));
    expect(onOpenPieceMode).toHaveBeenCalledTimes(1);
  });

  test('directivas vigentes como píldoras filtradas por cuenta y descartables', () => {
    const onDismissInsight = vi.fn();
    render(
      <WorkshopsHub
        items={mockItems}
        insights={mockInsights}
        activeAccountId={1}
        onDismissInsight={onDismissInsight}
      />
    );

    expect(screen.getByText('Directivas vigentes')).toBeInTheDocument();
    expect(screen.getByText('Priorizar ganchos visuales')).toBeInTheDocument();
    expect(screen.queryByText('Directiva de otra cuenta')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Descartar Priorizar ganchos visuales' }));
    expect(onDismissInsight).toHaveBeenCalledWith(10);
  });

  test('cada estación es un botón propio que no dispara el de la fila', () => {
    const onOpenFactory = vi.fn();
    const onOpenStation = vi.fn();

    render(
      <WorkshopsHub
        items={mockItems}
        onOpenFactory={onOpenFactory}
        onOpenStation={onOpenStation}
      />
    );

    // Materia prima
    const inputStation = screen.getByRole('button', { name: /Estación (Materia prima|Entrada) de Editorial/i });
    fireEvent.click(inputStation);
    expect(onOpenStation).toHaveBeenCalledWith('editorial_planner', 'input');
    expect(onOpenFactory).not.toHaveBeenCalled();

    // Fábrica
    const factoryStation = screen.getByRole('button', { name: 'Estación Fábrica de Editorial' });
    fireEvent.click(factoryStation);
    expect(onOpenStation).toHaveBeenCalledWith('editorial_planner', 'fabrication');
    expect(onOpenFactory).not.toHaveBeenCalled();

    // Revisión
    const reviewStation = screen.getByRole('button', { name: 'Estación Revisión de Editorial' });
    fireEvent.click(reviewStation);
    expect(onOpenStation).toHaveBeenCalledWith('editorial_planner', 'review');
    expect(onOpenFactory).not.toHaveBeenCalled();

    // Destino
    const destStation = screen.getByRole('button', { name: 'Estación Destino de Editorial' });
    fireEvent.click(destStation);
    expect(onOpenStation).toHaveBeenCalledWith('editorial_planner', 'destination');
    expect(onOpenFactory).not.toHaveBeenCalled();
  });

  describe('Fase 7 bis / AD-16: Planta de Talleres', () => {
    test('banner "Tienes N piezas para revisar" lista los talleres y abre la primera en Revisión', () => {
      const onOpenStation = vi.fn();
      const pendingItems: WorkshopHubItem[] = [
        { ...mockItems[0], state: 'idle' },
        { ...mockItems[1], state: 'needs_review' }, // rapid_reaction
        { ...mockItems[2], state: 'ready' },        // daily_stories
        { ...mockItems[3], state: 'idle' },
        { ...mockItems[4], state: 'idle' },
      ];

      render(<WorkshopsHub items={pendingItems} onOpenStation={onOpenStation} />);

      const banner = screen.getByRole('region', { name: /piezas para revisar/i });
      expect(banner).toHaveTextContent(/Tienes 2 piezas para revisar/i);
      expect(banner).toHaveTextContent('Reacción Rápida');
      expect(banner).toHaveTextContent('Stories Diarias');

      const verListaBtn = within(banner).getByRole('button', { name: /Ver lista/i });
      fireEvent.click(verListaBtn);
      expect(onOpenStation).toHaveBeenCalledWith('rapid_reaction', 'review');
    });

    test('banner "Ver lista" abre en Destino si la primera pendiente está en estado ready', () => {
      const onOpenStation = vi.fn();
      const readyFirstItems: WorkshopHubItem[] = [
        { ...mockItems[0], state: 'ready' }, // editorial_planner ready
        { ...mockItems[1], state: 'idle' },
        { ...mockItems[2], state: 'idle' },
        { ...mockItems[3], state: 'idle' },
        { ...mockItems[4], state: 'idle' },
      ];

      render(<WorkshopsHub items={readyFirstItems} onOpenStation={onOpenStation} />);

      const banner = screen.getByRole('region', { name: /piezas para revisar/i });
      expect(banner).toHaveTextContent(/Tienes 1 pieza para revisar/i);
      expect(banner).toHaveTextContent('Editorial');

      const verListaBtn = within(banner).getByRole('button', { name: /Ver lista/i });
      fireEvent.click(verListaBtn);
      expect(onOpenStation).toHaveBeenCalledWith('editorial_planner', 'destination');
    });

    test('sin piezas pendientes no se muestra el banner de revisión', () => {
      const noPendingItems: WorkshopHubItem[] = mockItems.map((item) => ({
        ...item,
        state: 'idle',
      }));

      render(<WorkshopsHub items={noPendingItems} />);
      expect(screen.queryByRole('region', { name: /piezas para revisar/i })).not.toBeInTheDocument();
      expect(screen.queryByText(/Tienes \d+ piezas? para revisar/i)).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Ver lista/i })).not.toBeInTheDocument();
    });

    test('fila atenuada cuando el automático está apagado y contador "N pausadas" en cabecera', () => {
      const { container } = render(<WorkshopsHub items={mockItems} />);

      // Reciclaje tiene autorun: false y schedule -> fila atenuada con clase fab-row--paused
      const recyclingRow = screen.getByRole('button', { name: 'Fábrica Reciclaje' });
      expect(recyclingRow).toHaveClass('fab-row--paused');

      // Editorial no tiene schedule -> no está atenuada
      const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
      expect(editorialRow).not.toHaveClass('fab-row--paused');

      // Contador en cabecera badges: 1 pausada
      const badges = container.querySelector('.fab-header__badges');
      expect(badges).toHaveTextContent(/1 pausada/i);
    });

    test('leyenda "Cómo leer el mapa" y cabeceras de columnas de la planta', () => {
      render(<WorkshopsHub items={mockItems} />);

      // Leyenda
      expect(screen.getByText(/Cómo leer el mapa/i)).toBeInTheDocument();
      expect(
        screen.getByText(/color = una fábrica · humo = trabajando · atenuado = pausada · chip blanco = quién revisa · flecha = siguiente paso/i)
      ).toBeInTheDocument();

      // Cabeceras de columna numeradas
      expect(screen.getByText(/1 MATERIA PRIMA|MATERIA PRIMA|1 LO QUE ENTRA|LO QUE ENTRA/i)).toBeInTheDocument();
      expect(screen.getByText(/2 FÁBRICA|2\s*Fábrica/i)).toBeInTheDocument();
      expect(screen.getByText(/3 REVISIÓN|3\s*Revisión/i)).toBeInTheDocument();
      expect(screen.getByText(/4 DESTINO|4\s*Destino/i)).toBeInTheDocument();
    });

    test('botón "+ Pieza suelta" se ubica fuera de los contadores en la cabecera', () => {
      const onOpenPieceMode = vi.fn();
      const { container } = render(
        <WorkshopsHub items={mockItems} onOpenPieceMode={onOpenPieceMode} />
      );

      const badges = container.querySelector('.fab-header__badges');
      expect(badges).toBeInTheDocument();
      expect(within(badges as HTMLElement).queryByRole('button', { name: /\+ Pieza suelta/i })).not.toBeInTheDocument();

      const pieceBtn = screen.getByRole('button', { name: /\+ Pieza suelta/i });
      expect(pieceBtn).toBeInTheDocument();
      fireEvent.click(pieceBtn);
      expect(onOpenPieceMode).toHaveBeenCalledTimes(1);
    });
  });

  describe('Hermes Mind en la Planta (AD-17)', () => {
    const mockMindData = {
      editorial_planner: {
        latest: {
          decision_id: 101,
          verb: 'Planificó',
          confidence: 0.9,
          created_at: '2026-10-28T09:00:00Z',
        },
        influences: {
          directives: ['dir-1'],
          lessons: ['lesson-1'],
          rules: ['rule-1', 'rule-2'],
        },
        rule_count: 3,
        edited_posts_of: [],
      },
      rapid_reaction: {
        latest: null,
        influences: {
          directives: [],
          lessons: [],
          rules: [],
        },
        rule_count: 0,
        edited_posts_of: [],
      },
      learning: {
        latest: {
          decision_id: 102,
          verb: 'Ajustó',
          confidence: 0.88,
          created_at: '2026-10-28T05:00:00Z',
        },
        influences: {
          directives: [],
          lessons: ['lesson-1'],
          rules: [],
        },
        rule_count: 0,
        edited_posts_of: [],
      },
      radar_intelligence: {
        latest: {
          decision_id: 103,
          verb: 'Sintetizó',
          confidence: 0.75,
          created_at: '2026-10-27T08:00:00Z',
        },
        influences: {
          directives: ['dir-1'],
          lessons: [],
          rules: [],
        },
        rule_count: 0,
        edited_posts_of: [],
      },
    };

    test('burbuja con verbo, confianza e influencias; sin decisiones no hay burbuja', () => {
      render(<WorkshopsHub items={mockItems} mindData={mockMindData} />);

      // Editorial tiene decisión -> muestra burbuja con verbo 'Planificó', 90 % y 4 influencias
      const editorialBubble = screen.getByTestId('mind-bubble-editorial_planner');
      expect(editorialBubble).toBeInTheDocument();
      expect(editorialBubble).toHaveTextContent('Planificó');
      expect(editorialBubble).toHaveTextContent(/90\s*%/);
      expect(editorialBubble).toHaveTextContent(/4 influencias/i);

      // Reacción Rápida tiene latest: null -> no hay burbuja
      expect(screen.queryByTestId('mind-bubble-rapid_reaction')).not.toBeInTheDocument();
    });

    test('pulsar la burbuja abre Mente en esa decisión', () => {
      const onOpenMind = vi.fn();
      render(<WorkshopsHub items={mockItems} mindData={mockMindData} onOpenMind={onOpenMind} />);

      const editorialBubble = screen.getByTestId('mind-bubble-editorial_planner');
      fireEvent.click(editorialBubble);

      expect(onOpenMind).toHaveBeenCalledWith('editorial_planner', 101);
    });

    test('"Ver conexiones" muestra carril, chips de influencia, chip "N reglas", resaltado y apertura de Mente', () => {
      const onOpenMind = vi.fn();
      const { container } = render(
        <WorkshopsHub items={mockItems} mindData={mockMindData} onOpenMind={onOpenMind} />
      );

      // Activar interruptor "Ver conexiones"
      const toggle = screen.getByRole('switch', { name: /ver conexiones/i });
      fireEvent.click(toggle);

      // Sin SVG superpuesto (retirado según AD-17)
      expect(container.querySelector('svg.connections-overlay')).not.toBeInTheDocument();

      // Chip "3 reglas" en la estación de Revisión de Editorial
      expect(screen.getByText(/3 reglas/i)).toBeInTheDocument();

      // Carril con aria-hidden="true"
      const railElements = container.querySelectorAll('.connections-rail, [data-testid="connections-rail"], .fab-rail');
      expect(railElements.length).toBeGreaterThan(0);
      railElements.forEach((el) => {
        expect(el).toHaveAttribute('aria-hidden', 'true');
      });

      // Chip de influencia en la cabecera de grupo de Editorial (Radar -> Editorial, directive:dir-1)
      const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
      const influenceChip = within(editorialRow).getByRole('button', { name: /← Radar/i });
      expect(influenceChip).toBeInTheDocument();
      expect(influenceChip).toHaveTextContent(/decisi/i);

      // Resaltado inverso: pasar el ratón por la fila Editorial resalta su origen en la barra
      const radarOriginBtn = screen.getByRole('button', { name: /Radar/i, pressed: false });
      fireEvent.mouseEnter(editorialRow);
      expect(radarOriginBtn).toHaveClass('fab-origin-btn--highlighted');

      // Pulsar el chip abre Mente filtrada por esa influencia
      fireEvent.click(influenceChip);
      expect(onOpenMind).toHaveBeenCalledWith(
        'editorial_planner',
        undefined,
        expect.stringContaining('directive:')
      );
    });

    test('por debajo de 768 px no muestra carril, retira "Usó: …" y muestra "N influencias"', () => {
      // Mock ancho móvil
      window.innerWidth = 400;

      const { container } = render(
        <WorkshopsHub items={mockItems} mindData={mockMindData} />
      );

      const toggle = screen.getByRole('switch', { name: /ver conexiones/i });
      fireEvent.click(toggle);

      // No dibuja líneas SVG ni carril en pantalla estrecha
      expect(container.querySelector('svg.connections-overlay')).not.toBeInTheDocument();
      const railElements = container.querySelectorAll('.connections-rail, [data-testid="connections-rail"], .fab-rail');
      expect(railElements.length).toBe(0);

      // La fila muestra "N influencias" y retira el bloque obsoleto "Usó: …"
      const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
      expect(editorialRow).toHaveTextContent(/influencias/i);
      expect(container).not.toHaveTextContent(/Usó:/i);

      // Sigue mostrando el chip "3 reglas" en la estación de Revisión
      expect(screen.getByText(/3 reglas/i)).toBeInTheDocument();

      window.innerWidth = 1024;
    });
  });
});
