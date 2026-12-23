# Sitos — funil Instagram → landing → banco

Implementação de referência do escopo de SIT-9: landing responsiva sem terceiros, API de captura em FastAPI, PostgreSQL 16 com migrações versionadas, consentimento versionado, eventos de funil com atribuição, deduplicação, idempotência, confirmação imediata e fila de notificação comercial.

Não há pixel, script de terceiros, Conversions API, CRM, domínio, hospedagem, tráfego pago nem produto de roteamento neste entrega.

## Estrutura

- `web/` — landing estática e política de privacidade, servida pela própria API.
- `web/dashboard.html`, `web/dashboard.css`, `web/dashboard.js` — painel estático das cinco visões, sem bibliotecas ou scripts de terceiros.
- `app/main.py` — rotas, contrato OpenAPI, códigos de erro e cabeçalhos de segurança.
- `app/capture.py` — validação, normalização, deduplicação e idempotência da captura.
- `app/events.py` — eventos `landing_view` e `form_start`.
- `app/repository.py` — acesso PostgreSQL com transações explícitas.
- `app/notifications.py` — despacho da notificação comercial via webhook configurável.
- `config/funnel.json` — configuração explícita de X, R, serviços, variantes da landing, consentimento, benefício e limites.
- `migrations/` — esquema versionado (`0001_init.sql`) e reversão (`0001_init.down.sql`).
- `tests/` — testes de API e da landing.
- `app/dashboard.py` — filtros, fórmulas, coortes, agregações das cinco visões e exportação CSV.
- `app/dashboard_repository.py` — leitura autorizada no PostgreSQL e importação de métricas/eventos.
- `scripts/seed_dashboard_sample.py` — dados de exemplo idempotentes para demonstração do painel.
- `scripts/backup_pg_dump.sh` — dump PostgreSQL cifrado (GPG AES256) com retenção máxima de 35 dias.
- `scripts/verify_backup_retention.sh` — verifica que nenhum backup excede o teto de 35 dias.
- `app/privacy.py` — rotas/serviço de direitos do titular e reaplicação em backup.
- `docs/privacidade-retencao.md` — retenção, eliminação e procedimento de restauração.
- `docs/operacao-segura.md` — OIDC, segredos, menor privilégio, TLS e backup.
- `docs/evidencias-sit17.md` — resultados de testes, SCA, integração PostgreSQL e verificação de papéis.

## Pré-requisitos

- Python 3.12+
- PostgreSQL 16

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Suba um PostgreSQL **local** (credencial abaixo é apenas de desenvolvimento, nunca use em produção), por exemplo:

```bash
docker run --name sitos-postgres -e POSTGRES_PASSWORD=sitos \
  -e POSTGRES_DB=sitos -p 5432:5432 -d postgres:16
export DATABASE_URL='postgresql://postgres:sitos@localhost:5432/sitos'
```

## Configuração

A configuração funcional fica em `config/funnel.json` e é semeada na tabela `app_setting`. Nenhum valor de X, R ou serviço é escrito no HTML/JS da landing: a página busca `GET /v1/public/config` no mesmo domínio.

- `X` (`MAINTENANCE_INTERVAL_DAYS`): sem valor padrão; permanece `null` até o profissional definir por tipo de serviço em `maintenance_config`.
- `R` (`REMINDER_LEAD_DAYS` e `DEFAULT_REMINDER_LEAD_DAYS`): padrão 5 dias, configurável por profissional/serviço.
- Variantes e serviços: listas explícitas em `config/funnel.json`; apenas `autonomo` está ativa conforme SIT-8.
- Consentimento: versão `2026-12-22.v1` com finalidades `atendimento`, `material_gastos` e opcional `contato_comercial`; URL da política: `https://sitos.digital/privacidade`.
- Atribuição: somente `utm_source`, `utm_medium`, `utm_campaign` e `utm_content`; `utm_medium=organic` é o único aceito. `paid` retorna `422`.

Variáveis de ambiente:

