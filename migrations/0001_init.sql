CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$;

CREATE TABLE app_setting (
  chave text PRIMARY KEY,
  valor jsonb NOT NULL,
  escopo text NOT NULL,
  versao integer NOT NULL DEFAULT 1,
  descricao text,
  alterado_por text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE app_setting_history (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  chave text NOT NULL REFERENCES app_setting(chave) ON DELETE CASCADE,
  valor jsonb NOT NULL,
  versao integer NOT NULL,
  alterado_por text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (chave, versao)
);

CREATE TABLE campaign (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug text NOT NULL UNIQUE,
  nome text NOT NULL,
  oferta text,
  canal text NOT NULL DEFAULT 'instagram' CHECK (canal = 'instagram'),
  tipo_trafego text NOT NULL DEFAULT 'organic' CHECK (tipo_trafego = 'organic'),
  inicio timestamptz,
  fim timestamptz,
  status text NOT NULL DEFAULT 'rascunho' CHECK (status IN ('rascunho', 'ativa', 'pausada', 'encerrada')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE instagram_post (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  campaign_id uuid REFERENCES campaign(id) ON DELETE RESTRICT,
  shortcode text NOT NULL UNIQUE,
  legenda text,
  publicado_em timestamptz,
  pilar text,
  cta text,
  variante text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX instagram_post_campaign_publicado_idx ON instagram_post (campaign_id, publicado_em DESC);

CREATE TABLE landing_page (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug text NOT NULL UNIQUE,
  variante text NOT NULL,
  headline text NOT NULL,
  cta text NOT NULL,
  publicada_em timestamptz,
  status text NOT NULL DEFAULT 'rascunho' CHECK (status IN ('rascunho', 'ativa', 'pausada', 'arquivada')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX landing_page_status_variante_idx ON landing_page (status, variante);

CREATE TABLE service_type (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug text NOT NULL UNIQUE,
  rotulo text NOT NULL,
  ativa boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE benefit_asset (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug text NOT NULL,
  titulo text NOT NULL,
  url text NOT NULL,
  versao text NOT NULL,
  ativa boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (slug, versao)
);

CREATE TABLE app_user (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  external_subject text NOT NULL UNIQUE,
  nome text NOT NULL,
  email text,
  role text NOT NULL CHECK (role IN ('admin', 'atendimento', 'qualificacao', 'comercial', 'conteudo', 'landing', 'produto', 'privacidade')),
  ativa boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX app_user_role_ativa_idx ON app_user (role, ativa);

CREATE TABLE consent_version (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  versao text NOT NULL UNIQUE,
  texto text NOT NULL,
  finalidades jsonb NOT NULL,
  url_politica text NOT NULL,
  publicada_em timestamptz NOT NULL DEFAULT now(),
  ativa boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE lead (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  nome text NOT NULL,
  email text,
  email_key text,
  phone_e164 text,
  empresa text,
  segmento text NOT NULL,
  service_type_id uuid NOT NULL REFERENCES service_type(id) ON DELETE RESTRICT,
  porte_equipe integer NOT NULL CHECK (porte_equipe > 0),
  status text NOT NULL DEFAULT 'novo' CHECK (status IN ('novo', 'qualificado', 'nutricao', 'demo_agendada', 'proposta', 'ganho', 'perdido')),
  score integer,
  faixa_score text,
  campaign_id uuid REFERENCES campaign(id) ON DELETE RESTRICT,
  post_id uuid REFERENCES instagram_post(id) ON DELETE RESTRICT,
  landing_page_id uuid NOT NULL REFERENCES landing_page(id) ON DELETE RESTRICT,
  responsavel_id uuid REFERENCES app_user(id) ON DELETE RESTRICT,
  visit_id uuid,
  dedup_scope_key text NOT NULL UNIQUE,
  primeira_resposta_em timestamptz,
  ultimo_contato_em timestamptz,
  beneficio_enviado_em timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX lead_status_created_idx ON lead (status, created_at);
CREATE INDEX lead_segmento_created_idx ON lead (segmento, created_at);
CREATE INDEX lead_campaign_created_idx ON lead (campaign_id, created_at);
CREATE INDEX lead_landing_created_idx ON lead (landing_page_id, created_at);
CREATE INDEX lead_responsavel_status_idx ON lead (responsavel_id, status);

CREATE TABLE consent_log (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  lead_id uuid NOT NULL REFERENCES lead(id) ON DELETE RESTRICT,
  consent_version_id uuid NOT NULL REFERENCES consent_version(id) ON DELETE RESTRICT,
  finalidades jsonb NOT NULL,
  aceito_em timestamptz NOT NULL DEFAULT now(),
  origem_minimizada text NOT NULL DEFAULT 'landing',
  revogado_em timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX consent_log_lead_aceito_idx ON consent_log (lead_id, aceito_em DESC);

CREATE TABLE event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tipo text NOT NULL,
  ocorrido_em timestamptz NOT NULL,
  recebido_em timestamptz NOT NULL DEFAULT now(),
  origem text NOT NULL CHECK (origem IN ('landing', 'api', 'system', 'import')),
  ator_tipo text,
  ator_id uuid,
  lead_id uuid REFERENCES lead(id) ON DELETE RESTRICT,
  visit_id uuid,
  capture_request_id uuid,
  campaign_id uuid REFERENCES campaign(id) ON DELETE RESTRICT,
  post_id uuid REFERENCES instagram_post(id) ON DELETE RESTRICT,
  landing_page_id uuid REFERENCES landing_page(id) ON DELETE RESTRICT,
  utm_source text,
  utm_medium text,
  utm_campaign text,
  utm_content text,
  segmento text,
  tipo_servico text,
  propriedades jsonb NOT NULL DEFAULT '{}'::jsonb,
  chave_idempotencia text,
  fingerprint text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX event_chave_idempotencia_key ON event (chave_idempotencia) WHERE chave_idempotencia IS NOT NULL;
CREATE INDEX event_tipo_ocorrido_idx ON event (tipo, ocorrido_em);
CREATE INDEX event_lead_tipo_ocorrido_idx ON event (lead_id, tipo, ocorrido_em);
CREATE INDEX event_campaign_ocorrido_idx ON event (campaign_id, ocorrido_em);
CREATE INDEX event_post_ocorrido_idx ON event (post_id, ocorrido_em);
CREATE INDEX event_landing_ocorrido_idx ON event (landing_page_id, ocorrido_em);
CREATE INDEX event_utm_content_ocorrido_idx ON event (utm_content, ocorrido_em);
CREATE INDEX event_segmento_ocorrido_idx ON event (segmento, ocorrido_em);
CREATE INDEX event_tipo_servico_ocorrido_idx ON event (tipo_servico, ocorrido_em);

CREATE TABLE capture_request (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  chave_idempotencia text NOT NULL UNIQUE,
  fingerprint text NOT NULL,
  status text NOT NULL CHECK (status IN ('em_processo', 'concluida', 'falha', 'conflito')),
  lead_id uuid REFERENCES lead(id) ON DELETE RESTRICT,
  resposta jsonb,
  expira_em timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  concluido_em timestamptz
);

CREATE INDEX capture_request_expira_idx ON capture_request (expira_em);

CREATE TABLE commercial_notification (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  lead_id uuid NOT NULL REFERENCES lead(id) ON DELETE RESTRICT,
  responsavel_id uuid REFERENCES app_user(id) ON DELETE RESTRICT,
  status text NOT NULL DEFAULT 'pendente' CHECK (status IN ('pendente', 'agendada', 'enviada', 'falhou')),
  tentativas integer NOT NULL DEFAULT 0,
  enviar_apos timestamptz,
  enviado_em timestamptz,
  erro_resumo text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX commercial_notification_status_idx ON commercial_notification (status, enviar_apos);

CREATE TABLE instagram_post_metric (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  post_id uuid NOT NULL REFERENCES instagram_post(id) ON DELETE RESTRICT,
  origem text NOT NULL CHECK (origem IN ('insights', 'manual')),
  coletado_em timestamptz NOT NULL,
  alcance integer NOT NULL DEFAULT 0 CHECK (alcance >= 0),
  impressoes integer NOT NULL DEFAULT 0 CHECK (impressoes >= 0),
  cliques_link integer NOT NULL DEFAULT 0 CHECK (cliques_link >= 0),
  importado_por uuid REFERENCES app_user(id) ON DELETE RESTRICT,
  notas text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (post_id, origem, coletado_em)
);

CREATE INDEX instagram_post_metric_coletado_idx ON instagram_post_metric (coletado_em DESC);

CREATE TABLE opportunity (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  lead_id uuid NOT NULL UNIQUE REFERENCES lead(id) ON DELETE RESTRICT,
  etapa text NOT NULL CHECK (etapa IN ('qualificado', 'demo', 'proposta', 'ganho', 'perdido')),
  valor numeric(14,2),
  moeda text,
  fechamento_previsto date,
  responsavel_id uuid REFERENCES app_user(id) ON DELETE RESTRICT,
  fechado_em timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX opportunity_etapa_created_idx ON opportunity (etapa, created_at);

CREATE TABLE opportunity_stage_history (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  opportunity_id uuid NOT NULL REFERENCES opportunity(id) ON DELETE RESTRICT,
  de_etapa text,
  para_etapa text NOT NULL,
  alterado_em timestamptz NOT NULL DEFAULT now(),
  alterado_por uuid REFERENCES app_user(id) ON DELETE RESTRICT
);

CREATE INDEX opportunity_stage_history_idx ON opportunity_stage_history (opportunity_id, alterado_em);

CREATE TABLE privacy_request (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  lead_id uuid REFERENCES lead(id) ON DELETE RESTRICT,
  tipo text NOT NULL CHECK (tipo IN ('acesso', 'correcao', 'eliminacao', 'portabilidade', 'revogacao')),
  status text NOT NULL DEFAULT 'recebido' CHECK (status IN ('recebido', 'em_andamento', 'concluido', 'recusado')),
  recebido_em timestamptz NOT NULL DEFAULT now(),
  concluido_em timestamptz,
  responsavel_id uuid REFERENCES app_user(id) ON DELETE RESTRICT,
  notas text
);

CREATE INDEX privacy_request_status_recebido_idx ON privacy_request (status, recebido_em);

CREATE TABLE maintenance_config (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  professional_id uuid NOT NULL REFERENCES lead(id) ON DELETE RESTRICT,
  service_type_id uuid NOT NULL REFERENCES service_type(id) ON DELETE RESTRICT,
  aplica_manutencao_periodica boolean NOT NULL DEFAULT false,
  intervalo_dias integer CHECK (intervalo_dias IS NULL OR intervalo_dias > 0),
  antecedencia_dias integer NOT NULL DEFAULT 5 CHECK (antecedencia_dias >= 0),
  ativa boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (professional_id, service_type_id),
  CONSTRAINT maintenance_config_ativa_valida CHECK (
    ativa = false OR (aplica_manutencao_periodica = true AND intervalo_dias IS NOT NULL)
  )
);

CREATE TABLE service_order (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  lead_id uuid NOT NULL REFERENCES lead(id) ON DELETE RESTRICT,
  cliente_ref_externo text,
  tecnico_ref text,
  service_type_id uuid NOT NULL REFERENCES service_type(id) ON DELETE RESTRICT,
  agendado_para timestamptz,
  status text NOT NULL DEFAULT 'agendada' CHECK (status IN ('agendada', 'em_execucao', 'concluida', 'cancelada')),
  concluido_em timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX service_order_status_agendado_idx ON service_order (status, agendado_para);

CREATE TABLE maintenance_rule (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  maintenance_config_id uuid NOT NULL REFERENCES maintenance_config(id) ON DELETE RESTRICT,
  service_order_id uuid REFERENCES service_order(id) ON DELETE RESTRICT,
  lead_id uuid NOT NULL REFERENCES lead(id) ON DELETE RESTRICT,
  cliente_ref_externo text,
  service_type_id uuid NOT NULL REFERENCES service_type(id) ON DELETE RESTRICT,
  intervalo_dias_snapshot integer NOT NULL CHECK (intervalo_dias_snapshot > 0),
  ultima_execucao date NOT NULL,
  proxima_data date NOT NULL,
  antecedencia_snapshot integer NOT NULL DEFAULT 5 CHECK (antecedencia_snapshot >= 0),
  ativa boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX maintenance_rule_ativa_proxima_idx ON maintenance_rule (ativa, proxima_data);

CREATE TABLE reminder (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  maintenance_rule_id uuid NOT NULL REFERENCES maintenance_rule(id) ON DELETE RESTRICT,
  data_alvo date NOT NULL,
  proxima_data_snapshot date NOT NULL,
  antecedencia_snapshot integer NOT NULL DEFAULT 5 CHECK (antecedencia_snapshot >= 0),
  agendado_para timestamptz,
  canal text NOT NULL DEFAULT 'whatsapp' CHECK (canal = 'whatsapp'),
  status text NOT NULL DEFAULT 'pendente' CHECK (status IN ('pendente', 'agendado', 'enviado', 'falhou', 'cancelado')),
  agendado_em timestamptz,
  enviado_em timestamptz,
  confirmado_em timestamptz,
  reagendado_em timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (maintenance_rule_id, data_alvo)
);

CREATE INDEX reminder_status_data_idx ON reminder (status, data_alvo);

DO $$
DECLARE
  target_table text;
BEGIN
  FOREACH target_table IN ARRAY ARRAY[
    'app_setting', 'campaign', 'instagram_post', 'landing_page', 'service_type',
    'benefit_asset', 'app_user', 'lead', 'commercial_notification', 'opportunity',
    'maintenance_config', 'service_order', 'maintenance_rule', 'reminder'
  ] LOOP
    EXECUTE format(
      'CREATE TRIGGER %I_set_updated_at BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION set_updated_at()',
      target_table, target_table
    );
  END LOOP;
END;
$$;
