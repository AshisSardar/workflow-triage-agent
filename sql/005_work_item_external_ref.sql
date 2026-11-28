-- 005_work_item_external_ref.sql — id of the item in its source system (e.g. 'WI-0042').
-- Lets loaders be idempotent (ON CONFLICT DO NOTHING). NULL for items with no external id.
-- triage_app's table-level INSERT/UPDATE grants already cover the new column.

ALTER TABLE triage.work_items ADD COLUMN external_ref text;
ALTER TABLE triage.work_items
    ADD CONSTRAINT work_items_external_ref_key UNIQUE (external_ref);
