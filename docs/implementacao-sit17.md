# Implementação — SIT-17

## Rotas e serviços

- `app/privacy.py`: serviço de direitos do titular — registro de pedido, revogação, correção, portabilidade, eliminação, auditoria e reaplicação tombstones. CLI: `python -m app.privacy --reapply-tombstones`.
- `app/main.py`: rotas `/v1/privacy/*`, troca de token OIDC por sessão em `/v1/auth/session`, logout, `request_id` gerado no servidor e middleware de limite de corpo.
- `app/repository.py`: `revogado_em` por finalidade, `has_consent` por subconjunto ativo, pseudônimo HMAC, eliminação transacional em cascata, lápides e auditoria.
- `app/auth.py` / `app/session.py` / `app/settings.py`: guarda de ambiente, OIDC obrigatório em produção, cookie assinado HttpOnly/Secure/SameSite, CSRF em escritas via cookie.
- `app/attribution.py` / `web/app.js`: `utm_content` com regex `^[a-z0-9][a-z0-9_-]{0,79}$` no cliente e no servidor.
- `app/notifications.py`: códigos de erro estáveis no lugar de texto livre de exceção no banco.
- `migrations/0002_privacy.sql`: `privacy_request` sem PII em `notas`, `lead_id` anulável, `titular_hash`, `resultado`, `privacy_audit_log` e `privacy_tombstone`.
- `web/dashboard.js` / `web/dashboard.html`: token trocado por cookie BFF; fim do uso de `sessionStorage` para o token.
- `config/funnel.json` / `web/privacidade.html`: URL canônica `https://sitos.digital/privacidade` e canal público `https://sitos.digital/contato`.

## Testes

- `tests/test_privacy.py`: revogação, bloqueio de reativação, correção, portabilidade, eliminação, papel `privacidade` e auditoria.
- `tests/test_security_hardening.py`: guarda de ambiente, OIDC, segredos, sessão, CSRF, request ID, charset UTM, limite de streaming e códigos de webhook.
- `tests/test_privacy_integration.py`: PostgreSQL 16 — SQL de eliminação, ausência em JSON/CSV e reaplicação após restauração.

## Operação

- `scripts/database_roles.sql` e `scripts/check_db_privileges.sql`: usuário `sitos_app` sem DDL/superusuário e evidência de grants.
- `requirements.lock.txt` e `.github/workflows/sca.yml`: instalação por hashes, `pip-audit` e testes no CI.
- Documentos de retenção, operação segura e evidências na issue.
- Decisões de 2026-12-22 aplicadas: Cloudflare Access como provedor OIDC e prazos de retenção aprovados. Agente Engenheiro DevOps criado como responsável de infraestrutura; ativação em SIT-20 e evidências em SIT-21.
