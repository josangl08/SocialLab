/**
 * E2E - Medición de fidelidad visual entre el boceto congelado y el Planner (AD-16).
 *
 * Compara docs/diseno/referencias/interfaz-planner.html frente a /planner a 375, 768 y 1440 px
 * usando la misma hora y los mismos datos de ejemplo (API simulada).
 * Incluye autocalibración (boceto vs boceto = 0 fallos; 3 mutaciones = 3 fallos)
 * y genera capturas enfrentadas en frontend/test-results/fidelidad/.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { test, expect, type Browser, type Locator, type Page, type Route } from '@playwright/test';
import { setupAuthenticatedState } from './utils/auth-helpers';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const API = 'http://localhost:8000';
const TZ = 'Asia/Kuala_Lumpur';
const NOW = new Date('2026-12-15T10:00:00+08:00');
const WIDTHS = [375, 768, 1440] as const;

const MOCKUP_PATH = path.resolve(__dirname, '../../docs/diseno/referencias/interfaz-planner.html');
const MOCKUP_URL = pathToFileURL(MOCKUP_PATH).href;
const TWO_HOURS_MOCKUP_PATH = path.resolve(__dirname, '../../docs/diseno/referencias/dos-horas-planner.html');
const TWO_HOURS_MOCKUP_URL = pathToFileURL(TWO_HOURS_MOCKUP_PATH).href;
const FIDELITY_DIR = path.resolve(__dirname, '../test-results/fidelidad');
// Fuente local con licencia OFL en backend/assets/fonts/OFL.txt (32.1a)
const PLUS_JAKARTA_FONT_PATH = path.resolve(__dirname, '../../backend/assets/fonts/PlusJakartaSans[wght].ttf');
let plusJakartaDataUrlCache: string | null = null;

function getPlusJakartaDataUrl(): string {
  if (!plusJakartaDataUrlCache) {
    const b64 = fs.readFileSync(PLUS_JAKARTA_FONT_PATH).toString('base64');
    plusJakartaDataUrlCache = `data:font/ttf;base64,${b64}`;
  }
  return plusJakartaDataUrlCache;
}

async function loadLocalPlusJakarta(page: Page): Promise<void> {
  const dataUrl = getPlusJakartaDataUrl();
  await page.addStyleTag({
    content: `@font-face {
      font-family: 'Plus Jakarta Sans';
      font-style: normal;
      font-weight: 200 800;
      font-display: block;
      src: url('${dataUrl}') format('truetype');
    }`,
  });
  await page.evaluate(async () => {
    await Promise.all([
      document.fonts.load("400 14px 'Plus Jakarta Sans'"),
      document.fonts.load("600 14px 'Plus Jakarta Sans'"),
      document.fonts.load("700 16px 'Plus Jakarta Sans'"),
    ]);
    await document.fonts.ready;
    const loaded = Array.from(document.fonts).some(
      f => f.family.replace(/['"]/g, '') === 'Plus Jakarta Sans' && f.status === 'loaded',
    );
    if (!loaded) {
      throw new Error('Plus Jakarta Sans no se cargó desde el fichero local');
    }
  });
}

type Width = (typeof WIDTHS)[number];
type BillyState = 'idle' | 'working' | 'drive' | 'empty';
type StoryState = 'prep' | 'notg' | 'sched' | 'part' | 'unc' | 'sent' | 'none';
type DriveState = 'ok' | 'load' | 'empty' | 'off' | 'err';
type NetState = 'ok' | 'load' | 'err' | 'empty';

/* ── Datos de ejemplo idénticos al boceto (@casa.kuching) ── */

const PAL = [
  ['#f7b267', '#f4845f', '#283d3b', '#197278'],
  ['#9bc1bc', '#5ca4a9', '#1d3557', '#e6ebe0'],
  ['#f2cc8f', '#e07a5f', '#3d405b', '#81b29a'],
  ['#c9ada7', '#9a8c98', '#22223b', '#f2e9e4'],
  ['#bde0fe', '#8ecae6', '#023047', '#ffb703'],
  ['#d8f3dc', '#95d5b2', '#1b4332', '#52b788'],
] as const;

function kuchingSvg(index: number): string {
  const p = PAL[index % 6];
  const y = 60 + ((index * 13) % 22);
  const x = 20 + ((index * 29) % 62);
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 125" preserveAspectRatio="xMidYMid slice"><rect width="100" height="125" fill="${p[0]}"/><rect y="38" width="100" height="90" fill="${p[1]}" opacity=".6"/><circle cx="${x}" cy="34" r="11" fill="${p[3]}"/><path d="M0 ${y + 8}Q25 ${y - 22} 52 ${y}T100 ${y - 8}V125H0z" fill="${p[2]}"/><path d="M0 98q25 -7 50 0t50 0V125H0z" fill="${p[3]}" opacity=".75"/></svg>`;
}

interface MockPost {
  id: number;
  user_id: string;
  instagram_account_id: number;
  content: string;
  media_url: string | null;
  post_type: string;
  content_format: 'post' | 'reel' | 'carousel' | 'story';
  status: string;
  scheduled_at: string | null;
  publication_date: string | null;
  created_at: string;
  is_ai_generated: boolean;
  collaborators: string[] | null;
  content_structure?: Record<string, unknown> | null;
  sequence_metrics?: Array<{ views: number | null; reach: number | null; replies: number | null } | null>;
}

function makePost(
  id: number,
  monthOffset: number,
  day: number,
  hour: number,
  status: string,
  formatLabel: 'Post' | 'Reel' | 'Carrusel' | 'Story',
  content: string,
  billy = false,
  extra: Partial<MockPost> = {},
): MockPost {
  const year = monthOffset === 0 ? 2026 : 2027;
  const month = monthOffset === 0 ? 12 : 1;
  const mm = String(month).padStart(2, '0');
  const dd = String(day).padStart(2, '0');
  const hh = String(hour).padStart(2, '0');
  const iso = `${year}-${mm}-${dd}T${hh}:00:00+08:00`;
  const formatMap = {
    Post: { content_format: 'post' as const, post_type: 'IMAGE' },
    Reel: { content_format: 'reel' as const, post_type: 'REELS' },
    Carrusel: { content_format: 'carousel' as const, post_type: 'CAROUSEL_ALBUM' },
    Story: { content_format: 'story' as const, post_type: 'STORIES' },
  };
  const mapped = formatMap[formatLabel];
  return {
    id,
    user_id: 'u1',
    instagram_account_id: 12,
    content,
    media_url: `https://cdn.example.test/kuching-${id}.jpg`,
    post_type: mapped.post_type,
    content_format: mapped.content_format,
    status,
    scheduled_at: status === 'draft' ? null : iso,
    publication_date: status === 'published' ? iso : null,
    created_at: iso,
    is_ai_generated: billy,
    collaborators: mapped.content_format === 'story' ? null : ['mercado.satok'],
    ...extra,
  };
}

const PUBLISHED_SEQ_METRICS = [
  { views: 412, reach: 388, replies: 6 },
  { views: 365, reach: 341, replies: 11 },
  { views: 298, reach: 280, replies: 2 },
  null,
];

const BASE_POSTS: MockPost[] = [
  makePost(1, 0, 2, 19, 'published', 'Post', 'El mercado de Satok abre antes que el sol. Ve con hambre y con efectivo.'),
  makePost(2, 0, 4, 20, 'published', 'Reel', 'Tres desayunos de Kuching por menos de 10 ringgits.', true),
  makePost(3, 0, 7, 19, 'published', 'Carrusel', 'Cómo leer la carta de un kopitiam sin perderte.', true),
  makePost(4, 0, 9, 12, 'published', 'Story', 'Hoy toca lluvia. Plan B en el museo.'),
  makePost(5, 0, 9, 19, 'published', 'Post', 'El puente Darul Hana, justo al encenderse.', true),
  makePost(6, 0, 12, 18, 'published', 'Story', 'El río al atardecer, sin filtros.', true, {
    content_structure: {
      topic: 'el río al atardecer',
      delivery: 'instagram',
      frames: [
        { index: 1, role: 'hook', text: 'El río al atardecer, sin filtros.', state: 'published', rendered_url: 'https://cdn.example.test/kuching-6.jpg' },
        { index: 2, role: 'body', text: '¿Lo has cruzado en barca?', state: 'published', rendered_url: 'https://cdn.example.test/kuching-7.jpg' },
        { index: 3, role: 'body', text: 'La última sale a las nueve.', state: 'published', rendered_url: 'https://cdn.example.test/kuching-8.jpg' },
        { index: 4, role: 'cta', text: 'Pregúntame cómo llegar.', state: 'published', rendered_url: 'https://cdn.example.test/kuching-9.jpg' },
      ],
    },
    sequence_metrics: PUBLISHED_SEQ_METRICS,
  }),
  makePost(7, 0, 11, 20, 'failed', 'Reel', 'Un minuto en barca por el río Sarawak.', true),
  makePost(8, 0, 14, 12, 'published', 'Story', '¿Laksa o kolo mee? Vota.'),
  makePost(9, 0, 14, 19, 'publish_uncertain', 'Post', 'La laksa que Bourdain llamó el desayuno de los dioses.', true),
  makePost(10, 0, 16, 19, 'scheduled', 'Carrusel', 'Guía corta para ver orangutanes en Semenggoh sin molestar.', true),
  makePost(11, 0, 18, 10, 'scheduled', 'Story', 'Cuenta atrás para el mercado navideño.'),
  makePost(12, 0, 18, 12, 'scheduled', 'Post', 'Belenes de ratán hechos a mano.'),
  makePost(13, 0, 18, 18, 'scheduled', 'Reel', 'Así se trenza el ratán.', true),
  makePost(14, 0, 18, 20, 'draft', 'Post', 'Puestos que no te puedes saltar.'),
  makePost(15, 0, 18, 21, 'draft', 'Story', 'Horario del mercado.'),
  makePost(16, 0, 19, 18, 'scheduled', 'Story', 'Son las seis de la mañana y Satok ya está lleno.', true, {
    content_structure: {
      topic: 'el mercado de Satok un domingo',
      delivery: 'instagram',
      frames: [
        { index: 1, role: 'hook', text: 'Son las seis de la mañana y Satok ya está lleno.', state: 'pending', rendered_url: 'https://cdn.example.test/kuching-16.jpg' },
        { index: 2, role: 'body', text: '¿Qué desayunas tú un domingo?', sticker: 'poll', sticker_payload: { question: 'Laksa / Kolo mee' }, state: 'pending', rendered_url: 'https://cdn.example.test/kuching-17.jpg' },
        { index: 3, role: 'body', text: 'Pide la mesa del fondo. Corre el aire.', state: 'pending', rendered_url: 'https://cdn.example.test/kuching-18.jpg' },
        { index: 4, role: 'cta', text: '¿Qué quieres saber antes de venir?', sticker: 'question', sticker_payload: { prompt: 'Pregúntame por el mercado' }, state: 'pending', rendered_url: 'https://cdn.example.test/kuching-19.jpg' },
      ],
    },
  }),
  makePost(17, 0, 21, 19, 'proposal', 'Post', 'La casa larga más cercana está a 40 minutos. Esto es lo que conviene saber antes de ir.\n\nLleva un detalle para compartir, pregunta antes de hacer fotos y quédate a cenar si te invitan.', true),
  makePost(18, 0, 23, 20, 'proposal', 'Reel', 'Nochebuena en el río: qué barca coger y dónde sentarte.\n\nLa última sale a las 21:30.', true),
  makePost(19, 0, 25, 12, 'proposal', 'Story', 'Feliz Navidad desde el muelle.', true),
  makePost(20, 0, 27, 19, 'proposal', 'Carrusel', 'Cinco sitios abiertos el día después de Navidad.\n\nGuárdalo para el domingo.', true),
  makePost(21, 0, 30, 19, 'draft', 'Post', 'Lo que aprendimos este año hablando con cocineras.'),
  makePost(22, 1, 2, 19, 'scheduled', 'Post', 'Primer mercado del año: qué hay de temporada.', true),
  makePost(23, 1, 8, 20, 'draft', 'Reel', 'Receta de kolo mee en 45 segundos.'),
  makePost(24, 1, 14, 19, 'draft', 'Carrusel', 'Ruta de un día por Padawan.'),
];

const CAMPAIGNS: Record<string, Record<string, unknown>> = {
  '2026-12-01': {
    id: 'camp-dec-2026',
    account_id: 12,
    month_date: '2026-12-01',
    strategy_mode: 'personal_storyline',
    title: 'Navidad a la orilla del río',
    description: 'Contar las fiestas de Kuching desde dentro: mercados, barcas y mesas compartidas.',
    status: 'approved',
    generated_by: 'hermes',
    milestones: [],
    weekly_focus: {
      '1': 'Mercados que madrugan',
      '2': 'Cruzar el río',
      '3': 'Comer en diciembre',
      '4': 'Quién se queda en casa',
    },
    shot_list: {
      '1': [{ format: 'post', brief: '2 fotos de puestos en Satok' }],
      '2': [{ format: 'reel', brief: '1 reel desde la barca' }],
      '3': [{ format: 'post', brief: '3 fotos de platos, con manos' }],
      '4': [{ format: 'reel', brief: '1 foto de mesa larga y 1 reel del muelle' }],
    },
  },
  '2027-01-01': {
    id: 'camp-jan-2027',
    account_id: 12,
    month_date: '2027-01-01',
    strategy_mode: 'commercial_campaign',
    title: 'Reservas para febrero',
    description: 'Enseñar cómo es dormir aquí y abrir las reservas de Año Nuevo Chino.',
    status: 'pending_approval',
    generated_by: 'hermes',
    milestones: [],
    weekly_focus: {
      '1': 'Así empieza el año',
      '2': 'Una noche en la casa',
      '3': 'Qué incluye la reserva',
      '4': 'Últimas habitaciones',
    },
    shot_list: {
      '1': [{ format: 'post', brief: '1 foto del patio al amanecer' }],
      '2': [{ format: 'reel', brief: '2 reels de habitaciones' }],
      '3': [{ format: 'post', brief: '4 fotos del desayuno y los detalles' }],
      '4': [{ format: 'reel', brief: '1 reel de la calle de noche' }],
    },
  },
};

