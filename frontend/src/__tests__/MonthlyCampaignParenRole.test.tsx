import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { MonthlyCampaignBlock } from '../components/planner/MonthlyCampaignBlock';
import { useAuth } from '../context/AuthContext';
import { mockFetch } from './helpers/mockFetch';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const renderCampaign = (weeklyFocus: Record<string, string>) => {
  mockFetch([
    {
      url: '/api/agent/campaign?account_id=7&month_date=2026-10-01',
      response: {
        id: 'camp-oct-2026',
        account_id: 7,
        month_date: '2026-10-01',
        strategy_mode: 'personal_storyline',
        title: 'Active October',
        description: 'Campaña de prueba para prefijos de rol entre paréntesis.',
        milestones: [],
        weekly_focus: weeklyFocus,
        status: 'approved',
        generated_by: 'hermes',
      },
    },
  ]);

  return render(
    <MemoryRouter>
      <MonthlyCampaignBlock accountId={7} currentDate={new Date('2026-10-15T12:00:00')} timezone="Asia/Kuala_Lumpur" />
    </MemoryRouter>,
  );
};

describe('MonthlyCampaignBlock — rol entre paréntesis «Semana N (Rol): texto» (bloque 24.1f)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token' } as ReturnType<typeof useAuth>);
    localStorage.setItem('authToken', 'mock-token');
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-10-15T12:00:00+08:00'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('«Semana 1 (Story): texto» muestra etiqueta «Historia» y texto limpio, igual que «[Story] texto»', async () => {
    const { container } = renderCampaign({
      '1': 'Semana 1 (Story): Mostrar el desayuno de antes de entrenar.',
      '2': '[Story] Segunda semana con corchetes.',
      '3': 'Semana 3 (Learning): Lo que aprendí al rodar con viento.',
      '4': 'Semana 4 (Reflection): Cierre del mes en tres fotos.',
    });

    await screen.findByRole('heading', { level: 2, name: /Campaña de octubre: Active October/i });

    const text = container.textContent ?? '';
    expect(text).not.toContain('(Story)');
    expect(text).not.toContain('(Learning)');
    expect(text).not.toContain('(Reflection)');
    expect(text).not.toContain('Semana 1 (Story):');
    expect(text).not.toContain('[Story]');

    expect(screen.getAllByText('Historia').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('Aprendizaje')).toBeInTheDocument();
    expect(screen.getByText('Reflexión')).toBeInTheDocument();

    expect(screen.getByText('Mostrar el desayuno de antes de entrenar.')).toBeInTheDocument();
    expect(screen.getByText('Segunda semana con corchetes.')).toBeInTheDocument();
    expect(screen.getByText('Lo que aprendí al rodar con viento.')).toBeInTheDocument();
    expect(screen.getByText('Cierre del mes en tres fotos.')).toBeInTheDocument();
  });

  test('reconoce el resto de roles conocidos sin distinguir mayúsculas', async () => {
    const { container } = renderCampaign({
      '1': 'Semana 1 (proof): Números reales del trimestre.',
      '2': 'Semana 2 (Teach): Cómo preparar la luz.',
      '3': 'Semana 3 (opinion): Por qué prefiero grabar en exterior.',
      '4': 'Semana 4 (Offer): Sesiones disponibles en noviembre.',
    });

    await screen.findByRole('heading', { level: 2, name: /Campaña de octubre: Active October/i });

    const text = container.textContent ?? '';
    expect(text).not.toMatch(/\((proof|Teach|opinion|Offer)\)/);
    expect(screen.getByText('Prueba')).toBeInTheDocument();
    expect(screen.getByText('Enseña')).toBeInTheDocument();
    expect(screen.getByText('Opinión')).toBeInTheDocument();
    expect(screen.getByText('Oferta')).toBeInTheDocument();
    expect(screen.getByText('Números reales del trimestre.')).toBeInTheDocument();
    expect(screen.getByText('Cómo preparar la luz.')).toBeInTheDocument();
    expect(screen.getByText('Por qué prefiero grabar en exterior.')).toBeInTheDocument();
    expect(screen.getByText('Sesiones disponibles en noviembre.')).toBeInTheDocument();
  });

  test('no recorta paréntesis desconocidos ni paréntesis dentro del texto', async () => {
    renderCampaign({
      '1': 'Semana 1 (Custom): Texto intacto.',
      '2': 'Contar el viaje (dos días en coche).',
    });

    await screen.findByRole('heading', { level: 2, name: /Campaña de octubre: Active October/i });

    expect(screen.getByText('Semana 1 (Custom): Texto intacto.')).toBeInTheDocument();
    expect(screen.getByText('Contar el viaje (dos días en coche).')).toBeInTheDocument();
    expect(screen.queryByText('Historia')).not.toBeInTheDocument();
  });
});
