-- Migración 048: hermes-telegram-fabrica Bloque J. Idempotente.
ALTER TABLE content_proposals
  ADD COLUMN IF NOT EXISTS album_message_ids JSONB NOT NULL DEFAULT '[]';
