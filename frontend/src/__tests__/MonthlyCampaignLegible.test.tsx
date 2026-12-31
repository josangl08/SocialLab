import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { MonthlyCampaignBlock } from '../components/planner/MonthlyCampaignBlock';
import { useAuth } from '../context/AuthContext';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const DEC_CAMPAIGN = {
  id: 'camp-dec-2026',
  account_id: 7,
  month_date: '2026-12-01',
  strategy_mode: 'personal_storyline',
  title: 'Active December',
  description: 'A continuous monthly narrative blending life as a professional footballer with aerial photography.',
  milestones: [],
  weekly_focus: {
    '1': '[Story] Finding the daily balance between football and drone.',
    '2': '[Learning] The biggest lesson drone flying has taught me.',
    '3': '[Reflection] Looking back at the travel moments this year.',
    '4': '[Story] Traveling with both football boots and heavy drone gear.',
  },
  status: 'approved',
  generated_by: 'hermes',
};

const JAN_CAMPAIGN = {
  id: 'camp-jan-2027',
  account_id: 7,
  month_date: '2027-01-01',
  strategy_mode: 'personal_storyline',
  title: 'New Year, New Frame',
  description: 'Cuatro semanas que arrancan el año con entrenamiento y drone.',
  milestones: [],
  weekly_focus: {
    '1': "{'focus': 'Finding the daily balance between football and drone.', 'matrix_role': 'story'}",
    '2': "{'focus': 'The biggest lesson drone flying has taught me.', 'matrix_role': 'learning'}",
    '3': "{'focus': 'Looking back at the travel moments this year.', 'matrix_role': 'reflection'}",
    '4': "{'focus': 'A first month in numbers.', 'matrix_role': 'proof'}",
  },
  status: 'approved',
  generated_by: 'hermes',
};

const ALL_ROLE_LABELS = ['Prueba', 'Enseña', 'Opinión', 'Oferta', 'Historia', 'Aprendizaje', 'Reflexión'] as const;

const renderBlock = (currentDate: Date, timezone = 'Asia/Kuala_Lumpur') =>
  render(
    <MemoryRouter>
      <MonthlyCampaignBlock accountId={7} currentDate={currentDate} timezone={timezone} />
    </MemoryRouter>,
  );

