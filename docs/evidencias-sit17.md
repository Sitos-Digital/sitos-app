# Evidências — SIT-17

Validação executada neste workspace antes da verificação independente (SIT-18). Nenhuma evidência aqui autoriza publicação.

## Decisões recebidas em 2026-12-22

- Provedor OIDC: **Cloudflare Access**. `issuer`, `audience`, JWKS e o mapeamento final dos papéis devem ser fornecidos pelo DevOps em SIT-21; nenhum segredo foi informado.
- Política pública: `https://sitos.digital/privacidade`. Canal público de contato: `https://sitos.digital/contato`. Não foi informado encarregado nomeado nem texto jurídico assinado.
- Retenção aprovada: 180 dias sem interação para lead não qualificado; 24 meses para pedidos de privacidade; 60 meses para auditoria; 35 dias para backups.
- Infraestrutura: agente **Engenheiro DevOps** criado (`1b7449e1-a65f-4a0e-a01d-42d1ff0c8b75`) como responsável; ativação em SIT-20 e evidências em SIT-21.

## Código e testes

```text
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider
54 passed
node --check web/app.js
node --check web/dashboard.js
```

A suíte inclui 53 testes locais com repositório fake e 1 teste de integração com PostgreSQL 16 (`tests/test_privacy_integration.py`), pulado automaticamente quando `DATABASE_URL` não está definido.

Revalidação após as decisões de 2026-12-22, sem `DATABASE_URL` neste workspace: `53 passed, 1 skipped`. O teste de integração PostgreSQL 16 permanece registrado na execução anterior com banco temporário; `node --check web/app.js` e `node --check web/dashboard.js` também foram repetidos com sucesso.

## Integração PostgreSQL 16

Executado com banco temporário `postgres:16`:

- migrações `0001_init.sql` e `0002_privacy.sql` aplicadas; seed executado;
- lead de teste, consentimento, evento, `capture_request`, notificação comercial e oportunidade inseridos;
- `DELETE /v1/privacy/leads/{lead_id}` equivalente (`eliminate_lead`) executado com papel `privacidade`;
- contagens em `lead`, `consent_log`, `event`, `capture_request`, `commercial_notification` e `opportunity` = 0;
- `privacy_request.lead_id = NULL`, `status = concluido`, `resultado = ELIMINADO`, `titular_hash` preenchido;
- auditoria `LEAD_ELIMINADO` e lápide `privacy_tombstone` gravadas sem PII;
- lead ausente em `leads-vendas` (JSON e CSV) após eliminação;
- lead reinserido simulando restauração de backup e eliminado novamente por `app.privacy --reapply-tombstones`, com auditoria `BACKUP_RESTAURADO_REAPLICADO`.

## Dependências

```text
pip-compile --generate-hashes -r requirements.txt -o requirements.lock.txt
pip-audit -r requirements.lock.txt --disable-pip
No known vulnerabilities found
python -m pip install --require-hashes -r requirements.lock.txt
```

Versões corrigidas: `anyio 4.16.0`, `cryptography >=50,<52`, `pytest >=9.0.3,<10`, `fastapi 0.168.4`, `starlette 1.11.2`. O workflow `.github/workflows/sca.yml` reproduz instalação por hash, auditoria e testes.

## Menor privilégio no banco

`scripts/database_roles.sql` aplicado em banco temporário. Saída verificada:

```text
roles [('sitos_app', False, False, False, False), ('sitos_migrator', False, False, False, False)]
app_can_create False
app_can_migrate_table False
DROP_TABLE_DENIED_OK
```

Ou seja: sem `SUPERUSER`, `CREATEDB`, `CREATEROLE`, `INHERIT`, sem `CREATE` no schema e sem acesso de escrita em `schema_migration`; `DROP TABLE lead` com `SET ROLE sitos_app` foi negado.

## Pendências externas

Não há evidência de ambiente implantado para: valores e mapeamento final do Cloudflare Access; texto jurídico assinado e encarregado formal; TLS/HSTS, criptografia em repouso e backup gerenciado. Esses pontos estão acompanhados em SIT-20 e SIT-21; nenhuma credencial foi solicitada em comentário. A publicação depende também da verificação independente em SIT-18.
