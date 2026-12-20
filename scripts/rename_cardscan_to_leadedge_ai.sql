-- Moves an existing database from the module's old technical name (cardscan) to leadedge_ai.
-- Keeps scans, uploads, photos, chatter and settings. Only for databases that had cardscan installed.
--
--   1. Stop Odoo and back up the database.
--   2. Replace the cardscan folder with the leadedge_ai folder.
--   3. psql -d <db> -v ON_ERROR_STOP=1 --single-transaction -f rename_cardscan_to_leadedge_ai.sql
--   4. odoo -c <conf> -d <db> -u leadedge_ai --stop-after-init, then start Odoo.

DO $$
DECLARE
    r record;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM ir_module_module WHERE name = 'cardscan' AND state = 'installed') THEN
        RAISE EXCEPTION 'cardscan is not installed in this database: nothing to rename';
    END IF;
    IF EXISTS (SELECT 1 FROM ir_module_module WHERE name = 'leadedge_ai' AND state <> 'uninstalled') THEN
        RAISE EXCEPTION 'leadedge_ai is already installed in this database';
    END IF;
    -- Present only if the apps list was refreshed after the new folder was added.
    DELETE FROM ir_model_data WHERE module = 'base' AND name = 'module_leadedge_ai';
    DELETE FROM ir_module_module WHERE name = 'leadedge_ai';

    -- Tables, then what hangs off them
    FOR r IN SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace
             AND relname LIKE 'cardscan\_%' LOOP
        EXECUTE format('ALTER TABLE %I RENAME TO %I', r.relname, replace(r.relname, 'cardscan', 'leadedge_ai'));
    END LOOP;
    FOR r IN SELECT conrelid::regclass AS tab, conname FROM pg_constraint
             WHERE connamespace = 'public'::regnamespace AND conname LIKE 'cardscan\_%' LOOP
        EXECUTE format('ALTER TABLE %s RENAME CONSTRAINT %I TO %I', r.tab, r.conname, replace(r.conname, 'cardscan', 'leadedge_ai'));
    END LOOP;
    FOR r IN SELECT relname FROM pg_class WHERE relkind = 'i' AND relnamespace = 'public'::regnamespace
             AND relname LIKE 'cardscan\_%' LOOP
        EXECUTE format('ALTER INDEX %I RENAME TO %I', r.relname, replace(r.relname, 'cardscan', 'leadedge_ai'));
    END LOOP;
    FOR r IN SELECT relname FROM pg_class WHERE relkind = 'S' AND relnamespace = 'public'::regnamespace
             AND relname LIKE 'cardscan\_%' LOOP
        EXECUTE format('ALTER SEQUENCE %I RENAME TO %I', r.relname, replace(r.relname, 'cardscan', 'leadedge_ai'));
    END LOOP;
    FOR r IN SELECT table_name, column_name FROM information_schema.columns
             WHERE table_schema = 'public' AND column_name LIKE 'cardscan\_%' LOOP
        EXECUTE format('ALTER TABLE %I RENAME COLUMN %I TO %I', r.table_name, r.column_name,
                       replace(r.column_name, 'cardscan', 'leadedge_ai'));
    END LOOP;

    -- Every column that stores a model name (chatter, followers, attachments, activities, filters...)
    FOR r IN SELECT c.table_name, c.column_name FROM information_schema.columns c
             JOIN information_schema.tables t USING (table_schema, table_name)
             WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE' AND c.data_type = 'character varying'
               AND c.column_name IN ('model', 'res_model', 'relation', 'model_name', 'resource_ref', 'model_id') LOOP
        EXECUTE format('UPDATE %I SET %I = regexp_replace(%I, ''^cardscan\.'', ''leadedge_ai.'') WHERE %I LIKE ''cardscan.%%''',
                       r.table_name, r.column_name, r.column_name, r.column_name);
    END LOOP;
END $$;

-- Odoo's own registry of models, fields, views and settings
UPDATE ir_model_fields SET name = replace(name, 'cardscan_', 'leadedge_ai_') WHERE name LIKE 'cardscan\_%';
UPDATE ir_model_fields SET relation_table = replace(relation_table, 'cardscan_', 'leadedge_ai_') WHERE relation_table LIKE 'cardscan\_%';
UPDATE ir_model_constraint SET name = replace(name, 'cardscan', 'leadedge_ai') WHERE name LIKE 'cardscan%';
UPDATE ir_model_relation SET name = replace(name, 'cardscan', 'leadedge_ai') WHERE name LIKE 'cardscan%';
UPDATE ir_model_data SET name = replace(name, 'cardscan', 'leadedge_ai') WHERE name LIKE '%cardscan%';
UPDATE ir_model_data SET module = 'leadedge_ai' WHERE module = 'cardscan';
UPDATE ir_ui_view
   SET name = replace(name, 'cardscan', 'leadedge_ai'),
       arch_fs = replace(arch_fs, 'cardscan', 'leadedge_ai'),
       arch_db = replace(arch_db::text, 'cardscan', 'leadedge_ai')::jsonb,
       arch_prev = NULL
 WHERE name LIKE '%cardscan%' OR arch_fs LIKE 'cardscan/%' OR arch_db::text LIKE '%cardscan%';
UPDATE ir_config_parameter SET key = regexp_replace(key, '^cardscan\.', 'leadedge_ai.') WHERE key LIKE 'cardscan.%';
UPDATE ir_module_module
   SET name = 'leadedge_ai', icon = replace(icon, '/cardscan/', '/leadedge_ai/')
 WHERE name = 'cardscan';