| Variável | Uso |
| --- | --- |
| `DATABASE_URL` | Conexão PostgreSQL. Em produção, usar usuário `sitos_app`. |
| `ENVIRONMENT` / `APP_ENV` | Perfil de execução; qualquer valor fora da lista de desenvolvimento é tratado como produção. |
| `DASHBOARD_AUTH_MODE` | `oidc` (padrão) ou `dev` (somente em desenvolvimento). |
| `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`, `DASHBOARD_ROLES_CLAIM` | Validação do token e mapeamento de papéis; obrigatórios em produção. |
| `DASHBOARD_ROLES_CLAIM_REQUIRED` | Exige que o claim de papéis venha preenchido (padrão `true`); usar `false` apenas quando o IdP não fornece grupos e a policy do Access mais `app_user` forem a autoridade. |
| `DASHBOARD_SESSION_SECRET` | Assinatura do cookie de sessão; obrigatório em produção. |
| `DASHBOARD_SESSION_TTL_SECONDS` | Validade da sessão BFF (padrão `900`). |
| `PRIVACY_HASH_PEPPER` | Pseudonimização em auditoria/lápides; obrigatório em produção. |
| `FUNNEL_CONFIG` | Caminho alternativo para o JSON de configuração. |
| `COMMERCIAL_WEBHOOK_URL` | Destino da notificação comercial. Sem valor, a fila fica pendente. |
| `COMMERCIAL_WEBHOOK_TOKEN` | Token Bearer opcional do webhook. |
| `WEBHOOK_TIMEOUT_SECONDS` | Timeout do webhook (padrão `5`). |
| `RATE_LIMIT_ENABLED` | `false` desliga o limite por IP (padrão `true`). |

## Executar

```bash
.venv/bin/python -m app.migrate
.venv/bin/python -m app.bootstrap
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Abra `http://localhost:8000/` para a landing. O OpenAPI fica em `/docs`.

Para atualizar a configuração após editar `config/funnel.json`:

```bash
.venv/bin/python -m app.bootstrap --force
```

Para reverter a última migração:

```bash
.venv/bin/python - <<'PY'
from app.migrate import rollback_last
from app.settings import Settings
print(rollback_last(Settings.from_env().database_url))
PY
```

## API

`POST /v1/captures` exige `Idempotency-Key`. Exemplo:

```bash
curl -i -X POST http://localhost:8000/v1/captures \
  -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{
    "occurred_at": "2026-12-22T12:00:00Z",
    "landing_page_slug": "autonomo",
    "visit_id": "3f4e2c1a-5b6d-4e8f-9a0b-1c2d3e4f5a6b",
    "nome": "Ana Souza",
    "contato": "ana@example.com",
    "empresa": "Ana Servicos",
    "segmento": "autonomo",
    "service_type_slug": "eletricista",
    "porte_equipe": 1,
    "consent": {
      "accepted": true,
      "version": "2026-12-22.v1",
      "purposes": ["atendimento", "material_gastos"]
    },
    "attribution": {
      "utm_source": "instagram",
      "utm_medium": "organic",
      "utm_campaign": "campanha-outubro",
      "utm_content": "autonomo-a"
    }
  }'
```

Respostas: `201 CAPTURE_CREATED`, `200 CAPTURE_DUPLICATE`, `400 INVALID_IDEMPOTENCY_KEY`, `422 VALIDATION_ERROR`, `409 IDEMPOTENCY_KEY_REUSE` ou `IDEMPOTENCY_IN_PROGRESS`, `429 RATE_LIMITED`.

`POST /v1/events` usa o mesmo cabeçalho e aceita `landing_view` ou `form_start`. A landing envia esses eventos automaticamente, com a visita mantida em `sessionStorage` e nenhum cookie.

A política de idempotência publicada no OpenAPI usa `CAPTURE_KEY_TTL_HOURS` e fingerprint SHA-256 do JSON canônico dos campos normalizados, sem `occurred_at` nem a própria chave.

## Dashboard MVP

O painel fica em `http://localhost:8000/dashboard`. Ele consome somente a API local, não usa pixel, cookies de terceiros, webfonts externas nem biblioteca de gráficos. As cinco visões são `visao-geral`, `publicacoes-campanhas`, `landing-pages`, `leads-vendas` e `lembretes-manutencao`.

### Autenticação e papéis

