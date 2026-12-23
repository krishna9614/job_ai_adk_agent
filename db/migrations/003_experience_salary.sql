-- Experience step: company name becomes optional, and each role can store its salary
-- (current CTC for a current role, last drawn salary for a past one), both per year.
-- Run in pgAdmin Query Tool while connected to jobai_db, after 001 and 002.
-- Transactional and safe to rerun: existing rows are kept unchanged.
BEGIN;

ALTER TABLE jobai.user_experience
 ALTER COLUMN company_name DROP NOT NULL,
 ADD COLUMN IF NOT EXISTS annual_salary NUMERIC(14,2),
 ADD COLUMN IF NOT EXISTS salary_currency CHAR(3);

DO $$
BEGIN
 IF NOT EXISTS (
   SELECT 1 FROM pg_constraint
   WHERE conname = 'user_experience_salary_chk' AND conrelid = 'jobai.user_experience'::regclass
 ) THEN
   ALTER TABLE jobai.user_experience
     ADD CONSTRAINT user_experience_salary_chk
     CHECK (annual_salary IS NULL OR (annual_salary >= 0 AND salary_currency IS NOT NULL));
 END IF;
END $$;

COMMIT;
