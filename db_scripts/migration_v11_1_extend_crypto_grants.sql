-- ==========================================================================
-- Migration v11 -> v11.1: Extend crypto.coins.* grants to all roles
--
-- TASK 79.7.4c
--
-- Background
-- ----------
-- The coin list (Markets page) and coin settings (Crypto Settings
-- section under /settings/account) are user-facing features. Per
-- the product decision in TASK 79.7.x, they should be available to
-- every authenticated user, not just up-user and above.
--
-- State before this migration (from seed v11):
--     crypto.coins.view       -> user, up-user, manager, admin, super-admin
--     crypto.coins.favorite   -> up-user, manager, admin, super-admin
--
-- State after this migration:
--     crypto.coins.view       -> limit-user, user, up-user, manager, admin, super-admin
--     crypto.coins.favorite   -> limit-user, user, up-user, manager, admin, super-admin
--
-- Idempotency
-- -----------
-- INSERT OR IGNORE relies on the (role_id, form_id) primary key of
-- form_access. Re-running is safe: existing grants are left
-- untouched (their `level` is not modified).
--
-- Note on levels
-- --------------
-- `level = 1` is the standard "open" level used throughout the
-- project (see access-control.md: 0 = Closed, >=1 = Open). This
-- migration does not touch existing level values -- only inserts
-- missing rows.
--
-- Usage
-- -----
--   1. Back up the database first:
--        cp data/rmz_data.db data/rmz_data.db.bak_before_v11_1
--
--   2. Apply the migration:
--        sqlite3 data/rmz_data.db < db_scripts/migration_v11_1_extend_crypto_grants.sql
--
--   3. Verify (expect 6 rows with level=1):
--        sqlite3 data/rmz_data.db \
--          "SELECT role_id, form_id, level FROM form_access \
--           WHERE form_id IN ('crypto.coins.view','crypto.coins.favorite') \
--           ORDER BY form_id, role_id;"
--
--   4. Restart the server so any access cache is invalidated.
--
-- If a grant ends up with an unexpected level (e.g. 0) for any
-- role after running, it means the row pre-existed with that level.
-- In that case, run:
--        sqlite3 data/rmz_data.db \
--          "UPDATE form_access SET level=1 \
--           WHERE form_id IN ('crypto.coins.view','crypto.coins.favorite') \
--           AND level=0;"
-- ==========================================================================

BEGIN TRANSACTION;

-- -------------------------------------------------------------------------
-- crypto.coins.view
-- -------------------------------------------------------------------------
-- `user` already has it (seed v11); INSERT OR IGNORE keeps it as-is.
-- `limit-user` is the only role that needs a new row.
INSERT OR IGNORE INTO form_access (role_id, form_id, level) VALUES
    ('limit-user', 'crypto.coins.view', 1);

-- -------------------------------------------------------------------------
-- crypto.coins.favorite
-- -------------------------------------------------------------------------
-- `up-user` and above already have it (seed v11). This fills the
-- two lower tiers: `user` and `limit-user`.
INSERT OR IGNORE INTO form_access (role_id, form_id, level) VALUES
    ('limit-user', 'crypto.coins.favorite', 1);

INSERT OR IGNORE INTO form_access (role_id, form_id, level) VALUES
    ('user',       'crypto.coins.favorite', 1);

COMMIT;