O modo padrão valida o access token OIDC com `OIDC_ISSUER`, `OIDC_AUDIENCE` e `OIDC_JWKS_URL` (RS256). O provedor definido é Cloudflare Access. O `sub` do token precisa existir em `app_user` com `ativa = true`, e o papel da tabela é a autoridade final. Por padrão `DASHBOARD_ROLES_CLAIM_REQUIRED=true`, o papel também precisa estar no claim `DASHBOARD_ROLES_CLAIM` (padrão `realm_access.roles`); quando o IdP não emite grupos (caso do IdP padrão Cloudflare, onde `groups` reflete apenas grupos do IdP), o deploy pode definir `DASHBOARD_ROLES_CLAIM_REQUIRED=false` e a admissão fica na policy do Access, mantendo `app_user` como autoridade. Divergência de claim, quando presente, continua sendo recusada. `DASHBOARD_AUTH_MODE=dev` + `DASHBOARD_DEV_SUBJECT=demo-admin` funciona **somente** com `ENVIRONMENT=development|dev|local|test`: fora disso a aplicação falha na inicialização. Em produção, a configuração OIDC incompleta também encerra a subida com erro explícito.

O painel troca o token por uma sessão opaca em `POST /v1/auth/session`. O token não fica em Web Storage; o cookie `sitos_dashboard_session` é `HttpOnly`, `Secure` em produção, `SameSite=Strict`, com validade curta. Escritas com cookie exigem `X-CSRF-Protection: 1`. O log de inicialização registra apenas `environment` e `auth_mode`.

| Papel | Visões liberadas | Dados individualizados |
| --- | --- | --- |
| `admin` | todas | sim |
| `comercial` | visão geral e leads/vendas | somente leads atribuídos ao próprio `sub` |
| `conteudo` | visão geral e publicações/campanhas | não |
| `landing` | visão geral e landing pages | não |
| `produto` | visão geral e lembretes/manutenção | não |
| `privacidade` | rotas `/v1/privacy/*` | somente dados do titular sob pedido |

### Consulta e exportação

```bash
curl -H "Authorization: Bearer $TOKEN" \
  'http://localhost:8000/v1/dashboard/visao-geral?from=2026-12-01&to=2026-12-14'

curl -H "Authorization: Bearer $TOKEN" \
  'http://localhost:8000/v1/dashboard/visao-geral/export?from=2026-12-01&to=2026-12-14' \
  -o dashboard-geral.csv
```

Filtros opcionais: `campaign_slug`, `post_shortcode`, `landing_page_slug`, `utm_content`, `segmento`, `service_type_slug`, `origem`, `responsavel_id` e `etapa`. O CSV usa UTF-8, CRLF, aspas escapadas e neutraliza valores que começam com `=`, `+`, `-` ou `@`. Cada linha traz `window_start`, `window_end`, `generated_at`, `numerador`, `denominador`, `janela`, `status`, `origem` e `coletado_em` quando aplicável — os mesmos valores da resposta JSON.

Toda taxa mostra numerador, denominador e janela. Com denominador zero o valor é `—`; abaixo de `MIN_DENOMINATOR` aparece `inconclusivo`. As janelas de conversão usam `FUNNEL_CONVERSION_WINDOW_DAYS`; ambos são configuráveis em `config/funnel.json` e têm valores preliminares de 14 dias e 30 respectivamente, ainda sujeitos à decisão DC-12.

Snapshots de Insights são importados manualmente e nunca somados:

```bash
curl -X POST http://localhost:8000/v1/instagram-metrics \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"post_shortcode":"DASH001","origem":"insights","coletado_em":"2026-12-07T12:00:00Z","alcance":1000,"impressoes":3000,"cliques_link":120}'
```

`origem=insights` significa transcrição manual do Meta Insights, não integração com a API do Meta. Eventos commercial e de produto entram por `POST /v1/dashboard/events` com `Idempotency-Key`; o tipo define o papel necessário. Cliques importados são exibidos ao lado das visitas reais como indicador **não causal**.

### Direitos do titular (LGPD)

Rotas autenticadas com o papel `privacidade`:

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST \
  -H 'Content-Type: application/json' \
  -d '{"lead_id":"...","tipo":"revogacao"}' \
  https://<dominio>/v1/privacy/requests

curl -H "Authorization: Bearer $TOKEN" -X POST \
  -H 'Content-Type: application/json' \
  -d '{"finalidades":["contato_comercial"]}' \
  https://<dominio>/v1/privacy/leads/<lead_id>/consents/revocation

curl -H "Authorization: Bearer $TOKEN" -X DELETE \
  https://<dominio>/v1/privacy/leads/<lead_id>
