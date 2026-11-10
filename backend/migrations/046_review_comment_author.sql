-- Migración 046: autor de los comentarios de la Sala de revisión. Idempotente.

-- Quién escribió cada comentario (preparado para colaboradores en las fábricas).
-- author_name es una instantánea del nombre al comentar; los comentarios previos quedan sin autor.
ALTER TABLE workshop_review_comments
  ADD COLUMN IF NOT EXISTS author_user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS author_name TEXT;
