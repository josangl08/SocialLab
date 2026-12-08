-- Migration 049: contexto exacto de cada decisión del agente (guia-estilo-billy, bloque K)

-- Cada texto distinto enviado al agente se guarda una sola vez por cuenta y grupo
CREATE TABLE IF NOT EXISTS decision_context_blocks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  account_id BIGINT NOT NULL REFERENCES instagram_accounts(id) ON DELETE CASCADE,
  "group" TEXT NOT NULL CHECK ("group" IN ('perfil','campana','invest','leccion','correccion','limite','material')),
  source_kind TEXT,
  source_id TEXT,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  text_hash TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (account_id, "group", text_hash)
);

ALTER TABLE agent_decisions
  ADD COLUMN IF NOT EXISTS context_refs JSONB,
  ADD COLUMN IF NOT EXISTS confidence_source TEXT CHECK (confidence_source IN ('measured','model','none')),
  ADD COLUMN IF NOT EXISTS thumbnail_path TEXT;

-- Las decisiones sin confianza medida guardan NULL en vez de una constante
ALTER TABLE agent_decisions ALTER COLUMN confidence_score DROP NOT NULL;

-- RLS: lectura solo del dueño de la cuenta; la escritura va por service role
ALTER TABLE decision_context_blocks ENABLE ROW LEVEL SECURITY;

CREATE POLICY decision_context_blocks_user_access ON decision_context_blocks
FOR SELECT USING (
  account_id IN (SELECT id FROM instagram_accounts WHERE user_id = auth.uid())
);