describe('MonthlyCampaignBlock — bloque de campaña legible (AD-21 / campana-legible.html D)', () => {
  let calls: RecordedCall[];

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token' } as ReturnType<typeof useAuth>);
    localStorage.setItem('authToken', 'mock-token');
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-29T12:00:00+08:00'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('diciembre con prefijos [Story]/[Learning]/[Reflection] muestra etiquetas con glifo y texto sin corchetes', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-12-01', response: DEC_CAMPAIGN },
    ]);

    const { container } = renderBlock(new Date('2026-12-15T12:00:00'));
    await screen.findByRole('heading', { level: 2, name: /Campaña de diciembre: Active December/i });

    const text = container.textContent ?? '';
    expect(text).not.toContain('[Story]');
    expect(text).not.toContain('[Learning]');
    expect(text).not.toContain('[Reflection]');
    expect(text).not.toMatch(/\[|\]/);

    // Etiquetas en español para las 4 semanas (dos Historia, una Aprendizaje, una Reflexión)
    expect(screen.getAllByText('Historia').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('Aprendizaje').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Reflexión').length).toBeGreaterThanOrEqual(1);

    // Cada etiqueta de rol acompaña a un glifo SVG accesible (aria-hidden)
    for (const label of ['Historia', 'Aprendizaje', 'Reflexión']) {
      const el = screen.getAllByText(label)[0];
      const svg = el.parentElement?.querySelector('svg');
      expect(svg, `La etiqueta «${label}» debe llevar icono SVG`).not.toBeNull();
      expect(svg).toHaveAttribute('aria-hidden', 'true');
    }

    // Textos limpios sin prefijo
    expect(screen.getAllByText('Finding the daily balance between football and drone.').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('The biggest lesson drone flying has taught me.').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Looking back at the travel moments this year.').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Traveling with both football boots and heavy drone gear.').length).toBeGreaterThanOrEqual(1);
    expect(calls).toHaveLength(1);
  });

  test('enero con diccionarios guardados muestra las mismas etiquetas y texto limpio que diciembre', async () => {
    mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2027-01-01', response: JAN_CAMPAIGN },
    ]);

    const { container } = renderBlock(new Date('2027-01-15T12:00:00'));
    await screen.findByRole('heading', { level: 2, name: /Campaña de enero: New Year, New Frame/i });

    const text = container.textContent ?? '';
    expect(text).not.toMatch(/matrix_role|['"]focus['"]|\{|\}/i);

    expect(screen.getAllByText('Historia').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Aprendizaje').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Reflexión').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Prueba').length).toBeGreaterThanOrEqual(1);

    expect(screen.getAllByText('Finding the daily balance between football and drone.').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('The biggest lesson drone flying has taught me.').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Looking back at the travel moments this year.').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('A first month in numbers.').length).toBeGreaterThanOrEqual(1);
  });

  test('los siete roles de matrix_role se muestran en español con glifos SVG distintos', async () => {
    const campaignA = {
      ...JAN_CAMPAIGN,
      id: 'camp-roles-a',
      weekly_focus: {
        '1': "{'focus': 'Foco prueba', 'matrix_role': 'proof'}",
        '2': "{'focus': 'Foco enseña', 'matrix_role': 'teach'}",
        '3': "{'focus': 'Foco opinión', 'matrix_role': 'opinion'}",
        '4': "{'focus': 'Foco oferta', 'matrix_role': 'offer'}",
      },
    };
    const campaignB = {
      ...JAN_CAMPAIGN,
      id: 'camp-roles-b',
      month_date: '2027-02-01',
      weekly_focus: {
        '1': '[story] Foco historia',
        '2': '[LEARNING] Foco aprendizaje',
        '3': '[Reflection] Foco reflexión',
        '4': '[Offer] Foco oferta 2',
      },
    };

    const roleMarkup = new Map<string, string>();
    mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2027-01-01', response: campaignA },
      { url: '/api/agent/campaign?account_id=7&month_date=2027-02-01', response: campaignB },
    ]);

    const { rerender } = renderBlock(new Date('2027-01-15T12:00:00'));
    await screen.findByText('Foco prueba');
    for (const label of ['Prueba', 'Enseña', 'Opinión', 'Oferta']) {
      const svg = screen.getAllByText(label)[0].parentElement?.querySelector('svg');
      expect(svg, `Falta SVG para ${label}`).not.toBeNull();
      roleMarkup.set(label, svg?.innerHTML ?? '');
    }

    rerender(
      <MemoryRouter>
        <MonthlyCampaignBlock accountId={7} currentDate={new Date('2027-02-15T12:00:00')} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );
    await screen.findByText('Foco historia');
    for (const label of ['Historia', 'Aprendizaje', 'Reflexión']) {
      const svg = screen.getAllByText(label)[0].parentElement?.querySelector('svg');
      expect(svg, `Falta SVG para ${label}`).not.toBeNull();
      roleMarkup.set(label, svg?.innerHTML ?? '');
    }

    expect(roleMarkup.size).toBe(7);
    expect(new Set(roleMarkup.values()).size).toBe(7);
  });

  test('sin rol (texto libre o matrix_role desconocido) no pinta ninguna etiqueta de rol', async () => {
    const noRoleCampaign = {
      ...DEC_CAMPAIGN,
      id: 'camp-norole',
      weekly_focus: {
        '1': 'Semana uno sin prefijo',
        '2': 'Semana dos sin prefijo',
        '3': "{'focus': 'Semana tres desconocida', 'matrix_role': 'reel'}",
        '4': 'Semana cuatro sin prefijo',
      },
    };
    mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-12-01', response: noRoleCampaign },
    ]);

    const { container } = renderBlock(new Date('2026-12-15T12:00:00'));
    await screen.findByText('Semana uno sin prefijo');

    for (const label of ALL_ROLE_LABELS) {
      expect(screen.queryByText(label)).not.toBeInTheDocument();
    }
    expect(container.textContent ?? '').not.toMatch(/matrix_role|\{|\}/i);
    expect(screen.getAllByText('Semana tres desconocida').length).toBeGreaterThanOrEqual(1);
  });

  test('campaña sin aprobar muestra chip «Por revisar», «Editar en Estrategia» y botones de decisión que desaparecen al aprobar', async () => {
    const pendingCampaign = { ...DEC_CAMPAIGN, status: 'pending_approval' };
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-12-01', response: pendingCampaign },
      { method: 'POST', url: '/api/agent/campaign/camp-dec-2026/approve', response: { status: 'approved' } },
    ]);

    renderBlock(new Date('2026-12-15T12:00:00'));

    expect(await screen.findByText('Por revisar')).toBeInTheDocument();
    expect(screen.getByText('Personal')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Editar en Estrategia' })).toHaveAttribute(
      'href',
      '/strategy?account=7&tab=campana&month=2026-12-01',
    );

    const group = screen.getByRole('group', { name: /Decidir sobre la campaña/i });
    const rejectBtn = within(group).getByRole('button', { name: 'Rechazar campaña' });
    const approveBtn = within(group).getByRole('button', { name: 'Aprobar campaña' });
    expect(rejectBtn).toBeInTheDocument();
    expect(approveBtn).toBeInTheDocument();

    fireEvent.click(approveBtn);
    await waitFor(() => {
      expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/approve'))).toBe(true);
    });

    expect(await screen.findByText('Aprobada')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Rechazar campaña' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Aprobar campaña' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Editar en Estrategia' })).toBeInTheDocument();
  });

  test('la tira móvil expone cuatro pestañas de semana y al elegir otra cambia el panel de detalle', async () => {
    const prevWidth = window.innerWidth;
    Object.defineProperty(window, 'innerWidth', { value: 375, configurable: true, writable: true });
    try {
      mockFetch([
        { url: '/api/agent/campaign?account_id=7&month_date=2026-12-01', response: DEC_CAMPAIGN },
      ]);

      renderBlock(new Date('2026-12-29T12:00:00'));
      await screen.findByRole('heading', { level: 2, name: /Campaña de diciembre: Active December/i });

      const tablist = screen.getByRole('tablist', { name: /Semanas de diciembre/i });
      const tabs = within(tablist).getAllByRole('tab');
      expect(tabs).toHaveLength(4);
      // 29 dic 2026 cae en la semana 4 (índice 3)
      expect(tabs[3]).toHaveAttribute('aria-selected', 'true');

      fireEvent.click(tabs[1]);
      expect(tabs[1]).toHaveAttribute('aria-selected', 'true');
      expect(tabs[3]).toHaveAttribute('aria-selected', 'false');

      const panel = screen.getByRole('tabpanel');
      expect(within(panel).getByText('Aprendizaje')).toBeInTheDocument();
      expect(within(panel).getByText('The biggest lesson drone flying has taught me.')).toBeInTheDocument();
      expect(tabs[1]).toHaveFocus();
    } finally {
      Object.defineProperty(window, 'innerWidth', { value: prevWidth, configurable: true, writable: true });
    }
  });
});