```

Também há `PATCH /v1/privacy/leads/{lead_id}` para correção, `GET /v1/privacy/leads/{lead_id}/portability` para portabilidade, `GET /v1/privacy/requests` e `GET /v1/privacy/audit`. A eliminação remove lead, consentimentos, eventos, capture requests, notificações e registros derivados na mesma transação; grava auditoria sem PII e uma lápide pseudônima. Política de retenção e procedimento pós-restauração: `docs/privacidade-retencao.md`.

### Banco com menor privilégio

`scripts/database_roles.sql` cria `sitos_app` (DML, sem DDL) e `sitos_migrator` (migrações). `scripts/check_db_privileges.sql` gera a evidência de grants. Detalhes em `docs/operacao-segura.md`.

### Dados de exemplo

Depois de `app.migrate` e `app.bootstrap --force`:

```bash
.venv/bin/python scripts/seed_dashboard_sample.py
```

O script é idempotente e cria cinco usuários (`demo-admin`, `demo-conteudo`, `demo-landing`, `demo-comercial`, `demo-produto`), campanha, post, três leads (dois atribuídos a `demo-comercial` e um a `demo-admin`), eventos, snapshots de Insights e uma regra de manutenção fictícia com `X=30` e `R=5` apenas para demonstração. Use o período `2026-12-01` a `2026-12-14`. Em modo `dev`, defina `DASHBOARD_DEV_SUBJECT` para um desses subjects; em produção, o IdP deve emitir o `sub` correspondente.

## Notificação comercial

A captura grava uma linha em `commercial_notification` na mesma transação do lead, consentimento e eventos. O despacho é feito fora da transação:

```bash
COMMERCIAL_WEBHOOK_URL='https://interno.sitos/lead' \
COMMERCIAL_WEBHOOK_TOKEN='...' \
.venv/bin/python -m app.notify --once
```

Fora de `BUSINESS_HOURS` (`America/Sao_Paulo`, `SEG-SEX 09:00-18:00`), a notificação vira `agendada` com `enviar_apos`. Sem `COMMERCIAL_WEBHOOK_URL`, permanece `pendente`; nenhum segredo fica no código. Falhas gravam apenas códigos estáveis (`WEBHOOK_HTTP_<status>`, `WEBHOOK_NETWORK_ERROR`, `WEBHOOK_TIMEOUT`, `WEBHOOK_FAILED`); detalhes ficam em log restrito.

## Testes

```bash
.venv/bin/python -m pytest -q
node --check web/app.js
node --check web/dashboard.js
```

A suíte cobre retry com a mesma chave, deduplicação por e-mail, campos inválidos, telefone PT-BR, ausência de consentimento, reuso de chave com payload diferente, persistência da atribuição, eventos de landing, configuração explícita, ausência de recursos de terceiros na landing, fórmulas e coortes das cinco visões, filtros, janela de conversão, separação de papéis, consistência do CSV, endpoints do dashboard, revogação/correção/portabilidade/eliminação, auditoria, guarda de ambiente, request ID gerado no servidor, charset de `utm_content`, limite de corpo em streaming, sessão BFF/CSRF e códigos de erro do webhook.

## Pendências de decisão externa

- Texto jurídico assinado e encarregado formal da política de privacidade; a URL `https://sitos.digital/privacidade` e o contato `https://sitos.digital/contato` já foram definidos.
- Identidade do responsável comercial e endpoint/credenciais do webhook.
- Valores reais de `X` por tipo de serviço; hoje `null` até configuração pelo profissional.
- Arquivo definitivo da planilha de gastos e evidência real do fluxo de roteamento/lembrete.
- Domínio, hospedação, evidência de HTTPS/HSTS, criptografia em repouso e política operacional de backup: responsável definido no agente Engenheiro DevOps, com ativação em SIT-20 e evidências em SIT-21.
- Cloudflare Access: `issuer`, `audience`, JWKS e mapeamento final dos papéis no dashboard, a entregar em SIT-21.
- Confirmação de `FUNNEL_CONVERSION_WINDOW_DAYS` e `MIN_DENOMINATOR` (DC-12); os valores atuais são preliminares.
- Telemetria real de manutenção: sem ela, a visão 5 informa "sem telemetria" em vez de exibir zeros enganosos.
