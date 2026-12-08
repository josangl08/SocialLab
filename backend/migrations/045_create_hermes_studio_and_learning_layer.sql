-- Migración 045: hermes-studio (talleres + capa de aprendizaje). Idempotente.

-- Lecciones de rendimiento y directivas de Radar (AD-12, AD-13)
CREATE TABLE IF NOT EXISTS account_performance_insights (
  id BIGSERIAL PRIMARY KEY,
  account_id INTEGER NOT NULL REFERENCES instagram_accounts(id) ON DELETE CASCADE,
  insight_type TEXT NOT NULL CHECK (insight_type IN ('format_traction', 'schedule_peak', 'hook_retention', 'topic_resonance', 'algorithm_directive')),
  insight_key TEXT NOT NULL,
  title TEXT NOT NULL,
  summary TEXT NOT NULL,
  metrics_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  confidence_score FLOAT NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
  generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (account_id, insight_type, insight_key)
);
CREATE INDEX IF NOT EXISTS idx_perf_insights_account_exp ON account_performance_insights(account_id, expires_at);
ALTER TABLE account_performance_insights ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS perf_insights_owner_all ON account_performance_insights;
CREATE POLICY perf_insights_owner_all ON account_performance_insights
FOR ALL USING (
  account_id IN (SELECT id FROM instagram_accounts WHERE user_id = (SELECT auth.uid()))
);

-- Sesiones de taller: 4 zonas (AD-2) y ejecuciones programadas / cola (AD-10)
CREATE TABLE IF NOT EXISTS workshop_sessions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  account_id INTEGER NOT NULL REFERENCES instagram_accounts(id) ON DELETE CASCADE,
  workshop_type TEXT NOT NULL CHECK (workshop_type IN ('editorial_planner', 'rapid_reaction', 'daily_stories', 'repurposing_evergreen', 'radar_intelligence')),
  trigger TEXT NOT NULL DEFAULT 'manual' CHECK (trigger IN ('manual', 'scheduled', 'chained', 'queue')),
  stage TEXT NOT NULL DEFAULT 'input' CHECK (stage IN ('input', 'fabrication', 'review', 'destination')),
  status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('queued', 'running', 'paused', 'review', 'ready', 'stored', 'dispatched', 'failed', 'discarded')),
  queue_position INTEGER,
  input JSONB NOT NULL DEFAULT '{}'::jsonb,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_workshop_sessions_hub ON workshop_sessions(account_id, workshop_type, updated_at DESC);
ALTER TABLE workshop_sessions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS workshop_sessions_owner ON workshop_sessions;
CREATE POLICY workshop_sessions_owner ON workshop_sessions
FOR ALL USING (
  account_id IN (SELECT id FROM instagram_accounts WHERE user_id = (SELECT auth.uid()))
);

-- Subpasos de Fabricación (AD-2, AD-3)
CREATE TABLE IF NOT EXISTS workshop_substeps (
  id BIGSERIAL PRIMARY KEY,
  session_id UUID NOT NULL REFERENCES workshop_sessions(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  step_key TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'done', 'review', 'error', 'skipped')),
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  decision_ids BIGINT[] NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (session_id, step_key)
);
ALTER TABLE workshop_substeps ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS workshop_substeps_owner ON workshop_substeps;
CREATE POLICY workshop_substeps_owner ON workshop_substeps
FOR ALL USING (
  session_id IN (
    SELECT ws.id FROM workshop_sessions ws
    JOIN instagram_accounts ia ON ws.account_id = ia.id
    WHERE ia.user_id = (SELECT auth.uid())
  )
);

-- Reglas de marca con ámbito de taller (AD-5); NULL = global
ALTER TABLE account_brand_rules
  ADD COLUMN IF NOT EXISTS workshop_type TEXT;
ALTER TABLE account_brand_rules
  DROP CONSTRAINT IF EXISTS account_brand_rules_workshop_type_check,
  ADD CONSTRAINT account_brand_rules_workshop_type_check
    CHECK (workshop_type IS NULL OR workshop_type IN ('editorial_planner', 'rapid_reaction', 'daily_stories', 'repurposing_evergreen', 'radar_intelligence'));
CREATE INDEX IF NOT EXISTS idx_account_brand_rules_workshop ON account_brand_rules(account_id, workshop_type);

-- Comentarios de la Sala de revisión (AD-5)
CREATE TABLE IF NOT EXISTS workshop_review_comments (
  id BIGSERIAL PRIMARY KEY,
  session_id UUID NOT NULL REFERENCES workshop_sessions(id) ON DELETE CASCADE,
  piece_ref TEXT NOT NULL,
  body TEXT NOT NULL,
  correction_id BIGINT REFERENCES agent_memory(id) ON DELETE SET NULL,
  rule_id BIGINT REFERENCES account_brand_rules(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_workshop_review_comments_session ON workshop_review_comments(session_id);
ALTER TABLE workshop_review_comments ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS workshop_review_comments_owner ON workshop_review_comments;
CREATE POLICY workshop_review_comments_owner ON workshop_review_comments
FOR ALL USING (
  session_id IN (
    SELECT ws.id FROM workshop_sessions ws
    JOIN instagram_accounts ia ON ws.account_id = ia.id
    WHERE ia.user_id = (SELECT auth.uid())
  )
);

-- Auto-tuning opt-in (AD-12) y talleres automáticos (AD-10)
ALTER TABLE instagram_accounts
  ADD COLUMN IF NOT EXISTS auto_tuning_enabled BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS studio_autorun JSONB NOT NULL
    DEFAULT '{"daily_stories": true, "repurposing_evergreen": true, "radar_intelligence": true}'::jsonb;

-- Decisiones auto-aplicadas, reversibles y vinculadas a subpasos (AD-11, AD-12)
ALTER TABLE agent_decisions
  DROP CONSTRAINT IF EXISTS agent_decisions_status_check,
  ADD CONSTRAINT agent_decisions_status_check
    CHECK (status IN ('active', 'overridden', 'suggested', 'accepted', 'dismissed', 'auto_applied'));
ALTER TABLE agent_decisions
  ADD COLUMN IF NOT EXISTS previous_value JSONB,
  ADD COLUMN IF NOT EXISTS substep_id BIGINT REFERENCES workshop_substeps(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_agent_decisions_substep ON agent_decisions(substep_id);
