DROP TABLE IF EXISTS privacy_tombstone;
DROP TABLE IF EXISTS privacy_audit_log;

ALTER TABLE privacy_request DROP CONSTRAINT IF EXISTS privacy_request_resultado_code;
ALTER TABLE privacy_request DROP CONSTRAINT IF EXISTS privacy_request_notas_sem_pii;
ALTER TABLE privacy_request DROP COLUMN IF EXISTS resultado;
ALTER TABLE privacy_request DROP COLUMN IF EXISTS titular_hash;

DELETE FROM privacy_request WHERE lead_id IS NULL;
ALTER TABLE privacy_request DROP CONSTRAINT IF EXISTS privacy_request_lead_id_fkey;
ALTER TABLE privacy_request ALTER COLUMN lead_id SET NOT NULL;
ALTER TABLE privacy_request
  ADD CONSTRAINT privacy_request_lead_id_fkey
  FOREIGN KEY (lead_id) REFERENCES lead(id) ON DELETE RESTRICT;