const PROPOSAL_DEC = {
  id: 'prop-dec-21',
  account_id: '12',
  week_start: '2026-12-21',
  status: 'pending_approval',
  created_at: '2026-12-15T08:00:00+08:00',
  slots: [
    {
      day: 'monday',
      post_id: 17,
      scheduled_at: '2026-12-21T19:00:00+08:00',
      image_id: 'drv-17',
      media_url: 'https://cdn.example.test/kuching-17.jpg',
      theme: 'Casa larga',
      caption: BASE_POSTS[16].content,
      post_type: 'post',
    },
    {
      day: 'wednesday',
      post_id: 18,
      scheduled_at: '2026-12-23T20:00:00+08:00',
      image_id: 'drv-18',
      media_url: 'https://cdn.example.test/kuching-18.jpg',
      theme: 'Nochebuena',
      caption: BASE_POSTS[17].content,
      post_type: 'reel',
    },
    {
      day: 'friday',
      post_id: 19,
      scheduled_at: '2026-12-25T12:00:00+08:00',
      image_id: 'drv-19',
      media_url: 'https://cdn.example.test/kuching-19.jpg',
      theme: 'Navidad',
      caption: BASE_POSTS[18].content,
      post_type: 'story',
    },
    {
      day: 'sunday',
      post_id: 20,
      scheduled_at: '2026-12-27T19:00:00+08:00',
      image_id: 'drv-20',
      media_url: 'https://cdn.example.test/kuching-20.jpg',
      theme: 'Día después',
      caption: BASE_POSTS[19].content,
      post_type: 'carousel',
    },
  ],
};

function buildStoriesPayload(storyState: StoryState, withVideo = false) {
  const active = [
    {
      id: 8,
      text: '¿Laksa o kolo mee?',
      media_url: 'https://cdn.example.test/kuching-6.jpg',
      published_at: '2026-12-14T14:00:00+08:00',
      expires_at: '2026-12-15T14:00:00+08:00',
      views: 212,
    },
  ];
  const week = [
    { date: '2026-12-14', label: 'lun 14', published: 2, scheduled: 0, missing: 0 },
    { date: '2026-12-15', label: 'mar 15', published: 0, scheduled: 0, missing: 1, is_today: true },
    { date: '2026-12-16', label: 'mié 16', published: 0, scheduled: 0, missing: 0 },
    { date: '2026-12-17', label: 'jue 17', published: 0, scheduled: 0, missing: 0 },
    { date: '2026-12-18', label: 'vie 18', published: 0, scheduled: 2, missing: 0 },
    { date: '2026-12-19', label: 'sáb 19', published: 0, scheduled: 0, missing: 0 },
    { date: '2026-12-20', label: 'dom 20', published: 0, scheduled: 0, missing: 0 },
  ];

  if (storyState === 'none') {
    return { active, sequences: [], week };
  }

  const prep = storyState === 'prep' || storyState === 'notg';
  const frameMedia = (idx: number, defaultUrl: string | null) => {
    if (withVideo && idx === 3) {
      return {
        media_type: 'video',
        rendered_url: 'https://cdn.example.test/kuching-vid-8.mp4',
        cover_url: 'https://cdn.example.test/kuching-8.jpg',
        duration_seconds: 12,
      };
    }
    if (prep && idx === 3) {
      return { media_type: null, rendered_url: null };
    }
    return {
      media_type: 'image',
      rendered_url: defaultUrl ?? 'https://cdn.example.test/kuching-11.jpg',
    };
  };

  const frameState = (idx: number) => {
    if (storyState === 'sched') return 'pending';
    if (storyState === 'part') return idx <= 2 ? 'published' : 'pending';
    if (storyState === 'unc') return idx <= 2 ? 'published' : idx === 3 ? 'publishing' : 'pending';
    if (storyState === 'sent') return 'sent';
    return 'pending';
  };

  const statusMap: Record<Exclude<StoryState, 'none'>, string> = {
    prep: 'draft',
    notg: 'draft',
    sched: 'scheduled',
    part: 'failed',
    unc: 'publish_uncertain',
    sent: 'sent_to_telegram',
  };

  const mainSeq = {
    id: 101,
    user_id: 'u1',
    instagram_account_id: 12,
    content: 'Son las seis de la mañana y Satok ya está lleno.',
    media_url: 'https://cdn.example.test/kuching-3.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: statusMap[storyState],
    scheduled_at: storyState === 'sched' ? '2026-12-15T18:00:00+08:00' : null,
    created_at: '2026-12-15T08:00:00+08:00',
    content_structure: {
      topic: 'el mercado de Satok un domingo',
      delivery: storyState === 'sent' ? 'telegram' : 'instagram',
      failed_frame_index: storyState === 'part' ? 3 : undefined,
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Son las seis de la mañana y Satok ya está lleno.',
          sticker: null,
          state: frameState(1),
          ...frameMedia(1, 'https://cdn.example.test/kuching-3.jpg'),
        },
        {
          index: 2,
          role: 'body',
          text: '¿Qué desayunas tú un domingo?',
          sticker: 'poll',
          sticker_payload: { question: 'Laksa / Kolo mee' },
          state: frameState(2),
          ...frameMedia(2, 'https://cdn.example.test/kuching-7.jpg'),
        },
        {
          index: 3,
          role: 'body',
          text: 'Pide la mesa del fondo. Corre el aire.',
          sticker: null,
          state: frameState(3),
          ...frameMedia(3, 'https://cdn.example.test/kuching-11.jpg'),
        },
        {
          index: 4,
          role: 'cta',
          text: '¿Qué quieres saber antes de venir?',
          sticker: 'question',
          sticker_payload: { prompt: 'Pregúntame por el mercado' },
          state: frameState(4),
          ...frameMedia(4, 'https://cdn.example.test/kuching-9.jpg'),
        },
      ],
    },
  };

  const otras = [
    {
      id: 102,
      user_id: 'u1',
      instagram_account_id: 12,
      content: 'Tres cosas que no sabías del laksa.',
      post_type: 'STORIES',
      content_format: 'story',
      status: 'draft',
      scheduled_at: null,
      created_at: '2026-12-13T10:00:00+08:00',
      content_structure: {
        topic: null,
        frames: [
          { index: 1, text: 'Tres cosas que no sabías del laksa.', state: 'pending', rendered_url: null },
          { index: 2, text: '¿Con cuál te quedas?', sticker: 'poll', sticker_payload: { question: 'Con gambas / Sin gambas' }, state: 'pending', rendered_url: null },
          { index: 3, text: 'Guárdate el sitio para mañana.', state: 'pending', rendered_url: null },
        ],
      },
    },
    {
      id: 103,
      user_id: 'u1',
      instagram_account_id: 12,
      content: 'El río al atardecer, sin filtros.',
      post_type: 'STORIES',
      content_format: 'story',
      status: 'draft',
      scheduled_at: null,
      created_at: '2026-12-12T10:00:00+08:00',
      content_structure: {
        topic: null,
        frames: [
          { index: 1, text: 'El río al atardecer, sin filtros.', state: 'pending', rendered_url: null },
          { index: 2, text: '¿Lo has cruzado en barca?', sticker: 'poll', sticker_payload: { question: 'Sí / Todavía no' }, state: 'pending', rendered_url: null },
          { index: 3, text: 'Pregúntame cómo llegar.', sticker: 'question', sticker_payload: { prompt: 'Cómo llegar' }, state: 'pending', rendered_url: null },
        ],
      },
    },
    {
      id: 104,
      user_id: 'u1',
      instagram_account_id: 12,
      content: 'A las siete ya hay monos en la playa.',
      post_type: 'STORIES',
      content_format: 'story',
      status: 'draft',
      scheduled_at: null,
      created_at: '2026-12-11T10:00:00+08:00',
      content_structure: {
        topic: 'una mañana en Bako',
        frames: [
          { index: 1, text: 'A las siete ya hay monos en la playa.', state: 'pending', rendered_url: 'https://cdn.example.test/kuching-5.jpg' },
          { index: 2, text: 'Lleva agua. Mucha.', state: 'pending', rendered_url: null },
          { index: 3, text: '¿Te apuntas?', sticker: 'poll', sticker_payload: { question: 'Voy / Otro día' }, state: 'pending', rendered_url: null },
        ],
      },
    },
  ];

  return { active, sequences: [mainSeq, ...otras], week };
}

const DRIVE_FILES = [
  { id: 'drv-21', name: 'kuching-21.jpg', mime_type: 'image/jpeg', thumbnail_url: 'https://cdn.example.test/kuching-21.jpg' },
  { id: 'drv-22', name: 'kuching-22.jpg', mime_type: 'image/jpeg', thumbnail_url: 'https://cdn.example.test/kuching-22.jpg' },
  { id: 'drv-23', name: 'kuching-23.mp4', mime_type: 'video/mp4', duration_seconds: 18, thumbnail_url: 'https://cdn.example.test/kuching-23.jpg' },
  { id: 'drv-24', name: 'kuching-24.jpg', mime_type: 'image/jpeg', thumbnail_url: 'https://cdn.example.test/kuching-24.jpg' },
  { id: 'drv-25', name: 'kuching-25.jpg', mime_type: 'image/jpeg', thumbnail_url: 'https://cdn.example.test/kuching-25.jpg' },
  { id: 'drv-26', name: 'kuching-26.mp4', mime_type: 'video/mp4', duration_seconds: 102, thumbnail_url: 'https://cdn.example.test/kuching-26.jpg' },
  { id: 'drv-27', name: 'kuching-27.jpg', mime_type: 'image/jpeg', thumbnail_url: 'https://cdn.example.test/kuching-27.jpg' },
  { id: 'drv-28', name: 'kuching-28.jpg', mime_type: 'image/jpeg', thumbnail_url: 'https://cdn.example.test/kuching-28.jpg' },
  { id: 'drv-29', name: 'kuching-29.mp4', mime_type: 'video/mp4', duration_seconds: 41, thumbnail_url: 'https://cdn.example.test/kuching-29.jpg' },
  { id: 'drv-30', name: 'kuching-30.jpg', mime_type: 'image/jpeg', thumbnail_url: 'https://cdn.example.test/kuching-30.jpg' },
];

/* ── API mock configurable ── */

interface MockApiOptions {
  billy?: BillyState;
  storyState?: StoryState;
  storyVideo?: boolean;
  driveState?: DriveState;
  netState?: NetState;
  posts?: MockPost[];
}

interface MockController {
  setBilly(next: BillyState): void;
  setStoryState(next: StoryState, video?: boolean): void;
  setDriveState(next: DriveState): void;
  setNetState(next: NetState): void;
  releasePending(): void;
}

async function setupMockApi(page: Page, initial: MockApiOptions = {}): Promise<MockController> {
  let billy: BillyState = initial.billy ?? 'idle';
  let storyState: StoryState = initial.storyState ?? 'prep';
  let storyVideo = initial.storyVideo ?? false;
  let driveState: DriveState = initial.driveState ?? 'ok';
  let netState: NetState = initial.netState ?? 'ok';
  let posts: MockPost[] = structuredClone(initial.posts ?? BASE_POSTS);
  const pendingResolvers: Array<() => void> = [];

  await page.route(/^https:\/\/fonts\./, route => route.abort());
  await page.route('https://cdn.example.test/**', route => {
    const match = route.request().url().match(/(\d+)/);
    const idx = match ? Number(match[1]) : 1;
    return route.fulfill({ contentType: 'image/svg+xml', body: kuchingSvg(idx) });
  });

  const holdIfLoading = async (route: Route, fallback: () => Promise<void>) => {
    if (netState !== 'load') return fallback();
    await new Promise<void>(resolve => {
      pendingResolvers.push(() => {
        route.abort().catch(() => {});
        resolve();
      });
    });
  };

  await page.route(`${API}/**`, async (route: Route) => {
    const url = new URL(route.request().url());
    const pathname = url.pathname;
    const method = route.request().method();

    if (pathname === '/instagram/accounts') {
      return route.fulfill({
        json: [
          {
            id: 12,
            username: 'casa.kuching',
            account_name: 'Casa Kuching',
            primary_timezone: TZ,
            secondary_timezone: 'Europe/Madrid',
            telegram_chat_id: storyState === 'notg' ? null : '987654',
            drive_folder_id: billy === 'drive' || driveState === 'off' ? null : 'drv-kuching',
            is_active: true,
          },
        ],
      });
    }

    if (pathname === '/api/agent/logs/latest') {
      if (billy === 'drive') {
        return route.fulfill({
          json: {
            id: 'log-drive',
            account_id: 12,
            run_at: '2026-12-15T10:00:05+08:00',
            images_scanned: 0,
            images_analyzed: 0,
            posts_drafted: 0,
            error: 'Drive disconnected: RefreshError 401 invalid_grant',
            duration_ms: 120,
          },
        });
      }
      if (billy === 'empty') {
        return route.fulfill({
          json: {
            id: 'log-empty',
            account_id: 12,
            run_at: '2026-12-15T10:05:00+08:00',
            images_scanned: 0,
            images_analyzed: 0,
            posts_drafted: 0,
            error: null,
            duration_ms: 210,
          },
        });
      }
      return route.fulfill({ json: null });
    }

    if (pathname === '/api/agent/trigger' && method === 'POST') {
      if (billy === 'drive') {
        return route.fulfill({ status: 503, json: { detail: 'Google Drive not connected' } });
      }
      return route.fulfill({ status: 202, json: { status: 'started' } });
    }

    if (pathname === '/api/agent/campaign') {
      return holdIfLoading(route, async () => {
        if (netState === 'err') return route.fulfill({ status: 500, json: { detail: 'error simulado' } });
        if (netState === 'empty') return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
        const month = url.searchParams.get('month_date') ?? '2026-12-01';
        const camp = CAMPAIGNS[month];
        if (!camp) return route.fulfill({ status: 404, json: { detail: 'sin campaña' } });
        return route.fulfill({ json: camp });
      });
    }

    if (/^\/api\/agent\/campaign\/[^/]+\/approve$/.test(pathname)) {
      return route.fulfill({ json: { status: 'approved' } });
    }
    if (/^\/api\/agent\/campaign\/[^/]+\/reject$/.test(pathname)) {
      return route.fulfill({ json: { status: 'rejected' } });
    }

    if (pathname === '/api/agent/proposals') {
      return holdIfLoading(route, async () => {
        if (netState === 'err') return route.fulfill({ status: 500, json: { detail: 'error simulado' } });
        if (netState === 'empty') return route.fulfill({ json: [] });
        return route.fulfill({ json: [PROPOSAL_DEC] });
      });
    }

    if (pathname === '/api/posts' && method === 'GET') {
      return holdIfLoading(route, async () => {
        if (netState === 'err') return route.fulfill({ status: 500, json: { detail: 'error simulado' } });
        if (netState === 'empty') return route.fulfill({ json: [] });
        return route.fulfill({ json: posts });
      });
    }

    const postMatch = pathname.match(/^\/api\/posts\/(\d+)$/);
    if (postMatch && method === 'GET') {
      const id = Number(postMatch[1]);
      const found = posts.find(p => p.id === id);
      const measured = found && found.status === 'published' && found.content_format !== 'story';
      if (measured) {
        const post_metrics = { impressions: 840, reach: 620, likes: 45, comments: 12, saves: 34, shares: 9, reels_skip_rate: found.content_format === 'reel' ? 38.5 : null };
        return route.fulfill({ json: { ...found, post_metrics } });
      }
      return found ? route.fulfill({ json: found }) : route.fulfill({ status: 404, json: { detail: 'no encontrado' } });
    }
    if (postMatch && method === 'DELETE') {
      const id = Number(postMatch[1]);
      posts = posts.filter(p => p.id !== id);
      return route.fulfill({ status: 204, body: '' });
    }

    const thumbMatch = pathname.match(/^\/api\/posts\/(\d+)\/thumbnail$/);
    if (thumbMatch) {
      return route.fulfill({ contentType: 'image/svg+xml', body: kuchingSvg(Number(thumbMatch[1])) });
    }

    if (pathname === '/api/stories' && method === 'GET') {
      return holdIfLoading(route, async () => {
        if (netState === 'err') return route.fulfill({ status: 500, json: { detail: 'error simulado' } });
        if (netState === 'empty') {
          return route.fulfill({
            json: {
              active: [],
              sequences: [],
              week: buildStoriesPayload('none').week,
            },
          });
        }
        return route.fulfill({ json: buildStoriesPayload(storyState, storyVideo) });
      });
    }

    if (pathname === '/api/drive/images') {
      if (driveState === 'load') {
        await new Promise<void>(resolve => {
          pendingResolvers.push(() => {
            route.abort().catch(() => {});
            resolve();
          });
        });
        return;
      }
      if (driveState === 'off') return route.fulfill({ status: 503, json: { detail: 'Drive desconectado' } });
      if (driveState === 'err') return route.fulfill({ status: 500, json: { detail: 'Error de Drive' } });
      if (driveState === 'empty') return route.fulfill({ json: [] });
      return route.fulfill({ json: DRIVE_FILES });
    }

    if (method === 'GET') return route.fulfill({ json: [] });
    return route.fulfill({ json: { ok: true } });
  });

  return {
    setBilly: next => { billy = next; },
    setStoryState: (next, video = false) => { storyState = next; storyVideo = video; },
    setDriveState: next => { driveState = next; },
    setNetState: next => { netState = next; },
    releasePending: () => {
      while (pendingResolvers.length > 0) {
        pendingResolvers.pop()?.();
      }
    },
  };
}

