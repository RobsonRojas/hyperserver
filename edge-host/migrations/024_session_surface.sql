-- Surface that issued a session token: 'admin', 'user' or '' (issued before host routing, or while it
-- was off). A token with a surface is accepted only on that surface (openspec: add-host-based-routing, 4.1).
ALTER TABLE sessions ADD COLUMN surface TEXT NOT NULL DEFAULT '';
