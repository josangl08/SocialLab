-- Migración 056: lista de imágenes de cada carrusel (interfaz-planner, AD-20). Idempotente.
-- Lista ordenada de { "thumbnail_base": <URL pública del bucket thumbnails>, "media_type": "IMAGE|VIDEO" }.
-- Nula hasta que la sincronización de Instagram (o SocialLab al crear/publicar) la rellena.
ALTER TABLE posts
  ADD COLUMN IF NOT EXISTS carousel_children JSONB;

-- DOWN (reversible; hacer rollback de código antes de quitar la columna):
-- ALTER TABLE posts DROP COLUMN IF EXISTS carousel_children;
