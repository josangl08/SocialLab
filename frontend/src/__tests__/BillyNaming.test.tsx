import fs from 'node:fs';
import path from 'node:path';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { mockFetch } from './helpers/mockFetch';
import {
  FACTORY_CONFIG,
  LEARNING_FACTORY_CONFIG,
  TELEGRAM_FACTORY_CONFIG,
} from '../components/studio/factoryConfig';
import { HermesStudioPage } from '../components/studio/HermesStudioPage';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import { TelegramPanel } from '../components/studio/TelegramPanel';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { InputZone } from '../components/studio/zones/InputZone';
import { DestinationZone } from '../components/studio/zones/DestinationZone';
import { LearningPanel } from '../components/studio/LearningPanel';
import { MonthlyCampaignPanel } from '../components/planner/MonthlyCampaignPanel';
import PostDetailModal from '../components/posts/PostDetailModal';
import { CampaignChatBox } from '../features/agent/CampaignChatBox';
import { StrategyReferencesTab } from '../components/strategy/StrategyReferencesTab';
import { StrategyDiagnosticsTab } from '../components/strategy/StrategyDiagnosticsTab';
import { StrategyPublishingTab } from '../components/strategy/StrategyPublishingTab';
import { StrategyCampaignTab } from '../components/strategy/StrategyCampaignTab';
import { DEFAULT_CONFIG } from '../components/strategy/strategyOptions';
import type {
  AgentStrategyConfig,
  FactoryMindSummary,
  Post,
  WorkshopHubItem,
  WorkshopSession,
  WorkshopType,
} from '../types';
import type { DecisionSummary } from '../components/studio/mind/types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    token: 'mock-token',
    user: { id: 'u1', email: 'test@sociallab.com' },
  }),
}));

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver =
  ResizeObserverMock;

const STUDIO_DIR = path.resolve(__dirname, '../components/studio');
const FEATURES_AGENT_DIR = path.resolve(__dirname, '../features/agent');
const STUDIO_RAW_MODULES = import.meta.glob<string>(
  ['../components/studio/**/*.ts', '../components/studio/**/*.tsx'],
  { query: '?raw', eager: true, import: 'default' }
);

const HERMES_VISIBLE_RE = /\bhermes\b/i;
const TALLER_OR_PLANTA_RE = /\b(?:taller(?:es)?|planta)\b/i;
const FORBIDDEN_STUDIO_WORD_RE = /(?<![a-z0-9_-])(?:taller(?:es)?|planta|hermes)(?![a-z0-9_-])/i;

const ERROR_STARTS_WITH_BAD_PREFIX_RE = /^\s*(?:error|fallo)\b/i;
const ERROR_TECH_TERMS_RE = /\b(?:backend|servidor|token|api)\b/i;
const FIRST_PERSON_RE =
  /(?:^|[^\p{L}\p{N}_])(?:he|estoy|tengo|voy|puedo|pude|hice|sé|me|mi|mis|conmigo)(?=$|[^\p{L}\p{N}_])/iu;
const WHAT_DID_NOT_HAPPEN_RE = /\b(?:no|sin|falt\w*|cambi\w*|caduc\w*|expir\w*)\b/i;
const SECOND_CLAUSE_RE = /[.!;:,]\s+\S/u;
const ACTIONABLE_INSTRUCTION_RE =
  /\b(?:vuelve|inténta\w*|intenta|reintenta|recarga|revisa|comprueba|verifica|selecciona|elige|añade|agrega|escribe|introduce|abre|cierra|actualiza|espera|reconecta|conecta|configura|prueba|indica|asegúrate|consulta)\b/iu;

const STUDIO_ACTION_ERROR_FILES = [
  'CommentTriage.tsx',
  'ContentStudio.tsx',
  'DmFunnel.tsx',
  'FactoryDrawer.tsx',
  'HermesStudioPage.tsx',
  'IdeaGenerator.tsx',
  'LearningPanel.tsx',
  'ProfileAudit.tsx',
  'ProspectComments.tsx',
  'RadarTray.tsx',
  'RepurposePanel.tsx',
  'SlotCropper.tsx',
  'SportsExportSelector.tsx',
  'StorySequence.tsx',
  'SwipeFile.tsx',
  'TelegramPanel.tsx',
  'mind/FactoryMind.tsx',
  'useWorkshopSession.ts',
  'zones/InputZone.tsx',
  'zones/ReviewRoom.tsx',
] as const;

