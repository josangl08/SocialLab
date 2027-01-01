export type CanonicalPostStatus =
  | 'proposal'
  | 'draft'
  | 'scheduled'
  | 'published'
  | 'failed'
  | 'publish_uncertain'
  | 'sent_to_telegram';

export type PostStatusTone = 'attn' | 'off' | 'wait' | 'ok' | 'fail';

export interface PostStatusMeta {
  key: CanonicalPostStatus;
  label: string;
  tone: PostStatusTone;
}

export const POST_STATUS_META: Record<CanonicalPostStatus, PostStatusMeta> = {
  proposal: {
    key: 'proposal',
    label: 'Propuesta por revisar',
    tone: 'attn',
  },
  draft: {
    key: 'draft',
    label: 'Borrador',
    tone: 'off',
  },
  scheduled: {
    key: 'scheduled',
    label: 'Programada',
    tone: 'wait',
  },
  published: {
    key: 'published',
    label: 'Publicada',
    tone: 'ok',
  },
  failed: {
    key: 'failed',
    label: 'No publicada',
    tone: 'fail',
  },
  publish_uncertain: {
    key: 'publish_uncertain',
    label: 'Sin confirmar',
    tone: 'attn',
  },
  sent_to_telegram: {
    key: 'sent_to_telegram',
    label: 'Enviada a Telegram',
    tone: 'wait',
  },
};

export const LEGEND_STATUSES: CanonicalPostStatus[] = [
  'proposal',
  'draft',
  'scheduled',
  'published',
  'failed',
  'publish_uncertain',
  'sent_to_telegram',
];

/** Normaliza el estado real de un post (incluidos alias y valores desconocidos) al glifo y etiqueta canónicos. */
export function resolvePostStatus(
  status: string | null | undefined,
  isAiGenerated?: boolean | null,
): CanonicalPostStatus {
  if (isAiGenerated && status === 'draft') return 'proposal';
  if (status === 'sequence_done') return 'published';
  if (status && status in POST_STATUS_META) {
    return status as CanonicalPostStatus;
  }
  return 'draft';
}

export function getPostStatusMeta(
  status: string | null | undefined,
  isAiGenerated?: boolean | null,
): PostStatusMeta {
  return POST_STATUS_META[resolvePostStatus(status, isAiGenerated)];
}
