-- jobai.resumes has no updated_at column, so the touch_updated_at trigger made every UPDATE on it fail
-- ("record "new" has no field "updated_at""). Resume history is kept with uploaded_at, resume_version,
-- is_primary, deleted_at and storage_path instead. Safe to re-run; no tables, columns or indexes change.
BEGIN;
DROP TRIGGER IF EXISTS touch_updated_at_resumes ON jobai.resumes;
COMMIT;