const ALL_STUDIO_ERROR_FILES = [...STUDIO_ACTION_ERROR_FILES, 'FormatEditor.tsx'] as const;

function listStudioSources(): Array<{ relPath: string; source: string }> {
  return Object.entries(STUDIO_RAW_MODULES)
    .filter(([key]) => !key.includes('/__tests__/') && !key.includes('.test.'))
    .map(([key, source]) => ({
      relPath: key.replace('../components/studio/', ''),
      source,
    }))
    .sort((a, b) => a.relPath.localeCompare(b.relPath));
}

function stripComments(source: string): string {
  return source
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, '')
    .replace(/(^|[^:])\/\/.*$/gm, '$1');
}

function extractStringLiterals(snippet: string): string[] {
  const literals: string[] = [];
  const strRe = /(['"`])((?:\\.|(?!\1)[\s\S])*)\1/g;
  let m: RegExpExecArray | null;
  while ((m = strRe.exec(snippet)) !== null) {
    let raw = m[2];
    if (m[1] === '`') {
      raw = raw.replace(/\$\{[^}]*\}/g, 'detalle');
    }
    literals.push(raw);
  }
  return literals;
}

function extractErrorMessagesFromSource(relPath: string, source: string): string[] {
  const code = stripComments(source);
  const messages: string[] = [];

  const setErrRe = /\bset\w*Error\(([^;]+)\);/g;
  let m: RegExpExecArray | null;
  while ((m = setErrRe.exec(code)) !== null) {
    messages.push(...extractStringLiterals(m[1]));
  }

  const errMsgRe = /\berrorMessage\(\s*\w+\s*,\s*(['"`])((?:\\.|(?!\1)[\s\S])*)\1/g;
  while ((m = errMsgRe.exec(code)) !== null) {
    messages.push(m[2]);
  }

  if (relPath === 'useWorkshopSession.ts') {
    const runActionRe = /\},\s*(['"`])((?:\\.|(?!\1)[\s\S])*)\1\s*\);/g;
    while ((m = runActionRe.exec(code)) !== null) {
      messages.push(m[2]);
    }
  }

  const alertRe = /\balert\(([^;]+)\);/g;
  while ((m = alertRe.exec(code)) !== null) {
    messages.push(...extractStringLiterals(m[1]));
  }

  const apiErrTernaryRe =
    /\berr\s+instanceof\s+(?:ApiError|Error)\s*\?\s*[^:]+:\s*(['"`])((?:\\.|(?!\1)[\s\S])*)\1/g;
  while ((m = apiErrTernaryRe.exec(code)) !== null) {
    messages.push(m[2]);
  }

  const setFeedbackErrRe =
    /setFeedback\(\{\s*message:\s*([^,}]+),\s*type:\s*['"]error['"]\s*\}\)/g;
  while ((m = setFeedbackErrRe.exec(code)) !== null) {
    messages.push(...extractStringLiterals(m[1]));
  }

  if (relPath === 'FactoryDrawer.tsx') {
    const drawerFallbackRe = /(?:payloadMsg|failMsg)\s*\|\|\s*(['"`])((?:\\.|(?!\1)[\s\S])*)\1/g;
    while ((m = drawerFallbackRe.exec(code)) !== null) {
      messages.push(m[2]);
    }
  }

  return messages.filter((msg) => msg.trim().length > 0);
}

const makeHubItems = (
  overrides: Partial<Record<WorkshopHubItem['workshop_type'], Partial<WorkshopHubItem>>> = {}
): WorkshopHubItem[] => {
  const base: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
  ];
  return base.map((item) => ({ ...item, ...(overrides[item.workshop_type] ?? {}) }));
};

const makeReviewSession = (): WorkshopSession => ({
  id: 'sess-review-1',
  account_id: 1,
  workshop_type: 'rapid_reaction',
  stage: 'review',
  status: 'review',
  trigger: 'manual',
  input: { topic: 'Novedad del sector' },
  metadata: {},
  substeps: [
    {
      id: 4,
      session_id: 'sess-review-1',
      position: 4,
      step_key: 'piece',
      status: 'done',
      payload: {
        caption: 'Texto listo para revisar.',
        format: 'post',
        angle: 'Ángulo práctico',
        piece: {},
      },
      decision_ids: [],
    },
  ],
  review_comments: [],
});

const emptyMind: Record<string, FactoryMindSummary> = {
  editorial_planner: {
    latest: null,
    influences: { directives: [], lessons: [], rules: [] },
    rule_count: 0,
    edited_posts_of: [],
  },
};

describe('BillyNaming (specs/billy-identity/spec.md)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.HTMLElement.prototype.scrollIntoView = vi.fn();
    mockFetch([
      {
        url: '/instagram/accounts',
        response: [
          {
            id: 1,
            username: 'mi_cuenta',
            account_name: 'Mi Cuenta',
            telegram_chat_id: '123456',
            is_active: true,
            expires_at: '',
          },
        ],
      },
      {
        url: '/api/telegram/settings',
        response: {
          briefing: { enabled: true, hour: 9 },
          notify_status: true,
          notify_reconnect: true,
          review_mode: { editorial: 'review' },
          destinations: {},
          notify_failures: {},
        },
      },
      { url: '/api/workshops/queue/', response: [] },
      { url: '/api/workshops/radar/recommendations/', response: [] },
      { url: '/api/workshops/mind/', response: emptyMind },
      { url: '/api/workshops/rules/', response: [] },
      { url: '/api/workshops', response: makeHubItems() },
      { url: '/api/agent/performance-insights', response: [] },
      { url: '/api/agent/decisions', response: { data: [] } },
      { url: '/api/agent/reference-accounts/', response: { references: [], summary: '', refreshed: false } },
      {
        url: '/api/agent/strategy/',
        response: {
          issues: [],
          context_preview: 'Tipo de cuenta: personal.',
          profile_audit: { score: 80, items: [] },
        },
      },
      { url: '/api/agent/campaign', response: null },
    ]);
  });

  describe('Requirement: Nombre visible del agente (sin "Hermes", sujeto "Billy")', () => {
    test('factoryConfig nombra a Mente de Billy y Billy en el chat sin "Hermes" ni "talleres"', () => {
      expect(FACTORY_CONFIG.radar_intelligence.destination.title).toBe('Mente de Billy');
      expect(FACTORY_CONFIG.radar_intelligence.destination.subtitle).not.toMatch(TALLER_OR_PLANTA_RE);
      expect(LEARNING_FACTORY_CONFIG.destination.title).not.toMatch(TALLER_OR_PLANTA_RE);
      expect(TELEGRAM_FACTORY_CONFIG.description).toBe('Avisos y aprobaciones por Telegram');
    });

    test('TelegramPanel se presenta como "Buzón" con subtítulo de Telegram y sin "Hermes"', async () => {
      const { container } = render(<TelegramPanel accountId={1} isLinked={true} />);
      await waitFor(() => {
        expect(screen.getByRole('dialog')).toBeInTheDocument();
      });

      const dialog = screen.getByRole('dialog', { name: 'Buzón' });
      expect(within(dialog).getByRole('heading', { name: 'Buzón' })).toBeInTheDocument();
      expect(dialog).toHaveTextContent(/avisos y aprobaciones por telegram/i);
      expect(container.textContent).not.toMatch(HERMES_VISIBLE_RE);
    });

    test('WorkshopsHub (aviso auto-tuning) y FactoryDrawer (telegram) usan "Billy" y nunca "Hermes"', () => {
      render(
        <WorkshopsHub
          items={makeHubItems()}
          mindData={emptyMind}
          autoTuningEnabled={false}
          onToggleAutoTuning={vi.fn()}
        />
      );

      const autoSwitch = screen.getByRole('switch', { name: /auto-tuning/i });
      fireEvent.click(autoSwitch);

      const warning = screen.getByTestId('auto-tuning-warning');
      expect(warning.textContent).not.toMatch(HERMES_VISIBLE_RE);
      expect(warning.textContent).toMatch(/Billy/);
      expect(warning.textContent).toMatch(/Mente de Billy/);

      const drawerItem: WorkshopHubItem = {
        workshop_type: 'telegram' as WorkshopType,
        state: 'idle',
        summary: null,
        session_id: null,
        queue_count: 0,
        stored_count: 0,
        autorun: true,
      };
      const { container: drawerContainer } = render(
        <FactoryDrawer item={drawerItem} onClose={vi.fn()} />
      );
      expect(drawerContainer.textContent).toMatch(/Avisos y aprobaciones por Telegram/);
      expect(drawerContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);
    });

    test('FactoryMind y ReviewRoom usan "Billy" y nunca "Hermes" ni "taller"', async () => {
      const activeDecision: DecisionSummary = {
        id: 10,
        decision_type: 'supabase_create_post',
        confidence_score: 0.9,
        applied_rule_labels: [],
        rationale: 'Formato acorde al objetivo semanal.',
        status: 'active',
        created_at: '2026-11-16T10:00:00Z',
      };

      const { container: mindContainer } = render(
        <FactoryMind
          factory="editorial_planner"
          decisions={[activeDecision]}
          rules={[]}
          influences={{ directives: [], lessons: [] }}
          selectedDecisionId={activeDecision.id}
        />
      );

      expect(mindContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);
      const correctBtn = screen.getByRole('button', { name: /Corregir a Billy/i });
      expect(correctBtn).toBeInTheDocument();
      fireEvent.click(correctBtn);
      expect(await screen.findByPlaceholderText(/Billy/i)).toBeInTheDocument();

      const { container: reviewContainer } = render(
        <ReviewRoom session={makeReviewSession()} />
      );
      expect(reviewContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);
      expect(reviewContainer.textContent).not.toMatch(TALLER_OR_PLANTA_RE);
      expect(reviewContainer.textContent).toMatch(/Billy/);
      expect(reviewContainer.textContent).toMatch(/fábrica/i);
      const commentBox = within(reviewContainer).getByRole('textbox');
      expect(commentBox.getAttribute('placeholder') ?? '').toMatch(/Billy/i);
      expect(commentBox.getAttribute('placeholder') ?? '').not.toMatch(HERMES_VISIBLE_RE);
    });

    test('Planner (MonthlyCampaignPanel), PostDetailModal, CampaignChatBox y useMonthlyCampaign no muestran "Hermes"', async () => {
      let campaignStatus: 'pending_approval' | 'rejected' = 'pending_approval';
      mockFetch([
        {
          url: '/api/agent/campaign',
          response: () => ({
            id: 'c1',
            account_id: 1,
            month_date: '2026-11-01',
            strategy_mode: 'commercial_campaign',
            title: 'Lanzamiento',
            description: 'Campaña de prueba',
            milestones: [],
            weekly_focus: { '1': 'Teaser' },
            status: campaignStatus,
            generated_by: 'hermes',
          }),
        },
      ]);

      const { rerender, container: mcpContainer } = render(
        <MemoryRouter>
          <MonthlyCampaignPanel
            accountId={1}
            currentDate={new Date('2026-11-10T12:00:00')}
            onCampaignChanged={vi.fn()}
          />
        </MemoryRouter>
      );

      const pendingBox = await screen.findByTestId('campaign-pending');
      expect(pendingBox.textContent).toMatch(/Billy propone una campaña para este mes/i);
      expect(mcpContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);

      campaignStatus = 'rejected';
      rerender(
        <MemoryRouter>
          <MonthlyCampaignPanel
            accountId={2}
            currentDate={new Date('2026-11-10T12:00:00')}
            onCampaignChanged={vi.fn()}
          />
        </MemoryRouter>
      );

      expect(await screen.findByRole('button', { name: /Generar con Billy/i })).toBeInTheDocument();
      expect(mcpContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);

      const post: Post = {
        id: 22,
        user_id: 'u1',
        content: 'Post con ajuste de día',
        media_url: null,
        post_type: 'post',
        status: 'scheduled',
        scheduled_at: '2026-11-20T10:00:00Z',
        created_at: '2026-11-16T10:00:00Z',
        instagram_account_id: 1,
        quality_report: {
          visible_text: 'Post con ajuste de día',
          visible_length: 23,
          truncated: false,
          hashtag_count: 0,
          hashtag_limit: 5,
          hashtags_over_limit: [],
          keywords_missing_in_visible: [],
          slop: { score: 0, hits: [], invisible_chars: 0, em_dash_count: 0 },
          hook: { score: 8, dealbreakers: [] },
          warnings: [],
          schedule_adjustment: {
            from: '2026-11-19T10:00:00Z',
            to: '2026-11-20T10:00:00Z',
            reason: 'fixed_days',
          },
        },
      };
      render(<PostDetailModal show onHide={vi.fn()} post={post} />);
      const adjustment = await screen.findByTestId('schedule-adjustment');
      expect(adjustment.textContent).toMatch(/Billy lo movió/i);
      expect(adjustment.textContent).not.toMatch(HERMES_VISIBLE_RE);

      const { container: chatContainer } = render(
        <CampaignChatBox campaignId="c1" onCampaignUpdated={vi.fn()} />
      );
      expect(chatContainer.textContent).toMatch(/Ajustes con Billy/i);
      expect(chatContainer.textContent).toMatch(/Pídele a Billy/i);
      expect(chatContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);
      const chatInput = screen.getByTestId('campaign-chat-input');
      expect(chatInput.getAttribute('placeholder') ?? '').toMatch(/Mensaje a Billy/i);
      expect(chatInput.getAttribute('placeholder') ?? '').not.toMatch(HERMES_VISIBLE_RE);

      const hookSrc = stripComments(
        fs.readFileSync(path.resolve(FEATURES_AGENT_DIR, 'useMonthlyCampaign.ts'), 'utf-8')
      );
      expect(hookSrc).not.toMatch(HERMES_VISIBLE_RE);
    });

    test('Estrategia (Referencias, Diagnóstico, Publicación y Campaña) usa "Billy" y nunca "Hermes"', async () => {
      const draft: AgentStrategyConfig = { ...DEFAULT_CONFIG, reference_accounts: [] };

      const { container: refContainer } = render(
        <StrategyReferencesTab
          accountId={1}
          draft={draft}
          savedReferences={[]}
          onChange={vi.fn()}
        />
      );
      expect(refContainer.textContent).toMatch(/Billy analiza/i);
      expect(refContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);
      expect(refContainer.textContent).not.toMatch(TALLER_OR_PLANTA_RE);

      const { container: diagContainer } = render(
        <StrategyDiagnosticsTab accountId={1} refreshKey={0} onGoToTab={vi.fn()} />
      );
      expect(await within(diagContainer).findByText(/Cómo te entiende Billy/i)).toBeInTheDocument();
      expect(diagContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);

      const { container: pubContainer } = render(
        <StrategyPublishingTab accountId={1} draft={draft} onChange={vi.fn()} />
      );
      expect(within(pubContainer).getByText(/Sugerencias de Billy/i)).toBeInTheDocument();
      expect(pubContainer.textContent).toMatch(/Billy reparte los días/i);
      expect(pubContainer.textContent).toMatch(/Billy elige la hora/i);
      expect(pubContainer.textContent).toMatch(/Billy aplica automáticamente/i);
      fireEvent.click(within(pubContainer).getByRole('switch', { name: /Auto-tuning/i }));
      const pubWarning = within(pubContainer).getByTestId('auto-tuning-warning');
      expect(pubWarning.textContent).toMatch(/Mente de Billy/i);
      expect(pubContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);

      let campStatus: 'pending_approval' | 'rejected' = 'pending_approval';
      mockFetch([
        {
          url: '/api/agent/campaign',
          response: () => ({
            id: 'c1',
            account_id: 1,
            month_date: '2026-11-01',
            strategy_mode: 'commercial_campaign',
            title: 'Lanzamiento',
            description: 'Descripción',
            milestones: [],
            weekly_focus: { '1': 'Teaser' },
            status: campStatus,
            generated_by: 'hermes',
          }),
        },
      ]);

      const { container: campContainer, rerender: rerenderCamp } = render(
        <StrategyCampaignTab
          accountId={1}
          monthDate="2026-11-01"
          onMonthChange={vi.fn()}
          onDirtyChange={vi.fn()}
        />
      );
      const pending = await within(campContainer).findByTestId('campaign-pending');
      expect(pending.textContent).toMatch(/Billy propone una campaña para este mes/i);
      expect(within(campContainer).getByRole('button', { name: /Chat con Billy/i })).toBeInTheDocument();
      expect(campContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);

      campStatus = 'rejected';
      rerenderCamp(
        <StrategyCampaignTab
          accountId={2}
          monthDate="2026-11-01"
          onMonthChange={vi.fn()}
          onDirtyChange={vi.fn()}
        />
      );
      expect(
        await within(campContainer).findByRole('button', { name: /Generar con Billy/i })
      ).toBeInTheDocument();
      expect(campContainer.textContent).not.toMatch(HERMES_VISIBLE_RE);
    });
  });

  describe('Requirement: Decisiones históricas', () => {
    test('muestra intacto el texto histórico con "Hermes" guardado antes del cambio', () => {
      const historicalRationale = 'Hermes eligió este formato por el histórico de guardados';
      const historicalDecision: DecisionSummary = {
        id: 77,
        decision_type: 'supabase_create_post',
        confidence_score: 0.87,
        applied_rule_labels: [],
        rationale: historicalRationale,
        status: 'active',
        created_at: '2026-10-01T10:00:00Z',
      };

      render(
        <FactoryMind
          factory="editorial_planner"
          decisions={[historicalDecision]}
          rules={[]}
          influences={{ directives: [], lessons: [] }}
          selectedDecisionId={historicalDecision.id}
        />
      );

      expect(screen.getByText(historicalRationale)).toBeInTheDocument();
    });
  });

  describe('Requirement: Vocabulario único de Studio', () => {
    test('HermesStudioPage en modo pieza muestra "Volver a Studio" y sin "Planta"', async () => {
      const { container } = render(
        <MemoryRouter initialEntries={['/studio?mode=piece']}>
          <HermesStudioPage accountId={1} />
        </MemoryRouter>
      );

      expect(await screen.findByText(/mi_cuenta/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Volver a Studio/i })).toBeInTheDocument();
      expect(container.textContent).not.toMatch(TALLER_OR_PLANTA_RE);
    });

    test('WorkshopsHub, FactoryDrawer, InputZone, DestinationZone y LearningPanel no muestran "taller" ni "planta"', async () => {
      const { container: loadingHub } = render(
        <WorkshopsHub items={makeHubItems()} isLoading={true} updatedAt={null} />
      );
      expect(loadingHub.innerHTML).not.toMatch(TALLER_OR_PLANTA_RE);

      const { container: emptyHub } = render(
        <WorkshopsHub items={makeHubItems()} updatedAt={null} />
      );
      expect(emptyHub.innerHTML).not.toMatch(TALLER_OR_PLANTA_RE);

      const { container: drawerContainer } = render(
        <FactoryDrawer item={makeHubItems()[0]} onClose={vi.fn()} />
      );
      const tablist = within(drawerContainer).getByRole('tablist');
      expect(tablist.getAttribute('aria-label') ?? '').not.toMatch(TALLER_OR_PLANTA_RE);

      for (const workshopType of [
        'editorial_planner',
        'daily_stories',
        'repurposing_evergreen',
      ] as const) {
        const { container: inputContainer } = render(
          <InputZone workshopType={workshopType} accountId={1} />
        );
        expect(inputContainer.textContent).not.toMatch(TALLER_OR_PLANTA_RE);
      }

      for (const workshopType of ['daily_stories', 'editorial_planner'] as const) {
        const { container: destContainer } = render(
          <DestinationZone
            session={{
              id: 's1',
              account_id: 1,
              workshop_type: workshopType,
              status: 'ready',
              stage: 'destination',
              trigger: 'manual',
              input: {},
              metadata: {},
            }}
          />
        );
        expect(destContainer.textContent).not.toMatch(TALLER_OR_PLANTA_RE);
      }

      mockFetch([
        {
          url: '/api/agent/performance-insights',
          response: [
            {
              id: 1,
              account_id: 1,
              insight_type: 'best_time',
              insight_key: 't1',
              title: 'Publicar por la tarde',
              summary: 'Más alcance',
              confidence_score: 0.85,
              generated_at: '2026-11-16T10:00:00Z',
            },
          ],
        },
        { url: '/api/workshops/mind/', response: { data: [] } },
      ]);
      const { container: learningContainer } = render(
        <LearningPanel accountId={1} station="destination" />
      );
      await waitFor(() => {
        expect(within(learningContainer).getByText('Publicar por la tarde')).toBeInTheDocument();
      });
      expect(learningContainer.textContent).not.toMatch(TALLER_OR_PLANTA_RE);
    });

    test('ningún fichero visible de Studio contiene "taller", "talleres", "planta" ni "Hermes" fuera de identificadores', () => {
      const studioFiles = listStudioSources();
      expect(studioFiles.length).toBeGreaterThan(20);
      const violations: string[] = [];

      for (const { relPath, source } of studioFiles) {
        const code = stripComments(source);
        const lines = code.split('\n');
        lines.forEach((line, idx) => {
          const match = FORBIDDEN_STUDIO_WORD_RE.exec(line);
          if (match) {
            violations.push(`${relPath}:${idx + 1} (${match[0]}): ${line.trim()}`);
          }
        });
      }

      expect(violations).toEqual([]);
    });
  });

  describe('Requirement: Mensajes de error de Studio y Dos voces (AD-10)', () => {
    test('todos los mensajes de error en Studio siguen el patrón "qué no ha pasado + qué hacer" y sin primera persona', () => {
      const formatViolations: string[] = [];
      const actionPatternViolations: string[] = [];

      for (const relPath of ALL_STUDIO_ERROR_FILES) {
        const fullPath = path.resolve(STUDIO_DIR, relPath);
        const source = fs.readFileSync(fullPath, 'utf-8');
        const extracted = extractErrorMessagesFromSource(relPath, source);
        expect(extracted.length).toBeGreaterThan(0);

        const isActionErrorFile = (STUDIO_ACTION_ERROR_FILES as readonly string[]).includes(relPath);

        for (const msg of extracted) {
          if (ERROR_STARTS_WITH_BAD_PREFIX_RE.test(msg)) {
            formatViolations.push(`${relPath}: empieza por Error/Fallo -> ${JSON.stringify(msg)}`);
          }
          if (ERROR_TECH_TERMS_RE.test(msg)) {
            formatViolations.push(`${relPath}: usa término técnico -> ${JSON.stringify(msg)}`);
          }
          if (/\b(?:hermes|billy|taller(?:es)?|planta)\b/i.test(msg)) {
            formatViolations.push(`${relPath}: contiene Hermes/Billy/taller/planta -> ${JSON.stringify(msg)}`);
          }
          if (FIRST_PERSON_RE.test(msg)) {
            formatViolations.push(`${relPath}: usa primera persona -> ${JSON.stringify(msg)}`);
          }

          if (isActionErrorFile) {
            const hasWhatDidNotHappen = WHAT_DID_NOT_HAPPEN_RE.test(msg);
            const hasWhatToDo = SECOND_CLAUSE_RE.test(msg) && ACTIONABLE_INSTRUCTION_RE.test(msg);
            if (!hasWhatDidNotHappen || !hasWhatToDo) {
              actionPatternViolations.push(
                `${relPath}: falta "qué no ha pasado + qué hacer" -> ${JSON.stringify(msg)}`
              );
            }
          }
        }
      }

      expect(formatViolations).toEqual([]);
      expect(actionPatternViolations).toEqual([]);
    });

    test('al fallar una acción en TelegramPanel o HermesStudioPage, el error mostrado cumple AD-10', async () => {
      mockFetch([
        { url: '/api/telegram/settings', response: {}, status: 500 },
        { url: '/api/telegram/generate-link-token', response: {}, status: 500 },
        { url: '/instagram/accounts', response: [{ id: 1, username: 'cuenta', is_active: true }] },
        { url: '/api/workshops', response: {}, status: 500 },
      ]);

      render(<TelegramPanel accountId={1} isLinked={false} />);
      const tgError = await screen.findByText(/Telegram/i, { selector: '.alert-danger' });
      expect(tgError.textContent ?? '').not.toMatch(ERROR_STARTS_WITH_BAD_PREFIX_RE);
      expect(tgError.textContent ?? '').not.toMatch(ERROR_TECH_TERMS_RE);
      expect(tgError.textContent ?? '').not.toMatch(FIRST_PERSON_RE);
      expect(tgError.textContent ?? '').toMatch(SECOND_CLAUSE_RE);
      expect(tgError.textContent ?? '').toMatch(ACTIONABLE_INSTRUCTION_RE);

      render(
        <MemoryRouter>
          <HermesStudioPage accountId={1} />
        </MemoryRouter>
      );
      const hubAlert = await screen.findByText(/estado|Studio|cargar/i, { selector: '.alert-danger' });
      expect(hubAlert.textContent ?? '').not.toMatch(TALLER_OR_PLANTA_RE);
      expect(hubAlert.textContent ?? '').not.toMatch(ERROR_STARTS_WITH_BAD_PREFIX_RE);
      expect(hubAlert.textContent ?? '').toMatch(ACTIONABLE_INSTRUCTION_RE);
    });
  });
});
