-- Migración 052: Colaboradores de un post (postiz-inspirations, AD-7). Idempotente.
ALTER TABLE posts ADD COLUMN IF NOT EXISTS collaborators text[];
COMMENT ON COLUMN posts.collaborators IS 'Usernames invitados como colaboradores (máx. 3). No confundir con is_collaboration (el sync marca los posts de otros donde somos colaboradores).';
