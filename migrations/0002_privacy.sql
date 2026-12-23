-- Direitos do titular (LGPD): pedidos, auditoria sem PII e lápides para restauração de backup.

ALTER TABLE privacy_request ALTER COLUMN lead_id DROP NOT NULL;

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'privacy_request_lead_id_fkey'
      AND conrelid = 'privacy_request'::regclass
  ) THEN
    ALTER TABLE privacy_request DROP CONSTRAINT privacy_request_lead_id_fkey;
  END IF;
END $$;

ALTER TABLE privacy_request
  ADD CONSTRAINT privacy_request_lead_id_fkey
  FOREIGN KEY (lead_id) REFERENCES lead(id) ON DELETE SET NULL;

ALTER TABLE privacy_request ADD COLUMN IF NOT EXISTS titular_hash text;
ALTER TABLE privacy_request ADD COLUMN IF NOT EXISTS resultado text;

UPDATE privacy_request SET notas = NULL WHERE notas IS NOT NULL;

ALTER TABLE privacy_request ADD CONSTRAINT privacy_request_notas_sem_pii
  CHECK (notas IS NULL);

ALTER TABLE privacy_request ADD CONSTRAINT privacy_request_resultado_code
  CHECK (resultado IS NULL OR resultado ~ '^[A-Z][A-Z0-9_]{2,39}$');

CREATE INDEX IF NOT EXISTS privacy_request_titular_hash_idx
  ON privacy_request (titular_hash, recebido_em DESC);

CREATE TABLE privacy_audit_log (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  ocorrido_em timestamptz NOT NULL DEFAULT now(),
  acao text NOT NULL CHECK (
    acao IN (
      'PRIVACY_REQUEST_REGISTRADA', 'CONSENTIMENTO_REVOGADO', 'LEAD_CORRIGIDO',
      'LEAD_PORTADO', 'LEAD_ELIMINADO', 'BACKUP_RESTAURADO_REAPLICADO'
    )
  ),
  ator_subject text NOT NULL,
  ator_user_id uuid REFERENCES app_user(id) ON DELETE RESTRICT,
  lead_id uuid,
  titular_hash text,
  privacy_request_id uuid,
  detalhes jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX privacy_audit_log_ocorrido_idx ON privacy_audit_log (ocorrido_em DESC);
CREATE INDEX privacy_audit_log_titular_idx ON privacy_audit_log (titular_hash, ocorrido_em DESC);

CREATE TABLE privacy_tombstone (
  titular_hash text PRIMARY KEY,
  eliminado_em timestamptz NOT NULL DEFAULT now(),
  motivo text NOT NULL DEFAULT 'TITULAR_SOLICITOU',
  privacy_request_id uuid,
  reaplicado_em timestamptz
);

CREATE INDEX privacy_tombstone_eliminado_idx ON privacy_tombstone (eliminado_em DESC);