/* ── Motor de medición y comparación (AD-16) ── */

interface ElementMetrics {
  text: string;
  rect: { x: number; y: number; width: number; height: number };
  fontSize: string;
  fontWeight: string;
  color: string;
  backgroundColor: string;
  borderTop: string;
  borderRight: string;
  borderBottom: string;
  borderLeft: string;
  borderRadius: string;
  boxShadow: string;
  paddingTop: number;
  paddingRight: number;
  paddingBottom: number;
  paddingLeft: number;
  rowGap: number;
  columnGap: number;
  animationName: string;
  animationDuration: string;
}

interface CompareOptions {
  checkText?: boolean;
  fluidWidth?: boolean;
  fluidHeight?: boolean;
  skipBorder?: boolean;
  skipFontSize?: boolean;
  skipPadding?: boolean;
}

interface Mismatch {
  element: string;
  property: string;
  expected: string;
  actual: string;
}

async function readMetrics(locator: Locator): Promise<ElementMetrics> {
  await expect(locator).toBeVisible({ timeout: 2000 });
  return locator.evaluate(el => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const px = (v: string) => {
      const n = parseFloat(v);
      return Number.isFinite(n) ? n : 0;
    };
    const normBorder = (w: string, s: string, c: string) =>
      s === 'none' || px(w) === 0 ? 'none' : `${w} ${s} ${c}`;
    const normShadow = (raw: string) => {
      if (!raw || raw === 'none') return 'none';
      const parts = raw
        .split(/,(?![^(]*\))/)
        .map(s => s.trim())
        .filter(s => s !== 'rgba(0, 0, 0, 0) 0px 0px 0px 0px');
      return parts.length ? parts.join(', ') : 'none';
    };
    const text = ((el as HTMLElement).innerText ?? el.textContent ?? '').replace(/\s+/g, ' ').trim();
    return {
      text,
      rect: { x: r.x, y: r.y, width: r.width, height: r.height },
      fontSize: cs.fontSize,
      fontWeight: cs.fontWeight,
      color: cs.color,
      backgroundColor: cs.backgroundColor,
      borderTop: normBorder(cs.borderTopWidth, cs.borderTopStyle, cs.borderTopColor),
      borderRight: normBorder(cs.borderRightWidth, cs.borderRightStyle, cs.borderRightColor),
      borderBottom: normBorder(cs.borderBottomWidth, cs.borderBottomStyle, cs.borderBottomColor),
      borderLeft: normBorder(cs.borderLeftWidth, cs.borderLeftStyle, cs.borderLeftColor),
      borderRadius: cs.borderRadius,
      boxShadow: normShadow(cs.boxShadow),
      paddingTop: px(cs.paddingTop),
      paddingRight: px(cs.paddingRight),
      paddingBottom: px(cs.paddingBottom),
      paddingLeft: px(cs.paddingLeft),
      rowGap: px(cs.rowGap),
      columnGap: px(cs.columnGap),
      animationName: cs.animationName,
      animationDuration: cs.animationDuration,
    };
  });
}

function compareMetrics(
  label: string,
  expected: ElementMetrics,
  actual: ElementMetrics,
  opts: CompareOptions = {},
): Mismatch[] {
  const diffs: Mismatch[] = [];
  const push = (property: string, exp: string | number, act: string | number) => {
    diffs.push({ element: label, property, expected: String(exp), actual: String(act) });
  };

  if (opts.checkText !== false && expected.text !== actual.text) {
    push('text', expected.text, actual.text);
  }
  if (!opts.skipFontSize && expected.fontSize !== actual.fontSize) {
    push('fontSize', expected.fontSize, actual.fontSize);
  }
  if (expected.fontWeight !== actual.fontWeight) push('fontWeight', expected.fontWeight, actual.fontWeight);
  if (expected.color !== actual.color) push('color', expected.color, actual.color);
  if (expected.backgroundColor !== actual.backgroundColor) {
    push('backgroundColor', expected.backgroundColor, actual.backgroundColor);
  }
  if (!opts.skipBorder) {
    if (
      expected.borderTop !== actual.borderTop ||
      expected.borderRight !== actual.borderRight ||
      expected.borderBottom !== actual.borderBottom ||
      expected.borderLeft !== actual.borderLeft
    ) {
      push(
        'border',
        `${expected.borderTop} | ${expected.borderRight} | ${expected.borderBottom} | ${expected.borderLeft}`,
        `${actual.borderTop} | ${actual.borderRight} | ${actual.borderBottom} | ${actual.borderLeft}`,
      );
    }
  }
  if (expected.borderRadius !== actual.borderRadius) push('borderRadius', expected.borderRadius, actual.borderRadius);
  if (expected.boxShadow !== actual.boxShadow) push('boxShadow', expected.boxShadow, actual.boxShadow);

  if (!opts.skipPadding) {
    const paddingMismatches: string[] = [];
    if (Math.abs(expected.paddingTop - actual.paddingTop) > 2) {
      paddingMismatches.push(`top ${expected.paddingTop}!=${actual.paddingTop}`);
    }
    if (Math.abs(expected.paddingRight - actual.paddingRight) > 2) {
      paddingMismatches.push(`right ${expected.paddingRight}!=${actual.paddingRight}`);
    }
    if (Math.abs(expected.paddingBottom - actual.paddingBottom) > 2) {
      paddingMismatches.push(`bottom ${expected.paddingBottom}!=${actual.paddingBottom}`);
    }
    if (Math.abs(expected.paddingLeft - actual.paddingLeft) > 2) {
      paddingMismatches.push(`left ${expected.paddingLeft}!=${actual.paddingLeft}`);
    }
    if (paddingMismatches.length > 0) {
      push(
        'padding',
        `${expected.paddingTop}/${expected.paddingRight}/${expected.paddingBottom}/${expected.paddingLeft}`,
        `${actual.paddingTop}/${actual.paddingRight}/${actual.paddingBottom}/${actual.paddingLeft}`,
      );
    }
  }

  if (
    Math.abs(expected.rowGap - actual.rowGap) > 2 ||
    Math.abs(expected.columnGap - actual.columnGap) > 2
  ) {
    push('gap', `${expected.rowGap}x${expected.columnGap}`, `${actual.rowGap}x${actual.columnGap}`);
  }

  if (!opts.fluidWidth && Math.abs(expected.rect.width - actual.rect.width) > 2) {
    push('width', expected.rect.width.toFixed(1), actual.rect.width.toFixed(1));
  }
  if (!opts.fluidHeight && Math.abs(expected.rect.height - actual.rect.height) > 2) {
    push('height', expected.rect.height.toFixed(1), actual.rect.height.toFixed(1));
  }

  return diffs;
}

async function comparePair(
  label: string,
  mockLoc: Locator,
  appLoc: Locator,
  opts: CompareOptions = {},
): Promise<Mismatch[]> {
  const [m, a] = await Promise.all([readMetrics(mockLoc), readMetrics(appLoc)]);
  return compareMetrics(label, m, a, opts);
}

/* Spec «Tamaños según la pantalla» (21.9c): a 375 y 768 px los botones miden ≥ 44 px, aunque el boceto los dibuje más bajos. */
async function comparePairTouch(
  width: number,
  element: string,
  mockLoc: Locator,
  appLoc: Locator,
  opts: Parameters<typeof comparePair>[3] = {},
): Promise<Mismatch[]> {
  if (width >= 1440) return comparePair(element, mockLoc, appLoc, opts);
  const diffs = await comparePair(element, mockLoc, appLoc, { ...opts, fluidHeight: true });
  const box = await appLoc.first().boundingBox();
  if (!box || box.height < 44) {
    diffs.push({ element, property: 'height', expected: '>= 44px', actual: `${box?.height?.toFixed(1) ?? 'null'}px` });
  }
  return diffs;
}

/* Bloque 31.2: a 375 px el titular de la barra de mes baja a --sl-fs-lg (16 px) para caber junto a las flechas de 44 px. */
async function compareMonthBarTitle(
  width: number,
  element: string,
  mockLoc: Locator,
  appLoc: Locator,
): Promise<Mismatch[]> {
  if (width !== 375) return comparePair(element, mockLoc, appLoc, { fluidWidth: true });
  const diffs = await comparePair(element, mockLoc, appLoc, {
    fluidWidth: true,
    skipFontSize: true,
    fluidHeight: true,
  });
  const fs = await appLoc.evaluate(el => getComputedStyle(el).fontSize);
  if (fs !== '16px') {
    diffs.push({ element, property: 'fontSize', expected: '16px', actual: fs });
  }
  return diffs;
}

async function compareOrderedList(
  groupLabel: string,
  mockLoc: Locator,
  appLoc: Locator,
  opts: CompareOptions = {},
): Promise<Mismatch[]> {
  const [mockCount, appCount] = await Promise.all([mockLoc.count(), appLoc.count()]);
  if (mockCount !== appCount) {
    return [{ element: groupLabel, property: 'count', expected: String(mockCount), actual: String(appCount) }];
  }

  const diffs: Mismatch[] = [];
  const mockMetrics: ElementMetrics[] = [];
  const appMetrics: ElementMetrics[] = [];

  for (let i = 0; i < mockCount; i++) {
    const [m, a] = await Promise.all([readMetrics(mockLoc.nth(i)), readMetrics(appLoc.nth(i))]);
    mockMetrics.push(m);
    appMetrics.push(a);
    diffs.push(...compareMetrics(`${groupLabel}[${i}]`, m, a, opts));
  }

  // Comprobar el orden visual en pantalla (arriba→abajo, izquierda→derecha)
  const sortOrder = (arr: ElementMetrics[]) =>
    arr
      .map((m, idx) => ({ idx, y: Math.round(m.rect.y / 4), x: Math.round(m.rect.x) }))
      .sort((a, b) => (a.y !== b.y ? a.y - b.y : a.x - b.x))
      .map(item => item.idx);

  const mockOrder = sortOrder(mockMetrics).join(',');
  const appOrder = sortOrder(appMetrics).join(',');
  if (mockOrder !== appOrder) {
    diffs.push({ element: groupLabel, property: 'order', expected: mockOrder, actual: appOrder });
  }

  return diffs;
}

async function assertNoOverflow(page: Page, label: string): Promise<Mismatch[]> {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  return overflow
    ? [{ element: label, property: 'overflow', expected: 'scrollWidth <= innerWidth', actual: 'horizontal overflow' }]
    : [];
}

interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

function pushIfOutside(label: string, inner: Box | null, outer: Box | null, diffs: Mismatch[]): void {
  if (!inner || !outer) {
    diffs.push({ element: label, property: 'boundingBox', expected: 'visible', actual: 'null' });
    return;
  }
  const inside =
    inner.x >= outer.x - 1 &&
    inner.x + inner.width <= outer.x + outer.width + 1 &&
    inner.y >= outer.y - 1 &&
    inner.y + inner.height <= outer.y + outer.height + 1;
  if (!inside) {
    diffs.push({
      element: label,
      property: 'inside-photo',
      expected: `within (${outer.x.toFixed(1)},${outer.y.toFixed(1)},${outer.width.toFixed(1)}x${outer.height.toFixed(1)})`,
      actual: `(${inner.x.toFixed(1)},${inner.y.toFixed(1)},${inner.width.toFixed(1)}x${inner.height.toFixed(1)})`,
    });
  }
}

