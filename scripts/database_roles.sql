-- Executar como administrador do PostgreSQL. A aplicação NÃO usa superusuário.
-- Substitua os nomes abaixo apenas se a política de nomes da infraestrutura exigir.

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sitos_app') THEN
    CREATE ROLE sitos_app LOGIN;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sitos_migrator') THEN
    CREATE ROLE sitos_migrator LOGIN;
  END IF;
END $$;

ALTER ROLE sitos_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
ALTER ROLE sitos_migrator NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;

GRANT USAGE ON SCHEMA public TO sitos_app, sitos_migrator;

-- Leitura de configuração e catálogos.
GRANT SELECT ON app_setting, consent_version, landing_page, service_type, benefit_asset,
                campaign, instagram_post, app_user TO sitos_app;

-- Escrita necessária à captura, ao dashboard e aos direitos do titular.
GRANT SELECT, INSERT, UPDATE, DELETE ON
  lead, consent_log, event, capture_request, commercial_notification,
  instagram_post_metric, opportunity, opportunity_stage_history,
  maintenance_config, service_order, maintenance_rule, reminder,
  privacy_request, privacy_audit_log, privacy_tombstone
TO sitos_app;

-- Migrações e seed usam identidade separada, nunca a credencial da aplicação.
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO sitos_migrator;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO sitos_app, sitos_migrator;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO sitos_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL PRIVILEGES ON TABLES TO sitos_migrator;

-- A aplicação não deve ter DDL: nenhum GRANT CREATE no schema public.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM sitos_app;