async function readBoxes(locator: Locator): Promise<Box[]> {
  const count = await locator.count();
  const boxes: Box[] = [];
  for (let i = 0; i < count; i++) {
    const box = await locator.nth(i).boundingBox();
    if (box) boxes.push(box);
  }
  return boxes;
}

function checkNoHorizontalOverlap(label: string, boxes: Box[], diffs: Mismatch[]): void {
  for (let i = 1; i < boxes.length; i++) {
    const prev = boxes[i - 1];
    const curr = boxes[i];
    if (prev.x + prev.width > curr.x + 1) {
      diffs.push({
        element: `${label}[${i}]`,
        property: 'overlap',
        expected: `x >= ${(prev.x + prev.width).toFixed(1)}`,
        actual: curr.x.toFixed(1),
      });
    }
  }
}

/* ── Capturas enfrentadas (boceto | app) ── */

async function saveSideBySide(
  browser: Browser,
  pageMock: Page,
  pageApp: Page,
  zone: string,
  width: Width,
): Promise<void> {
  fs.mkdirSync(FIDELITY_DIR, { recursive: true });
  const outPath = path.join(FIDELITY_DIR, `${zone}-${width}.png`);

  let mockBuf: Buffer;
  let appBuf: Buffer;
  try {
    mockBuf = await pageMock.screenshot({ fullPage: true });
    appBuf = await pageApp.screenshot({ fullPage: true });
  } catch {
    return;
  }

  const compositePage = await browser.newPage();
  try {
    const mockB64 = `data:image/png;base64,${mockBuf.toString('base64')}`;
    const appB64 = `data:image/png;base64,${appBuf.toString('base64')}`;
    const dataUrl = await compositePage.evaluate(
      async ({ leftSrc, rightSrc, titleLeft, titleRight }) => {
        const load = (src: string) =>
          new Promise<HTMLImageElement>((resolve, reject) => {
            const img = new Image();
            img.onload = () => resolve(img);
            img.onerror = reject;
            img.src = src;
          });
        const [left, right] = await Promise.all([load(leftSrc), load(rightSrc)]);
        const header = 32;
        const gap = 16;
        const w = left.width + gap + right.width;
        const h = header + Math.max(left.height, right.height);
        const canvas = document.createElement('canvas');
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext('2d');
        if (!ctx) throw new Error('no 2d context');
        ctx.fillStyle = '#080c18';
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = '#f0f2f8';
        ctx.font = 'bold 14px system-ui, sans-serif';
        ctx.fillText(titleLeft, 12, 21);
        ctx.fillText(titleRight, left.width + gap + 12, 21);
        ctx.drawImage(left, 0, header);
        ctx.drawImage(right, left.width + gap, header);
        return canvas.toDataURL('image/png');
      },
      {
        leftSrc: mockB64,
        rightSrc: appB64,
        titleLeft: `Boceto · ${zone} (${width}px)`,
        titleRight: `App · ${zone} (${width}px)`,
      },
    );
    const base64 = dataUrl.replace(/^data:image\/png;base64,/, '');
    fs.writeFileSync(outPath, Buffer.from(base64, 'base64'));
  } finally {
    await compositePage.close();
  }
}

/* ── Helpers para abrir boceto y app sincronizados ── */

async function openMockup(
  browser: Browser,
  width: Width,
  opts: { reducedMotion?: 'reduce' | 'no-preference' } = {},
): Promise<{ page: Page; close: () => Promise<void> }> {
  const ctx = await browser.newContext({
    timezoneId: TZ,
    viewport: { width, height: 1000 },
    reducedMotion: opts.reducedMotion ?? 'reduce',
  });
  const page = await ctx.newPage();
  await page.route(/^https:\/\/fonts\./, route => route.abort());
  await page.goto(MOCKUP_URL);
  await page.addStyleTag({ content: '.demo { display: none !important; }' });
  await expect(page.locator('.head h1')).toBeVisible();
  return { page, close: () => ctx.close() };
}

async function setMockupState(
  pageMock: Page,
  patch: {
    billy?: BillyState;
    place?: 'head';
    tab?: 'cal' | 'feed' | 'stories' | 'list';
    view?: 'month' | 'week' | 'day' | 'agenda';
    st?: StoryState;
    net?: NetState;
    drv?: DriveState;
    slot?: number | null;
    video?: boolean;
  },
): Promise<void> {
  await pageMock.evaluate(p => {
    const clickDemo = (k: string, v: string) => {
      const btn = document.querySelector(`[data-k="${k}"][data-v="${v}"]`) as HTMLElement | null;
      if (!btn) throw new Error(`Control del boceto no encontrado: ${k}=${v}`);
      btn.click();
    };
    if (p.place !== undefined) clickDemo('place', p.place);
    if (p.billy !== undefined) clickDemo('billy', p.billy);
    if (p.tab !== undefined) clickDemo('tab', p.tab);
    if (p.view !== undefined) clickDemo('view', p.view);
    if (p.st !== undefined) clickDemo('st', p.st);
    if (p.net !== undefined) clickDemo('net', p.net);
    if (p.drv !== undefined) clickDemo('drv', p.drv);
    if (p.slot !== undefined && p.slot !== null) {
      const slotBtn = document.querySelector(`.pd[data-slot="${p.slot}"]`) as HTMLElement | null;
      slotBtn?.click();
    }
    if (p.video !== undefined) {
      const selector = p.video ? '[data-up="2"]' : '[data-clr="2"]';
      const btn = document.querySelector(selector) as HTMLElement | null;
      btn?.click();
    }
  }, patch);
}

async function openTwoHoursMockup(
  browser: Browser,
  width: Width,
  view: 'week' | 'day' | 'agenda' | 'detail',
  here: 'mad' | 'kl',
): Promise<{ page: Page; close: () => Promise<void> }> {
  const ctx = await browser.newContext({
    timezoneId: here === 'mad' ? 'Europe/Madrid' : TZ,
    viewport: { width, height: 1000 },
    reducedMotion: 'reduce',
  });
  const page = await ctx.newPage();
  await page.route(/^https:\/\/fonts\./, route => route.abort());
  const w = width < 768 ? 'narrow' : 'wide';
  await page.goto(`${TWO_HOURS_MOCKUP_URL}?view=${view}&here=${here}&w=${w}`);
  await page.addStyleTag({ content: '.controls, .why, header { display: none !important; }' });
  await expect(page.locator('#frame')).toBeVisible();
  return { page, close: () => ctx.close() };
}

async function openApp(
  browser: Browser,
  width: Width,
  apiOpts: MockApiOptions = {},
  opts: { reducedMotion?: 'reduce' | 'no-preference'; clock?: boolean | 'proxy'; timezoneId?: string } = {},
): Promise<{ page: Page; api: MockController; close: () => Promise<void> }> {
  const ctx = await browser.newContext({
    timezoneId: opts.timezoneId ?? TZ,
    viewport: { width, height: 1000 },
    reducedMotion: opts.reducedMotion ?? 'reduce',
  });
  const page = await ctx.newPage();
  if (opts.clock === 'proxy') {
    await page.addInitScript((fixedIso: string) => {
      const fixed = new Date(fixedIso).getTime();
      const RealDate = window.Date;
      const DateProxy = new Proxy(RealDate, {
        construct(target, args, newTarget) {
          if (args.length === 0) return Reflect.construct(target, [fixed], newTarget);
          return Reflect.construct(target, args, newTarget);
        },
        apply() {
          return new RealDate(fixed).toString();
        },
        get(target, prop, receiver) {
          if (prop === 'now') return () => fixed;
          return Reflect.get(target, prop, receiver);
        },
      });
      window.Date = DateProxy as DateConstructor;
    }, NOW.toISOString());
  } else if (opts.clock !== false) {
    await page.clock.install({ time: NOW });
  }
  await setupAuthenticatedState(page);
  const api = await setupMockApi(page, apiOpts);
  await page.goto('/planner');
  await expect(page.locator('main')).toBeVisible();
  return {
    page,
    api,
    close: async () => {
      api.releasePending();
      await ctx.close();
    },
  };
}

function expectNoMismatches(diffs: Mismatch[]): void {
  const message = diffs
    .map(d => `[${d.element}] ${d.property}: esperado="${d.expected}" actual="${d.actual}"`)
    .join('\n');
  expect(diffs, message).toEqual([]);
}

/* ── Autocalibración: verificar que la medición funciona ── */

test.describe('Calibración de la medición', () => {
  test('comparar el boceto consigo mismo da verde', async ({ browser }) => {
    const a = await openMockup(browser, 1440);
    const b = await openMockup(browser, 1440);
    try {
      const diffs: Mismatch[] = [
        ...(await comparePair('cabecera', a.page.locator('.head'), b.page.locator('.head'))),
        ...(await comparePair('titulo', a.page.locator('.head h1'), b.page.locator('.head h1'))),
        ...(await compareOrderedList('pestanas', a.page.locator('.head .seg button'), b.page.locator('.head .seg button'))),
        ...(await compareOrderedList('acciones', a.page.locator('.head .acts .key'), b.page.locator('.head .acts .key'))),
        ...(await comparePair('campana', a.page.locator('.camp'), b.page.locator('.camp'), { checkText: false })),
        ...(await comparePair('calendario', a.page.locator('.cal'), b.page.locator('.cal'), { checkText: false })),
      ];
      expectNoMismatches(diffs);
    } finally {
      await a.close();
      await b.close();
    }
  });

  test('cambiar un color, un texto y un relleno produce exactamente tres fallos', async ({ browser }) => {
    const a = await openMockup(browser, 1440);
    const b = await openMockup(browser, 1440);
    try {
      await b.page.evaluate(() => {
        const h1 = document.querySelector('.head h1') as HTMLElement;
        const sub = document.querySelector('.camp .sub') as HTMLElement;
        const head = document.querySelector('.head') as HTMLElement;
        h1.style.color = 'rgb(255, 0, 128)';
        sub.textContent = 'Texto modificado para calibración';
        head.style.paddingLeft = '40px';
      });

      const diffs: Mismatch[] = [
        ...(await comparePair('titulo', a.page.locator('.head h1'), b.page.locator('.head h1'))),
        ...(await comparePair('subtitulo-campana', a.page.locator('.camp .sub'), b.page.locator('.camp .sub'), { fluidHeight: true })),
        ...(await comparePair('cabecera', a.page.locator('.head'), b.page.locator('.head'), { checkText: false })),
      ];

      expect(diffs).toHaveLength(3);
      expect(diffs.map(d => d.property).sort()).toEqual(['color', 'padding', 'text']);
    } finally {
      await a.close();
      await b.close();
    }
  });
});

/* ── Pruebas de fidelidad por zona y por ancho (375, 768, 1440 px) ── */

for (const width of WIDTHS) {
  test.describe(`Fidelidad Planner · ${width}px`, () => {
    test('cabecera y pestañas', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];
        diffs.push(...(await assertNoOverflow(app.page, 'cabecera')));
        // En 768px las reglas de tamaño (título 18px, pestañas 13px, alto 44px) se comprueban en planner-responsive-rules.spec.ts (AD-19).
        const isCompact = width <= 768;
        const isTablet = width === 768;
        diffs.push(
          ...(await comparePair(
            'cabecera.titulo',
            mock.page.locator('.head h1'),
            app.page.getByRole('heading', { level: 1, name: 'Planner' }),
            { skipFontSize: isTablet, fluidWidth: isTablet, fluidHeight: isTablet },
          )),
        );
        for (const tab of ['Calendario', 'Feed', 'Stories', 'Piezas']) {
          diffs.push(
            ...(await comparePair(
              `cabecera.tab.${tab}`,
              mock.page.locator('.head .seg button', { hasText: tab }),
              app.page.getByRole('tab', { name: tab }),
              { fluidWidth: isCompact, fluidHeight: isCompact, skipFontSize: isTablet, skipPadding: isTablet },
            )),
          );
        }
        diffs.push(
          ...(await compareOrderedList(
            'cabecera.pestanas',
            mock.page.locator('.head .seg button'),
            app.page.getByRole('tablist', { name: 'Vista' }).getByRole('tab'),
            { fluidWidth: isCompact, fluidHeight: isCompact, skipFontSize: isTablet, skipPadding: isTablet },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'cabecera.planificar',
            mock.page.locator('#plan'),
            app.page.getByRole('button', { name: 'Planificar semana' }),
            { fluidWidth: isCompact, fluidHeight: isCompact, skipFontSize: isTablet, skipPadding: isCompact },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'cabecera.nueva-pieza',
            mock.page.locator('#new'),
            app.page.getByRole('button', { name: 'Nueva pieza' }),
            { fluidWidth: isCompact, fluidHeight: isCompact, skipFontSize: isTablet, skipPadding: isCompact },
          )),
        );
        if (isCompact) {
          for (const tab of ['Calendario', 'Feed', 'Stories', 'Piezas']) {
            const box = await app.page.getByRole('tab', { name: tab }).boundingBox();
            if (!box || box.height < 44) {
              diffs.push({
                element: `cabecera.tab.${tab}`,
                property: 'minHeight',
                expected: '>= 44px',
                actual: `${box?.height?.toFixed(1) ?? 'null'}px`,
              });
            }
          }
          for (const btnName of ['Planificar semana', 'Nueva pieza']) {
            const box = await app.page.getByRole('button', { name: btnName }).boundingBox();
            if (!box || box.height < 44) {
              diffs.push({
                element: `cabecera.${btnName}`,
                property: 'minHeight',
                expected: '>= 44px',
                actual: `${box?.height?.toFixed(1) ?? 'null'}px`,
              });
            }
          }
        }
        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'cabecera-y-pestanas', width);
        await mock.close();
        await app.close();
      }
    });

    test('aviso de Billy (4 estados)', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];

        // 1. Reposo: no debe haber parte visible de Billy
        await expect(mock.page.locator('#say')).toBeHidden();
        // El avatar de la propuesta semanal es parte del boceto: se comparan los Billy visibles.
        await expect(app.page.getByRole('img', { name: /^Billy:/ })).toHaveCount(
          await mock.page.getByRole('img', { name: /^Billy:/ }).count(),
        );

        // 2. Planificando
        await setMockupState(mock.page, { billy: 'working' });
        await app.page.getByRole('button', { name: 'Planificar semana' }).click({ timeout: 2000 });
        diffs.push(
          ...(await comparePair(
            'billy.working.mensaje',
            mock.page.locator('#say p'),
            app.page.getByText('Estoy con la propuesta de la semana. En cuanto esté, la tienes debajo del calendario.'),
            { fluidWidth: true, fluidHeight: true },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'billy.working.avatar',
            mock.page.locator('#say svg[role="img"]'),
            app.page.getByRole('img', { name: 'Billy: trabajando' }),
          )),
        );

        // 3. Drive desconectado
        await setMockupState(mock.page, { billy: 'drive' });
        app.api.setBilly('drive');
        await app.page.reload();
        await app.page.getByRole('button', { name: 'Planificar semana' }).click({ timeout: 2000 });
        diffs.push(
          ...(await comparePair(
            'billy.drive.banner',
            mock.page.locator('#say .say'),
            app.page.getByRole('status').filter({ hasText: 'Drive está desconectado' }),
            { checkText: false, fluidWidth: true, fluidHeight: true },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'billy.drive.cta',
            mock.page.locator('#say a'),
            app.page.getByRole('link', { name: 'Conectar Drive' }),
          )),
        );

        // 4. Sin fotos nuevas
        await setMockupState(mock.page, { billy: 'empty' });
        app.api.setBilly('empty');
        await app.page.reload();
        await app.page.getByRole('button', { name: 'Planificar semana' }).click({ timeout: 2000 });
        await expect(
          app.page.getByText('Estoy con la propuesta de la semana. En cuanto esté, la tienes debajo del calendario.'),
        ).toBeVisible({ timeout: 2000 });
        await app.page.clock.runFor(16_000);
        diffs.push(
          ...(await comparePair(
            'billy.empty.mensaje',
            mock.page.locator('#say p'),
            app.page.getByText('No hay fotos nuevas en la carpeta de Drive. Sube alguna y vuelve a pedirme la semana.'),
            { fluidWidth: true, fluidHeight: true },
          )),
        );

        // Captura en estado Drive desconectado
        await setMockupState(mock.page, { billy: 'drive' });
        app.api.setBilly('drive');
        await app.page.reload();
        await app.page.getByRole('button', { name: 'Planificar semana' }).click({ timeout: 2000 });

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'aviso-billy', width);
        await mock.close();
        await app.close();
      }
    });

    test('mes y campaña (aprobada, por revisar, sin campaña)', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        await Promise.all([loadLocalPlusJakarta(mock.page), loadLocalPlusJakarta(app.page)]);
        const diffs: Mismatch[] = [];

        // 1. Diciembre 2026: aprobada + semana actual marcada
        diffs.push(
          ...(await compareMonthBarTitle(
            width,
            'mes.dic.titular',
            mock.page.locator('#label'),
            app.page.getByRole('heading', { level: 2, name: /Diciembre 2026/i }),
          )),
        );
        const campTitleLoc = app.page.getByRole('heading', { level: 2, name: /Campaña de diciembre: Navidad a la orilla del río/i });
        diffs.push(
          ...(await comparePair(
            'camp.dic.titulo',
            mock.page.locator('.camp h2'),
            campTitleLoc,
            { fluidWidth: true, fluidHeight: true, skipFontSize: width === 375 },
          )),
        );
        if (width === 375) {
          // AD-21: el bloque de campaña sigue campana-legible.html (título de 16 px).
          const fs = await campTitleLoc.evaluate(el => getComputedStyle(el).fontSize);
          if (fs !== '16px') {
            diffs.push({ element: 'camp.dic.titulo', property: 'fontSize', expected: '16px', actual: fs });
          }
        }
        // AD-21 (2026-12-29): «Editar en Estrategia» siempre visible en la línea de estado, sin «Ver el mes entero».
        diffs.push(
          ...(await comparePair(
            'camp.dic.enlace',
            mock.page.locator('.camp a'),
            app.page.getByRole('link', { name: 'Editar en Estrategia' }),
            { fluidWidth: width === 375, fluidHeight: width <= 768 },
          )),
        );

        // 2. Enero 2027: por revisar
        await mock.page.locator('#next').click();
        await app.page.getByRole('button', { name: 'Siguiente' }).click({ timeout: 2000 });
        diffs.push(
          ...(await compareMonthBarTitle(
            width,
            'mes.ene.titular',
            mock.page.locator('#label'),
            app.page.getByRole('heading', { level: 2, name: /Enero 2027/i }),
          )),
        );
        // AD-21: campana-legible.html (variante D): botones de 44 px de alto que reparten la fila.
        const boxes = [];
        for (const [element, name] of [
          ['camp.ene.rechazar', 'Rechazar campaña'],
          ['camp.ene.aprobar', 'Aprobar campaña'],
        ]) {
          const button = app.page.getByRole('button', { name });
          await expect(button).toBeVisible();
          const box = (await button.boundingBox())!;
          boxes.push(box);
          if (Math.round(box.height) !== 44) {
            diffs.push({ element, property: 'height', expected: '44px', actual: `${box.height.toFixed(1)}px` });
          }
        }
        if (Math.abs(boxes[0].width - boxes[1].width) > 8 || Math.abs(boxes[0].y - boxes[1].y) > 1) {
          diffs.push({
            element: 'camp.ene.botones',
            property: 'reparto',
            expected: 'misma fila y mismo ancho',
            actual: boxes.map(b => `${b.width.toFixed(0)}@${b.y.toFixed(0)}`).join(' / '),
          });
        }

        // 3. Febrero 2027: sin campaña
        await mock.page.locator('#next').click();
        await app.page.getByRole('button', { name: 'Siguiente' }).click({ timeout: 2000 });
        diffs.push(
          ...(await comparePair(
            'camp.feb.titulo',
            mock.page.locator('.camp h2'),
            app.page.getByRole('heading', { level: 2, name: /Febrero no tiene campaña/i }),
            { fluidWidth: true },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'camp.feb.generar',
            mock.page.locator('.camp button', { hasText: 'Generar campaña' }),
            app.page.getByRole('button', { name: 'Generar campaña' }),
            { fluidHeight: width <= 768 },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'camp.feb.enlace',
            mock.page.locator('.camp a'),
            app.page.getByRole('link', { name: 'Crear en Estrategia' }),
            { fluidHeight: width <= 768 },
          )),
        );
        if (width <= 768) {
          for (const [elName, loc] of [
            ['camp.feb.generar', app.page.getByRole('button', { name: 'Generar campaña' })],
            ['camp.feb.enlace', app.page.getByRole('link', { name: 'Crear en Estrategia' })],
          ] as const) {
            const box = await loc.boundingBox();
            if (!box || box.height < 44) {
              diffs.push({
                element: elName,
                property: 'minHeight',
                expected: '>= 44px',
                actual: `${box?.height?.toFixed(1) ?? 'null'}px`,
              });
            }
          }
        }

        // Volver a enero (por revisar) para captura
        await mock.page.locator('#prev').click();
        await app.page.getByRole('button', { name: 'Anterior' }).click({ timeout: 2000 });

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'mes-y-campana', width);
        await mock.close();
        await app.close();
      }
    });

    test('calendario (4 vistas y leyenda)', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];

        // Vista Mes + leyenda
        diffs.push(
          ...(await compareOrderedList(
            'cal.mes.dias',
            mock.page.locator('.dow span'),
            app.page.locator('.rbc-header'),
            { fluidWidth: true },
          )),
        );
        diffs.push(
          ...(await compareOrderedList(
            'cal.leyenda',
            mock.page.locator('#legend > span'),
            app.page.getByLabel('Leyenda del calendario').locator('> span'),
            { fluidWidth: true },
          )),
        );

        // Mes: número de día a la izquierda sin cero
        const mockFirstCell = mock.page.locator('.day:not(.off)').first();
        const mockFirstNum = mockFirstCell.locator('.n');
        const appFirstCell = app.page.locator('.rbc-month-view .rbc-date-cell:not(.rbc-off-range)').first();
        const appFirstNum = appFirstCell.locator('button, a').first();
        const mockNumText = ((await mockFirstNum.innerText()) || '').trim();
        const appNumText = ((await appFirstNum.innerText()) || '').trim();
        if (appNumText !== mockNumText) {
          diffs.push({ element: 'cal.mes.dia-numero', property: 'text', expected: mockNumText, actual: appNumText });
        }
        const [mockCellBox, mockNumBox, appCellBox, appNumBox] = await Promise.all([
          mockFirstCell.boundingBox(),
          mockFirstNum.boundingBox(),
          appFirstCell.boundingBox(),
          appFirstNum.boundingBox(),
        ]);
        if (mockCellBox && mockNumBox && appCellBox && appNumBox) {
          const mockOffset = mockNumBox.x - mockCellBox.x;
          const appOffset = appNumBox.x - appCellBox.x;
          if (appOffset > mockOffset + 6 || appNumBox.x + appNumBox.width / 2 > appCellBox.x + appCellBox.width / 2) {
            diffs.push({
              element: 'cal.mes.dia-numero',
              property: 'left-align',
              expected: `offset <= ${(mockOffset + 6).toFixed(1)}`,
              actual: `offset=${appOffset.toFixed(1)}`,
            });
          }
        }

        // AD-19 (2026-12-28): las reglas de fichas del mes (4:5 sin borde, glifo debajo,
        // pie según ancho) se verifican en e2e/planner-responsive-rules.spec.ts.
        const appTile = app.page.getByTestId('mosaic-tile-2');
        const appPhoto = appTile.locator('img');
        await expect(appPhoto).toBeVisible({ timeout: 4000 });
        await expect(appPhoto).not.toHaveClass(/sl-img-loading/, { timeout: 4000 });

        // Vista Semana
        await mock.page.locator('#views button', { hasText: 'Semana' }).click();
        await app.page.getByRole('button', { name: 'Semana', exact: true }).click({ timeout: 2000 });
        diffs.push(
          ...(await compareMonthBarTitle(
            width,
            'cal.semana.titular',
            mock.page.locator('#label'),
            app.page.getByRole('heading', { level: 2, name: '14 dic – 20 dic' }),
          )),
        );

        const mockWeekHeaders = mock.page.locator('.tg .cd');
        const appWeekHeaders = app.page.locator('.sl-calendar-wrap .rbc-time-header-content .rbc-header');
        const [mockWhCount, appWhCount] = await Promise.all([mockWeekHeaders.count(), appWeekHeaders.count()]);
        if (mockWhCount !== appWhCount) {
          diffs.push({ element: 'cal.semana.cabeceras', property: 'count', expected: String(mockWhCount), actual: String(appWhCount) });
        } else {
          for (let i = 0; i < mockWhCount; i++) {
            const expText = (await mockWeekHeaders.nth(i).innerText()).replace(/\s+/g, ' ').trim();
            const actText = (await appWeekHeaders.nth(i).innerText()).replace(/\s+/g, ' ').trim();
            if (expText !== actText) {
              diffs.push({ element: `cal.semana.cabeceras[${i}]`, property: 'text', expected: expText, actual: actText });
            }
          }
          const headerBoxes = await readBoxes(appWeekHeaders);
          checkNoHorizontalOverlap('cal.semana.cabeceras', headerBoxes, diffs);
          for (let i = 0; i < headerBoxes.length; i++) {
            if (headerBoxes[i].width < 85) {
              diffs.push({
                element: `cal.semana.cabeceras[${i}]`,
                property: 'width',
                expected: '>= 85',
                actual: headerBoxes[i].width.toFixed(1),
              });
            }
            const clipped = await appWeekHeaders.nth(i).evaluate(el => el.scrollWidth > el.clientWidth + 1);
            if (clipped) {
              diffs.push({
                element: `cal.semana.cabeceras[${i}]`,
                property: 'scrollWidth',
                expected: 'scrollWidth <= clientWidth',
                actual: 'clipped',
              });
            }
          }
        }

        const mockWeekHours = mock.page.locator('.tg .hh');
        const appWeekHours = app.page.locator('.sl-calendar-wrap .rbc-time-gutter .rbc-label');
        const [mockHrCount, appHrCount] = await Promise.all([mockWeekHours.count(), appWeekHours.count()]);
        if (mockHrCount !== appHrCount) {
          diffs.push({ element: 'cal.semana.franja', property: 'count', expected: String(mockHrCount), actual: String(appHrCount) });
        }
        if (appHrCount > 0) {
          const firstHr = (await appWeekHours.first().innerText()).trim();
          const lastHr = (await appWeekHours.last().innerText()).trim();
          if (!/^0?9:00$/.test(firstHr)) {
            diffs.push({ element: 'cal.semana.franja.inicio', property: 'text', expected: '9:00', actual: firstHr });
          }
          if (!/^22:00$/.test(lastHr)) {
            diffs.push({ element: 'cal.semana.franja.fin', property: 'text', expected: '22:00', actual: lastHr });
          }
        }

        // Contenido de pieza en Semana (post 10, mié 16 19:00)
        const mockWeekEv = mock.page.locator('.tg .ev[data-p="9"]');
        const appWeekEv = app.page.locator('.sl-calendar-wrap .rbc-event').filter({ hasText: 'Guía corta para ver orangutanes' });
        await expect(appWeekEv).toBeVisible({ timeout: 2000 });
        const appWeekEvText = ((await appWeekEv.innerText()) || '').replace(/\s+/g, ' ').trim();
        if (/\d{1,2}:\d{2}\s*[–-]\s*\d{1,2}:\d{2}/.test(appWeekEvText)) {
          diffs.push({ element: 'cal.semana.pieza', property: 'no-time-range', expected: 'sin «19:00 – 19:00»', actual: appWeekEvText });
        }
        const appWeekEvBox = await appWeekEv.boundingBox();
        const appWeekThumb = appWeekEv.locator('img');
        const appWeekGlyph = appWeekEv.locator('.sl-status-glyph');
        const appWeekTitle = appWeekEv.locator('.sl-event-title');
        if (!(await appWeekThumb.isVisible())) {
          diffs.push({ element: 'cal.semana.pieza.miniatura', property: 'visible', expected: 'visible', actual: 'hidden' });
        } else {
          const mockThumbBox = await mockWeekEv.locator('.th').boundingBox();
          const appThumbBox = await appWeekThumb.boundingBox();
          if (mockThumbBox && appThumbBox && (Math.abs(appThumbBox.width - mockThumbBox.width) > 2 || Math.abs(appThumbBox.height - mockThumbBox.height) > 2)) {
            diffs.push({
              element: 'cal.semana.pieza.miniatura',
              property: 'size',
              expected: `${mockThumbBox.width.toFixed(0)}x${mockThumbBox.height.toFixed(0)}`,
              actual: `${appThumbBox.width.toFixed(0)}x${appThumbBox.height.toFixed(0)}`,
            });
          }
        }
        if (!(await appWeekGlyph.isVisible())) {
          diffs.push({ element: 'cal.semana.pieza.glifo', property: 'visible', expected: 'visible', actual: 'hidden' });
        }
        pushIfOutside('cal.semana.pieza.texto-dentro', await appWeekTitle.boundingBox(), appWeekEvBox, diffs);
        diffs.push(...(await assertNoOverflow(app.page, 'cal.semana')));

        // Vista Día (mar 15 y mié 16 con pieza)
        await mock.page.locator('#views button', { hasText: 'Día' }).click();
        await app.page.getByRole('button', { name: 'Día', exact: true }).click({ timeout: 2000 });
        diffs.push(
          ...(await compareMonthBarTitle(
            width,
            'cal.dia.titular',
            mock.page.locator('#label'),
            app.page.getByRole('heading', { level: 2, name: /Mar 15 dic/i }),
          )),
        );
        const appDayHrCount = await app.page.locator('.sl-calendar-wrap .rbc-time-gutter .rbc-label').count();
        if (mockHrCount !== appDayHrCount) {
          diffs.push({ element: 'cal.dia.franja', property: 'count', expected: String(mockHrCount), actual: String(appDayHrCount) });
        }

        await mock.page.locator('#next').click();
        await app.page.getByRole('button', { name: 'Siguiente' }).click({ timeout: 2000 });
        const mockDayHeaderText = (await mock.page.locator('.tg .cd').first().innerText()).replace(/\s+/g, ' ').trim();
        const appDayHeaderLoc = app.page.locator('.sl-calendar-wrap .rbc-time-header-content .rbc-header').first();
        if (await appDayHeaderLoc.count()) {
          const actDayHeader = (await appDayHeaderLoc.innerText()).replace(/\s+/g, ' ').trim();
          if (actDayHeader !== mockDayHeaderText) {
            diffs.push({ element: 'cal.dia.cabecera', property: 'text', expected: mockDayHeaderText, actual: actDayHeader });
          }
        }
        const appDayEv = app.page.locator('.sl-calendar-wrap .rbc-event').filter({ hasText: 'Guía corta para ver orangutanes' });
        await expect(appDayEv).toBeVisible({ timeout: 2000 });
        const appDayEvText = ((await appDayEv.innerText()) || '').replace(/\s+/g, ' ').trim();
        if (/\d{1,2}:\d{2}\s*[–-]\s*\d{1,2}:\d{2}/.test(appDayEvText)) {
          diffs.push({ element: 'cal.dia.pieza', property: 'no-time-range', expected: 'sin «19:00 – 19:00»', actual: appDayEvText });
        }
        if (!(await appDayEv.locator('img').isVisible())) {
          diffs.push({ element: 'cal.dia.pieza.miniatura', property: 'visible', expected: 'visible', actual: 'hidden' });
        }
        if (!(await appDayEv.locator('.sl-status-glyph').isVisible())) {
          diffs.push({ element: 'cal.dia.pieza.glifo', property: 'visible', expected: 'visible', actual: 'hidden' });
        }
        pushIfOutside('cal.dia.pieza.texto-dentro', await appDayEv.locator('.sl-event-title').boundingBox(), await appDayEv.boundingBox(), diffs);
        await mock.page.locator('#prev').click();
        await app.page.getByRole('button', { name: 'Anterior' }).click({ timeout: 2000 });

        // Vista Agenda
        await mock.page.locator('#views button', { hasText: 'Agenda' }).click();
        await app.page.getByRole('button', { name: 'Agenda', exact: true }).click({ timeout: 2000 });
        diffs.push(
          ...(await compareMonthBarTitle(
            width,
            'cal.agenda.titular',
            mock.page.locator('#label'),
            app.page.getByRole('heading', { level: 2, name: '15 dic – 13 ene' }),
          )),
        );

        const mockAgRows = mock.page.locator('.ag-row');
        const appAgRows = app.page.locator('.sl-calendar-wrap .rbc-agenda-table tbody tr');
        const [mockAgCount, appAgCount] = await Promise.all([mockAgRows.count(), appAgRows.count()]);
        if (mockAgCount !== appAgCount) {
          diffs.push({ element: 'cal.agenda.filas', property: 'count', expected: String(mockAgCount), actual: String(appAgCount) });
        }
        if (appAgCount > 0) {
          const mockFirstAg = mockAgRows.first();
          const appFirstAg = appAgRows.first();
          const expAgDate = (await mockFirstAg.locator('time').first().innerText()).replace(/\s+/g, ' ').trim();
          const appAgDateCell = appFirstAg.locator('.rbc-agenda-date-cell');
          const actAgDate = ((await appAgDateCell.innerText()) || '').replace(/\s+/g, ' ').trim();
          if (actAgDate !== expAgDate) {
            diffs.push({ element: 'cal.agenda.fecha', property: 'text', expected: expAgDate, actual: actAgDate });
          }
          if (!(await appFirstAg.locator('img').isVisible())) {
            diffs.push({ element: 'cal.agenda.miniatura', property: 'visible', expected: 'visible', actual: 'hidden' });
          }
          if (!((await appFirstAg.innerText()) || '').includes('Guía corta para ver orangutanes')) {
            diffs.push({ element: 'cal.agenda.texto', property: 'text', expected: 'Guía corta para ver orangutanes...', actual: (await appFirstAg.innerText()) || '' });
          }
          const appAgChip = appFirstAg.locator('.sl-status-chip');
          if ((await appAgChip.count()) === 0) {
            diffs.push({ element: 'cal.agenda.chip', property: 'exists', expected: 'chip de estado «Programada»', actual: 'missing' });
          } else {
            diffs.push(
              ...(await comparePair(
                'cal.agenda.chip',
                mockFirstAg.locator('.chip'),
                appAgChip,
                { fluidWidth: true, fluidHeight: true },
              )),
            );
          }
          const agClipped = await app.page.evaluate(() => {
            const view = document.querySelector('.sl-calendar-wrap .rbc-agenda-view') as HTMLElement | null;
            const table = document.querySelector('.sl-calendar-wrap .rbc-agenda-table') as HTMLElement | null;
            return Boolean(
              (view && view.scrollWidth > view.clientWidth + 1) ||
              (table && table.scrollWidth > table.clientWidth + 1),
            );
          });
          if (agClipped) {
            diffs.push({ element: 'cal.agenda.recorte', property: 'scrollWidth', expected: 'scrollWidth <= clientWidth', actual: 'clipped' });
          }
        }
        diffs.push(...(await assertNoOverflow(app.page, 'cal.agenda')));

        // Volver a Mes para la captura
        await mock.page.locator('#views button', { hasText: 'Mes' }).click();
        await app.page.getByRole('button', { name: 'Mes', exact: true }).click({ timeout: 2000 });

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'calendario', width);
        await mock.close();
        await app.close();
      }
    });

    test('propuesta semanal (cerrada y con pieza abierta)', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      const appNoClock = await openApp(browser, width, {}, { clock: false });
      try {
        const diffs: Mismatch[] = [];

        diffs.push(
          ...(await comparePair(
            'prop.titulo',
            mock.page.locator('#pt'),
            app.page.getByRole('heading', { level: 2, name: /Tengo 4 piezas para la semana del 21 dic/i }),
            { fluidWidth: true, fluidHeight: true },
          )),
        );
        diffs.push(
          ...(await comparePairTouch(
              width,
            'prop.rechazar',
            mock.page.locator('#rej'),
            app.page.getByRole('button', { name: 'Rechazar propuesta' }),
          )),
        );
        diffs.push(
          ...(await comparePairTouch(
              width,
            'prop.aprobar',
            mock.page.locator('#app'),
            app.page.getByRole('button', { name: 'Aprobar semana' }),
          )),
        );

        // Formatos en las tarjetas (datos con post_type real: post, reel, story, carousel)
        diffs.push(
          ...(await compareOrderedList(
            'prop.formatos',
            mock.page.locator('.pd[data-slot] .f'),
            app.page.locator('.wpp-day-box--slot .wpp-badge'),
            { fluidWidth: true, fluidHeight: true },
          )),
        );

        // Abrir primera pieza de la propuesta
        await mock.page.locator('.pd[data-slot]').first().click();
        await app.page.getByRole('button', { name: /lun 21/i }).click({ timeout: 2000 });
        await appNoClock.page.getByRole('button', { name: /lun 21/i }).click({ timeout: 2000 });

        diffs.push(
          ...(await comparePairTouch(
              width,
            'prop.abierta.cambiar-imagen',
            mock.page.locator('.pdet button', { hasText: 'Cambiar imagen' }),
            app.page.getByRole('button', { name: 'Cambiar imagen' }),
          )),
        );
        diffs.push(
          ...(await comparePairTouch(
              width,
            'prop.abierta.guardar-hora',
            mock.page.locator('.pdet button', { hasText: 'Guardar hora' }),
            app.page.getByRole('button', { name: 'Guardar hora' }),
          )),
        );
        diffs.push(
          ...(await comparePairTouch(
              width,
            'prop.abierta.omitir',
            mock.page.locator('.pdet button', { hasText: 'Omitir pieza' }),
            app.page.getByRole('button', { name: 'Omitir pieza' }),
          )),
        );

        // Sin línea de metadatos sobre el texto (3.5)
        if ((await app.page.locator('.wpp-detail-meta').count()) > 0) {
          diffs.push({ element: 'prop.abierta.metadatos', property: 'count', expected: '0', actual: String(await app.page.locator('.wpp-detail-meta').count()) });
        }

        // Hora de Madrid bajo la fecha (sin page.clock, que falsea la segunda zona)
        const appZoneHint = appNoClock.page.getByText(/Hora de (Kuala Lumpur|Kuching)/);
        diffs.push(
          ...(await comparePair(
            'prop.abierta.hora-madrid',
            mock.page.locator('.pdet .hint'),
            appZoneHint,
            { fluidWidth: true, fluidHeight: true },
          )),
        );
        const [dtBox, hintBox] = await Promise.all([
          appNoClock.page.getByLabel('Fecha y hora').boundingBox(),
          appZoneHint.boundingBox(),
        ]);
        if (dtBox && hintBox && hintBox.y < dtBox.y + dtBox.height - 2) {
          diffs.push({
            element: 'prop.abierta.hora-madrid',
            property: 'position',
            expected: `y >= ${(dtBox.y + dtBox.height).toFixed(1)}`,
            actual: hintBox.y.toFixed(1),
          });
        }

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'propuesta-semanal', width);
        await mock.close();
        await app.close();
        await appNoClock.close();
      }
    });

    test('detalle (por estado, eliminar y cambiar fecha)', async ({ browser }) => {
      test.setTimeout(60000);
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];
        const mockDet = mock.page.locator('#det');
        const appDet = app.page.getByRole('dialog');

        // 1. Estado proposal (día 21 -> mock id 16, app id 17)
        await mock.page.locator('[data-p="16"]').first().click();
        await app.page.getByTestId('mosaic-tile-17').click({ timeout: 2000 });
        diffs.push(
          ...(await comparePairTouch(
              width,
            'det.proposal.ver-propuesta',
            mockDet.getByRole('button', { name: 'Ver en la propuesta' }),
            appDet.getByRole('button', { name: 'Ver en la propuesta' }),
          )),
        );
        await mockDet.getByRole('button', { name: 'Cerrar' }).click();
        await appDet.getByRole('button', { name: /Cerrar|Close/i }).click({ timeout: 2000 });

        // 2. Estado draft (día 30 -> mock id 20, app id 21)
        await mock.page.locator('[data-p="20"]').first().click();
        await app.page.getByTestId('mosaic-tile-21').click({ timeout: 2000 });
        diffs.push(
          ...(await comparePairTouch(
              width,
            'det.draft.programar',
            mockDet.getByRole('button', { name: 'Programar pieza' }),
            appDet.getByRole('button', { name: 'Programar pieza' }),
          )),
        );
        await mockDet.getByRole('button', { name: 'Cerrar' }).click();
        await appDet.getByRole('button', { name: /Cerrar|Close/i }).click({ timeout: 2000 });

        // 3. Estado failed (día 11 -> mock id 6, app id 7)
        await mock.page.locator('[data-p="6"]').first().click();
        await app.page.getByTestId('mosaic-tile-7').click({ timeout: 2000 });
        diffs.push(
          ...(await comparePairTouch(
              width,
            'det.failed.reintentar',
            mockDet.getByRole('button', { name: 'Reintentar publicación' }),
            appDet.getByRole('button', { name: 'Reintentar publicación' }),
          )),
        );
        await mockDet.getByRole('button', { name: 'Cerrar' }).click();
        await appDet.getByRole('button', { name: /Cerrar|Close/i }).click({ timeout: 2000 });

        // Publicada: rendimiento (día 2 -> mock id 0, app id 1; < 768px desde Piezas)
        if (width >= 768) {
          await mock.page.locator('[data-p="0"]').first().click();
          await app.page.getByTestId('mosaic-tile-1').click({ timeout: 2000 });
          await expect(mockDet.getByRole('heading', { name: 'Rendimiento' })).toBeVisible();
          await expect(appDet.getByRole('heading', { name: 'Rendimiento' })).toBeVisible();
          diffs.push(
            ...(await comparePair(
              'det.published.rendimiento',
              mockDet.getByRole('heading', { name: 'Rendimiento' }),
              appDet.getByRole('heading', { name: 'Rendimiento' }),
              { fluidWidth: true },
            )),
          );
          diffs.push(
            ...(await comparePair(
              'det.published.casilla',
              mockDet.locator('.pm span').first(),
              appDet.locator('.pdm-story-metric').first(),
              { checkText: false, fluidWidth: true, fluidHeight: true },
            )),
          );
          await mockDet.getByRole('button', { name: 'Cerrar' }).click();
          await appDet.getByRole('button', { name: /Cerrar|Close/i }).click({ timeout: 2000 });
        }

        // 4. Estado publish_uncertain (día 14 -> mock id 8, app id 9)
        if (width < 768) {
          // En < 768px el boceto oculta la segunda ficha de un día en la vista de mes
          await setMockupState(mock.page, { tab: 'list' });
          await mock.page.locator('#pieces [data-p="8"]').click();
          await app.page.getByRole('tab', { name: 'Piezas' }).click({ timeout: 2000 });
          await app.page.locator('button:has-text("La laksa que Bourdain")').first().click({ timeout: 2000 });
        } else {
          await mock.page.locator('[data-p="8"]').first().click();
          await app.page.getByTestId('mosaic-line-9').click({ timeout: 2000 });
        }
        diffs.push(
          ...(await comparePairTouch(
              width,
            'det.uncertain.se-publico',
            mockDet.getByRole('button', { name: 'Se publicó', exact: true }),
            appDet.getByRole('button', { name: 'Se publicó', exact: true }),
          )),
        );
        diffs.push(
          ...(await comparePairTouch(
              width,
            'det.uncertain.no-se-publico',
            mockDet.getByRole('button', { name: 'No se publicó', exact: true }),
            appDet.getByRole('button', { name: 'No se publicó', exact: true }),
          )),
        );

        // Paso eliminar
        await mockDet.getByRole('button', { name: 'Eliminar' }).click();
        await appDet.getByRole('button', { name: 'Eliminar' }).click({ timeout: 2000 });
        diffs.push(
          ...(await comparePairTouch(width, 'det.del.conservar', mockDet.getByRole('button', { name: 'Conservar' }), appDet.getByRole('button', { name: 'Conservar' }))),
        );
        diffs.push(
          ...(await comparePairTouch(width, 'det.del.confirmar', mockDet.getByRole('button', { name: 'Eliminar pieza' }), appDet.getByRole('button', { name: 'Eliminar pieza' }))),
        );
        await mockDet.getByRole('button', { name: 'Conservar' }).click();
        await appDet.getByRole('button', { name: 'Conservar' }).click({ timeout: 2000 });

        // 5. Estado scheduled + paso cambiar fecha (día 16 -> mock id 9, app id 10)
        await mockDet.getByRole('button', { name: 'Cerrar' }).click();
        await appDet.getByRole('button', { name: /Cerrar|Close/i }).click({ timeout: 2000 });
        if (width < 768) {
          await setMockupState(mock.page, { tab: 'cal' });
          await app.page.getByRole('tab', { name: 'Calendario' }).click({ timeout: 2000 });
        }
        await mock.page.locator('[data-p="9"]').first().click();
        await app.page.getByTestId('mosaic-tile-10').click({ timeout: 2000 });
        await mockDet.getByRole('button', { name: 'Cambiar fecha' }).click();
        await appDet.getByRole('button', { name: 'Cambiar fecha' }).click({ timeout: 2000 });
        diffs.push(
          ...(await comparePairTouch(width, 'det.fecha.programar', mockDet.getByRole('button', { name: 'Programar pieza' }), appDet.getByRole('button', { name: 'Programar pieza' }))),
        );

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'detalle-pieza', width);
        await mock.close();
        await app.close();
      }
    });

    test('editor', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];

        await mock.page.locator('[data-p="9"]').first().click();
        await mock.page.locator('#det [data-edit]').click();
        await app.page.getByTestId('mosaic-tile-10').click({ timeout: 2000 });
        await app.page.getByRole('button', { name: 'Editar pieza' }).click({ timeout: 2000 });

        const mockEd = mock.page.locator('#ed');
        const appEd = app.page.getByRole('dialog', { name: 'Editar pieza' });

        const edOpts: CompareOptions = width === 375
          ? { fluidWidth: true, fluidHeight: true }
          : width === 768
            ? { fluidHeight: true }
            : {};
        diffs.push(...(await comparePair('ed.titulo', mockEd.locator('#edt'), appEd.getByRole('heading', { name: 'Editar pieza' }))));
        diffs.push(...(await comparePair('ed.cancelar', mockEd.getByRole('button', { name: 'Cancelar' }), appEd.getByRole('button', { name: 'Cancelar' }), edOpts)));
        diffs.push(...(await comparePair('ed.guardar', mockEd.getByRole('button', { name: 'Guardar cambios' }), appEd.getByRole('button', { name: 'Guardar cambios' }), edOpts)));
        if (width <= 768) {
          for (const btnName of ['Cancelar', 'Guardar cambios']) {
            const box = await appEd.getByRole('button', { name: btnName }).boundingBox();
            if (!box || box.height < 44) {
              diffs.push({
                element: `ed.${btnName}`,
                property: 'minHeight',
                expected: '>= 44px',
                actual: `${box?.height?.toFixed(1) ?? 'null'}px`,
              });
            }
          }
        }

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'editor-pieza', width);
        await mock.close();
        await app.close();
      }
    });

    test('Feed', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];

        await setMockupState(mock.page, { tab: 'feed' });
        await app.page.getByRole('tab', { name: 'Feed' }).click({ timeout: 2000 });

        diffs.push(
          ...(await comparePair(
            'feed.cuenta',
            mock.page.locator('#tab-feed h2').first(),
            app.page.getByRole('heading', { level: 2, name: '@casa.kuching' }),
            { fluidWidth: true },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'feed.contador',
            mock.page.locator('#feed-n'),
            app.page.getByText(/Así quedará tu perfil cuando salgan/),
            { fluidWidth: true },
          )),
        );
        const pinnedNote = app.page.getByText(/Si has fijado publicaciones en Instagram, allí se verán primero/);
        if (width < 768) {
          // En móvil el boceto oculta el aviso: la app también debe ocultarlo.
          await expect(mock.page.locator('.feed-s p')).toBeHidden();
          await expect(pinnedNote).toBeHidden();
        } else {
          diffs.push(
            ...(await comparePair('feed.aviso-fijadas', mock.page.locator('.feed-s p'), pinnedNote, {
              fluidWidth: true,
              fluidHeight: true,
            })),
          );
        }

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'feed', width);
        await mock.close();
        await app.close();
      }
    });

    test('Stories (7 estados, vídeo, cambio de texto y Otras secuencias)', async ({ browser }) => {
      test.setTimeout(60000);
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];

        await setMockupState(mock.page, { tab: 'stories', st: 'prep' });
        await app.page.getByRole('tab', { name: 'Stories' }).click({ timeout: 2000 });

        const states: Array<{ st: StoryState; heading: RegExp }> = [
          { st: 'prep', heading: /Me falta 1 foto para la secuencia de hoy/i },
          { st: 'notg', heading: /Me falta 1 foto para la secuencia de hoy/i },
          { st: 'sched', heading: /La secuencia sale hoy a las 18:00/i },
          { st: 'part', heading: /Han salido 2 de 4 Stories/i },
          { st: 'unc', heading: /¿Ha salido la tercera Story\?/i },
          { st: 'sent', heading: /Tienes 4 Stories en Telegram/i },
          { st: 'none', heading: /Todavía no hay ninguna secuencia/i },
        ];

        for (const { st, heading } of states) {
          await setMockupState(mock.page, { st });
          app.api.setStoryState(st);
          await app.page.reload();
          await app.page.getByRole('tab', { name: 'Stories' }).click({ timeout: 2000 });
          diffs.push(
            ...(await comparePair(
              `stories.${st}.titular`,
              mock.page.locator('.seq h2'),
              app.page.getByRole('heading', { level: 2, name: heading }),
              { fluidWidth: true, fluidHeight: true },
            )),
          );
        }

        // Volver a prep con vídeo y texto en edición + Otras secuencias para captura
        await setMockupState(mock.page, { st: 'prep', video: true });
        app.api.setStoryState('prep', true);
        await app.page.reload();
        await app.page.getByRole('tab', { name: 'Stories' }).click({ timeout: 2000 });
        diffs.push(
          ...(await comparePair(
            'stories.video.aviso',
            mock.page.locator('.guide small').first(),
            app.page.getByText('El texto no se pinta en los vídeos. Añádelo tú si los recibes en el móvil.'),
            { fluidWidth: true, fluidHeight: true },
          )),
        );
        diffs.push(
          ...(await comparePairTouch(
            width,
            'stories.otras',
            mock.page.locator('.otras summary'),
            app.page.getByText('Otras secuencias (3)'),
            { fluidWidth: true },
          )),
        );

        await setMockupState(mock.page, { st: 'prep', video: false });
        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'stories', width);
        await mock.close();
        await app.close();
      }
    });

    test('Piezas', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];

        await setMockupState(mock.page, { tab: 'list' });
        await app.page.getByRole('tab', { name: 'Piezas' }).click({ timeout: 2000 });

        diffs.push(
          ...(await comparePair(
            'piezas.contador',
            mock.page.locator('#count'),
            app.page.getByText('24 piezas'),
            { fluidWidth: true },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'piezas.primera',
            mock.page.locator('#pieces .pc').first(),
            app.page.locator('button.sl-post-card').first(),
            { fluidWidth: true, fluidHeight: true },
          )),
        );

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'piezas', width);
        await mock.close();
        await app.close();
      }
    });

    test('detalle de una secuencia', async ({ browser }) => {
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];

        await mock.page.locator('[data-p="5"]').first().click();
        await app.page.getByTestId('mosaic-tile-6').click({ timeout: 2000 });

        const mockDet = mock.page.locator('#det');
        const appDet = app.page.getByRole('dialog');

        diffs.push(
          ...(await compareOrderedList(
            'det-seq.pantallas',
            mockDet.locator('.sqm li'),
            appDet.locator('ul li'),
            { fluidWidth: true, fluidHeight: true },
          )),
        );
        diffs.push(
          ...(await comparePairTouch(
              width,
            'det-seq.accion',
            mockDet.getByRole('button', { name: 'Ver en Stories' }),
            appDet.getByRole('button', { name: 'Ver en Stories' }),
          )),
        );

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'detalle-secuencia', width);
        await mock.close();
        await app.close();
      }
    });

    test('selector de Drive (5 estados)', async ({ browser }) => {
      test.setTimeout(60000);
      const mock = await openMockup(browser, width);
      const app = await openApp(browser, width);
      try {
        const diffs: Mismatch[] = [];

        await setMockupState(mock.page, { tab: 'stories', st: 'prep', drv: 'ok' });
        await app.page.getByRole('tab', { name: 'Stories' }).click({ timeout: 2000 });

        const drvStates: DriveState[] = ['ok', 'load', 'empty', 'off', 'err'];
        for (const drv of drvStates) {
          await setMockupState(mock.page, { drv });
          await mock.page.locator('[data-pick="2"]').click();
          app.api.setDriveState(drv);
          await app.page.getByRole('button', { name: 'Elegir de Drive' }).first().click({ timeout: 2000 });

          const mockDrv = mock.page.locator('#drv');
          const appDrv = app.page.getByRole('dialog', { name: /Foto o vídeo de la Story/i });
          diffs.push(
            ...(await comparePair(
              `drv.${drv}.titulo`,
              mockDrv.locator('#drt'),
              appDrv.getByRole('heading', { level: 2 }),
              { fluidWidth: true },
            )),
          );
          await mockDrv.getByRole('button', { name: 'Cerrar' }).click();
          await appDrv.getByRole('button', { name: 'Cerrar' }).click({ timeout: 2000 });
          app.api.releasePending();
        }

        // Volver a estado ok abierto para la captura
        await setMockupState(mock.page, { drv: 'ok' });
        await mock.page.locator('[data-pick="2"]').click();
        app.api.setDriveState('ok');
        await app.page.getByRole('button', { name: 'Elegir de Drive' }).first().click({ timeout: 2000 });

        expectNoMismatches(diffs);
      } finally {
        await saveSideBySide(browser, mock.page, app.page, 'selector-drive', width);
        await mock.close();
        await app.close();
      }
    });

    test('cargando, con error y vacío en las cuatro pestañas', async ({ browser }) => {
      test.setTimeout(60000);
      const mock = await openMockup(browser, width, { reducedMotion: 'reduce' });
      const app = await openApp(browser, width, { netState: 'ok' }, { reducedMotion: 'reduce' });
      const diffs: Mismatch[] = [];
      try {
        // 1. Comprobar animación de carga con prefers-reduced-motion desactivado
        const mockAnim = await openMockup(browser, width, { reducedMotion: 'no-preference' });
        const appAnim = await openApp(browser, width, { netState: 'load' }, { reducedMotion: 'no-preference' });
        try {
          await setMockupState(mockAnim.page, { tab: 'feed', net: 'load' });
          await appAnim.page.getByRole('tab', { name: 'Feed' }).click({ timeout: 2000 });

          const mockSkp = await readMetrics(mockAnim.page.locator('#fgrid .skp').first());
          const appSkp = await readMetrics(appAnim.page.locator('[data-testid="photo-placeholder"]').first());
          if (appSkp.animationName !== mockSkp.animationName || appSkp.animationDuration !== '1.6s') {
            diffs.push({
              element: 'load.animacion',
              property: 'animation',
              expected: `${mockSkp.animationName} 1.6s`,
              actual: `${appSkp.animationName} ${appSkp.animationDuration}`,
            });
          }
        } finally {
          await mockAnim.close();
          await appAnim.close();
        }

        // 2. Medir colores y textos con reducedMotion: 'reduce' en las 4 pestañas (carga, error y vacío)
        // 2a. Carga (colores parados) en Feed
        await setMockupState(mock.page, { tab: 'feed', net: 'load' });
        app.api.setNetState('load');
        await app.page.reload();
        await app.page.getByRole('tab', { name: 'Feed' }).click({ timeout: 2000 });
        diffs.push(
          ...(await comparePair(
            'net.load.feed.texto',
            mock.page.locator('#feed-n .ld'),
            app.page.getByRole('status').filter({ hasText: 'Cargando tu perfil' }),
            { fluidWidth: true },
          )),
        );
        diffs.push(
          ...(await comparePair(
            'net.load.feed.hueco',
            mock.page.locator('#fgrid .skp').first(),
            app.page.locator('[data-testid="photo-placeholder"]').first(),
            { checkText: false, fluidWidth: true, fluidHeight: true },
          )),
        );
        app.api.releasePending();

        // 2b. Error en las 4 pestañas
        const tabs: Array<{ tab: 'cal' | 'feed' | 'stories' | 'list'; label: string; errText: string; emptyText: string }> = [
          { tab: 'cal', label: 'Calendario', errText: 'No se han cargado tus publicaciones', emptyText: 'No hay piezas en estas fechas. Crea una con «Nueva pieza».' },
          { tab: 'feed', label: 'Feed', errText: 'No se ha cargado tu perfil', emptyText: 'Aquí verás tu perfil' },
          { tab: 'stories', label: 'Stories', errText: 'No se han cargado tus Stories', emptyText: 'Todavía no hay ninguna secuencia' },
          { tab: 'list', label: 'Piezas', errText: 'No se han cargado tus piezas', emptyText: 'Todavía no hay piezas' },
        ];

        for (const { tab, label, errText } of tabs) {
          await setMockupState(mock.page, { tab, net: 'err' });
          app.api.setNetState('err');
          await app.page.reload();
          await app.page.getByRole('tab', { name: label }).click({ timeout: 2000 });
          diffs.push(
            ...(await comparePair(
              `net.err.${tab}`,
              mock.page.locator('.note b', { hasText: errText }),
              app.page.getByText(errText),
              { fluidWidth: true, fluidHeight: true },
            )),
          );
        }

        // 2c. Vacío en las 4 pestañas
        for (const { tab, label, emptyText } of tabs) {
          await setMockupState(mock.page, { tab, net: 'empty', view: tab === 'cal' ? 'agenda' : 'month' });
          app.api.setNetState('empty');
          await app.page.reload();
          await app.page.getByRole('tab', { name: label }).click({ timeout: 2000 });
          if (tab === 'cal') {
            await app.page.getByRole('button', { name: 'Agenda', exact: true }).click({ timeout: 2000 });
          }
          diffs.push(
            ...(await comparePair(
              `net.empty.${tab}`,
              mock.page.getByText(emptyText).first(),
              app.page.getByText(emptyText).first(),
              { fluidWidth: true, fluidHeight: true },
            )),
          );
        }

        // Captura en estado cargando sobre Feed
        await setMockupState(mock.page, { tab: 'feed', net: 'load' });
        app.api.setNetState('load');
        await app.page.reload();
        await app.page.getByRole('tab', { name: 'Feed' }).click({ timeout: 2000 });

        expectNoMismatches(diffs);
      } finally {
        await setMockupState(mock.page, { tab: 'feed', net: 'load' });
        await saveSideBySide(browser, mock.page, app.page, 'estados-red', width);
        await mock.close();
        await app.close();
      }
    });

    test('dos zonas horarias (Semana, Día, Agenda y detalle)', async ({ browser }) => {
      test.setTimeout(60000);
      const diffs: Mismatch[] = [];

      // 1. Zonas distintas: cuenta en Asia/Kuala_Lumpur, navegador en Europe/Madrid
      const mockWeek = await openTwoHoursMockup(browser, width, 'week', 'mad');
      const appMad = await openApp(browser, width, {}, { timezoneId: 'Europe/Madrid', clock: 'proxy' });
      try {
        // Post 11 a las 02:00 KL (jue 17, 19:00 Madrid) para comprobar el cambio de día
        await appMad.page.route(url => url.pathname === '/api/posts', route => {
          if (route.request().method() !== 'GET') return route.fallback();
          return route.fulfill({
            json: BASE_POSTS.map(p =>
              p.id === 11 ? { ...p, scheduled_at: '2026-12-18T02:00:00+08:00' } : p,
            ),
          });
        });
        await appMad.page.goto('/planner');
        await appMad.page.getByRole('button', { name: 'Semana', exact: true }).waitFor({ state: 'visible' });
        // Semana: texto visible (ancho > 0) y segunda hora debajo, incluido cambio de día
        await appMad.page.getByRole('button', { name: 'Semana', exact: true }).click({ timeout: 2000 });
        const checkTimegridEvent = async (
          label: string,
          postTitle: string,
          expectedSubTokens: string[],
        ) => {
          const ev = appMad.page.locator('.sl-calendar-wrap .rbc-event').filter({ hasText: postTitle });
          if ((await ev.count()) === 0) {
            diffs.push({ element: label, property: 'exists', expected: `visible "${postTitle}"`, actual: 'missing' });
            return;
          }
          const titleLoc = ev.locator('.sl-event-title').first();
          const titleBox = await titleLoc.boundingBox();
          if (!titleBox || titleBox.width <= 0) {
            diffs.push({
              element: `${label}.texto`,
              property: 'width',
              expected: '> 0 (visible, no solo innerText)',
              actual: titleBox ? String(titleBox.width) : 'null',
            });
          }
          const evText = ((await ev.innerText()) || '').replace(/\s+/g, ' ').trim();
          for (const token of expectedSubTokens) {
            if (!evText.toLowerCase().includes(token.toLowerCase())) {
              diffs.push({ element: `${label}.segunda-hora`, property: 'text', expected: token, actual: evText });
            }
          }
          const subLoc = ev.locator('.sl-event-tz, .sl-event-secondary, .sub').first();
          if ((await subLoc.count()) === 0) {
            diffs.push({ element: `${label}.segunda-hora`, property: 'below', expected: 'elemento de segunda hora debajo del texto', actual: 'missing' });
          } else {
            const subBox = await subLoc.boundingBox();
            if (titleBox && subBox && subBox.y < titleBox.y + titleBox.height - 2) {
              diffs.push({
                element: `${label}.segunda-hora`,
                property: 'below',
                expected: `y >= ${(titleBox.y + titleBox.height - 2).toFixed(0)}`,
                actual: subBox.y.toFixed(0),
              });
            }
          }
        };

        await checkTimegridEvent('2z.semana.post10', 'Guía corta para ver orangutanes', ['12:00', 'Madrid']);
        await checkTimegridEvent('2z.semana.post11-cambio-dia', 'Cuenta atrás para el mercado navideño', ['19:00', 'Madrid', 'jue']);

        // Día (vie 18 dic: cambio de día en post 11)
        await appMad.page.getByRole('button', { name: 'Día', exact: true }).click({ timeout: 2000 });
        for (let i = 0; i < 3; i += 1) {
          await appMad.page.getByRole('button', { name: 'Siguiente' }).click({ timeout: 2000 });
        }
        await checkTimegridEvent('2z.dia.post11-cambio-dia', 'Cuenta atrás para el mercado navideño', ['19:00', 'Madrid', 'jue']);

        // Agenda frente a dos-horas-planner.html (sin cabecera «Fecha / Hora / Pieza», fecha en cada fila, lista completa)
        const mockAg = await openTwoHoursMockup(browser, width, 'agenda', 'mad');
        try {
          await appMad.page.getByRole('button', { name: 'Agenda', exact: true }).click({ timeout: 2000 });
          const headerVisible = await appMad.page.locator('.sl-calendar-wrap .rbc-agenda-table thead').evaluateAll(nodes =>
            nodes.some(n => {
              const el = n as HTMLElement;
              return getComputedStyle(el).display !== 'none' && el.getBoundingClientRect().height > 0;
            }),
          );
          if (headerVisible) {
            diffs.push({ element: '2z.agenda.cabecera', property: 'hidden', expected: 'sin cabecera Fecha / Hora / Pieza', actual: 'visible' });
          }

          const rows = appMad.page.locator('.sl-calendar-wrap .rbc-agenda-table tbody tr');
          const rowCount = await rows.count();
          for (let i = 0; i < rowCount; i += 1) {
            const row = rows.nth(i);
            const dateCell = row.locator('.rbc-agenda-date-cell');
            const dateText = (await dateCell.count()) === 0 ? '' : ((await dateCell.first().innerText()) || '').trim();
            if (!dateText) {
              diffs.push({ element: `2z.agenda.fila[${i}].fecha`, property: 'non-empty', expected: 'fecha visible en cada fila', actual: 'vacía' });
            }
            if (width === 375) {
              const hasLightBorder = await row.evaluate(el => {
                const cells = [el, ...Array.from(el.querySelectorAll('td'))] as HTMLElement[];
                return cells.some(c => {
                  const cs = getComputedStyle(c);
                  return ['borderTopColor', 'borderBottomColor'].some(prop => {
                    const widthProp = prop.replace('Color', 'Width') as 'borderTopWidth' | 'borderBottomWidth';
                    if (parseFloat(cs[widthProp]) === 0) return false;
                    const color = cs[prop as 'borderTopColor' | 'borderBottomColor'];
                    const m = color.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
                    if (!m) return false;
                    const [, r, g, b, a = '1'] = m;
                    return Number(a) > 0.3 && (Number(r) + Number(g) + Number(b)) / 3 > 150;
                  });
                });
              });
              if (hasLightBorder) {
                diffs.push({ element: `2z.agenda.fila[${i}].borde`, property: 'color', expected: 'sin bordes claros', actual: 'borde claro visible' });
              }
            }
          }

          // Lista completa hasta enero (post 23 «Receta de kolo mee», vie 8 ene) sin recorte por scroll interno
          const lastJanVisible = await appMad.page.locator('.sl-calendar-wrap .rbc-agenda-table tbody tr').filter({ hasText: 'Receta de kolo mee' }).count();
          if (lastJanVisible === 0) {
            diffs.push({ element: '2z.agenda.lista-completa', property: 'contains', expected: 'Receta de kolo mee (vie 8 ene)', actual: 'missing' });
          }
          const internalScrollClip = await appMad.page.evaluate(() => {
            const box = document.querySelector('.sl-calendar-wrap .rbc-agenda-content') as HTMLElement | null;
            return Boolean(box && box.scrollHeight > box.clientHeight + 2 && ['auto', 'scroll', 'hidden'].includes(getComputedStyle(box).overflowY));
          });
          if (internalScrollClip) {
            diffs.push({ element: '2z.agenda.lista-completa', property: 'no-internal-scroll', expected: 'sin corte por desplazamiento interno', actual: 'clipped' });
          }
          // Comprobar segunda hora debajo en la primera fila con Madrid
          const firstRow = rows.first();
          const mockFirstAgWhen = mockAg.page.locator('.ag .when').first();
          if ((await mockFirstAgWhen.count()) > 0 && rowCount > 0) {
            const firstRowText = ((await firstRow.innerText()) || '').replace(/\s+/g, ' ');
            if (!firstRowText.includes('Madrid')) {
              diffs.push({ element: '2z.agenda.segunda-hora', property: 'text', expected: 'Madrid', actual: firstRowText });
            }
          }
        } finally {
          await mockAg.close();
        }

        // Detalle con dos zonas: dos relojes (cuenta y navegador, hora y día)
        const mockDet = await openTwoHoursMockup(browser, width, 'detail', 'mad');
        try {
          await appMad.page.getByRole('button', { name: 'Mes', exact: true }).click({ timeout: 2000 });
          await appMad.page.getByTestId('mosaic-tile-10').click({ timeout: 2000 });
          const appDet = appMad.page.getByRole('dialog');
          const appClocks = appDet.locator('.pdm-clocks > div, [data-testid="detail-clocks"] > div, .clocks > div');
          const [mockClockCount, appClockCount] = await Promise.all([
            mockDet.page.locator('.clocks > div').count(),
            appClocks.count(),
          ]);
          if (appClockCount !== mockClockCount) {
            diffs.push({ element: '2z.detalle.relojes', property: 'count', expected: String(mockClockCount), actual: String(appClockCount) });
          } else {
            const detText = ((await appClocks.allInnerTexts()).join(' | ')).replace(/\s+/g, ' ');
            for (const token of ['19:00', '12:00', 'Kuala Lumpur', 'Madrid', 'mié 16 dic']) {
              if (!detText.toLowerCase().includes(token.toLowerCase())) {
                diffs.push({ element: '2z.detalle.relojes', property: 'text', expected: token, actual: detText });
              }
            }
          }
          await saveSideBySide(browser, mockDet.page, appMad.page, 'dos-horas-detalle', width);
        } finally {
          await mockDet.close();
        }
      } finally {
        await mockWeek.close();
        await appMad.close();
      }

      // 2. Misma zona: cuenta y navegador en Asia/Kuala_Lumpur -> una sola hora
      const appSame = await openApp(browser, width, {}, { timezoneId: TZ, clock: 'proxy' });
      try {
        await appSame.page.route(`${API}/instagram/accounts`, route =>
          route.fulfill({
            json: [
              {
                id: 12,
                username: 'casa.kuching',
                instagram_user_id: 'ig-12',
                primary_timezone: TZ,
                secondary_timezone: null,
                telegram_chat_id: '987654',
                drive_folder_id: 'drv-kuching',
              },
            ],
          }),
        );
        await appSame.page.goto('/planner');
        await appSame.page.getByTestId('mosaic-tile-10').click({ timeout: 2000 });
        const appDet = appSame.page.getByRole('dialog');
        const clocksCount = await appDet.locator('.pdm-clocks > div, [data-testid="detail-clocks"] > div, .clocks > div').count();
        if (clocksCount !== 0) {
          diffs.push({ element: '2z.detalle.una-zona', property: 'no-dual-clocks', expected: '0 relojes dobles', actual: String(clocksCount) });
        }
        const detText = ((await appDet.innerText()) || '').replace(/\s+/g, ' ');
        if (!detText.includes('19:00')) {
          diffs.push({ element: '2z.detalle.una-zona', property: 'text', expected: '19:00', actual: detText });
        }
        if (/Madrid/i.test(detText)) {
          diffs.push({ element: '2z.detalle.una-zona', property: 'no-second-zone', expected: 'sin Madrid', actual: detText });
        }
      } finally {
        await appSame.close();
      }

      expectNoMismatches(diffs);
    });
  });
}
