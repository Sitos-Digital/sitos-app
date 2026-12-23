# Operação segura — SIT-17

## Autenticação do dashboard e das rotas de privacidade

- `ENVIRONMENT` diferencia desenvolvimento (`development`, `dev`, `local`, `test`, `testing`) de produção. Qualquer outro valor é tratado como produção.
- `DASHBOARD_AUTH_MODE=dev` **falha na inicialização** fora de desenvolvimento. Em produção, `DASHBOARD_AUTH_MODE=oidc` exige `OIDC_ISSUER`, `OIDC_AUDIENCE` e `OIDC_JWKS_URL`; tokens RS256 são validados quanto a assinatura, `iss`, `aud`, `exp` e `sub`.
- Provedor definido: **Cloudflare Access**. Para a integração OIDC SaaS, o DevOps deve informar `OIDC_ISSUER=https://<team>.cloudflareaccess.com/cdn-cgi/access/sso/oidc/<client-id>`, `OIDC_JWKS_URL=https://<team>.cloudflareaccess.com/cdn-cgi/access/sso/oidc/<client-id>/jwks` e `OIDC_AUDIENCE=<AUD do aplicativo>`, sem publicar segredos. A aplicação valida o access token enviado como `Authorization: Bearer`; o uso direto do cabeçalho `Cf-Access-Jwt-Assertion` exigiria adaptação específica e não faz parte desta entrega.
- O `sub` do token precisa existir em `app_user` com `ativa = true`; o papel da tabela `app_user.role` é a autoridade final de autorização. Por padrão (`DASHBOARD_ROLES_CLAIM_REQUIRED=true`), o claim configurado em `DASHBOARD_ROLES_CLAIM` (padrão `realm_access.roles`) precisa existir e conter o papel da tabela. Se o IdP não enviar grupos, o deploy pode definir `DASHBOARD_ROLES_CLAIM_REQUIRED=false`: o token continua obrigatório e válido perante `OIDC_ISSUER`, `OIDC_AUDIENCE` e JWKS, e a admissão fica a cargo da policy do Cloudflare Access; quando o claim vier preenchido, a divergência continua sendo recusada.
- Mapeamento de papéis no Cloudflare Access: `admin`, `comercial`, `conteudo`, `landing`, `produto` e `privacidade`. No OIDC SaaS, o scope `groups` reflete **grupos do IdP**, não os Access Groups; o IdP padrão `cloudflare` não fornece claim de grupos. Configure `DASHBOARD_ROLES_CLAIM=groups` quando houver um IdP com grupos; sem esse IdP, use `DASHBOARD_ROLES_CLAIM_REQUIRED=false` explicitamente (adaptação registrada em SIT-21) e mantenha `app_user` como autoridade final. O papel `privacidade` é o único autorizado nas rotas `/v1/privacy/*`.
- O painel troca o access token por uma sessão opaca assinada em `POST /v1/auth/session`. O token OIDC não é gravado em `sessionStorage`; o cookie `sitos_dashboard_session` é `HttpOnly`, `Secure` em produção, `SameSite=Strict` e expira em `DASHBOARD_SESSION_TTL_SECONDS` (padrão 900). Requisições que usam o cookie em métodos de escrita exigem `X-CSRF-Protection: 1`.
- `DASHBOARD_SESSION_SECRET` e `PRIVACY_HASH_PEPPER` são obrigatórios em produção e devem vir do cofre de segredos. Nunca aparecem em código, logs, comentários ou URLs.
- O modo efetivo (`environment` e `auth_mode`) é registrado no log de inicialização, sem segredos.

## Banco de dados

- Execute `scripts/database_roles.sql` como administrador. A aplicação usa `sitos_app`, sem `SUPERUSER`, `CREATEDB`, `CREATEROLE`, `INHERIT` ou `CREATE` no schema.
- Migrações e seed usam `sitos_migrator`, uma identidade separada. `DATABASE_URL` da aplicação aponta para `sitos_app`; a URL de migração fica apenas no cofre/pipelines administradas.
- `scripts/check_db_privileges.sql` produz a evidência de papéis e grants. O teste negativo `DROP TABLE lead;` com a URL da aplicação deve falhar.
- Restrinja o acesso de rede ao cluster ao CIDR da aplicação e da pipeline de migração. Não reutilize a credencial de exemplo do README local.

## Trânsito, repouso e backup

A aplicação não termina TLS: o ingress/proxy deve fazer terminação TLS, redirecionar HTTP→HTTPS e emitir HSTS. Evidência exigida antes da publicação:

1. Configuração do ingress com o certificate manager e política HSTS (`max-age>=31536000; includeSubDomains`) — a ser anexada pelo responsável de infraestrutura.
2. Resultado de teste externo de TLS, por exemplo `curl -Iv https://<dominio>/healthz` e `openssl s_client -connect <dominio>:443 -servername <dominio>`, sem alertas de certificado.
3. Criptografia em repouso e backups: o projeto Neon `Sitos` (`frosty-sea-36304846`) roda PostgreSQL 18 em `aws-sa-east-1`; o provedor aplica AES-256 em repouso e SSE com chaves gerenciadas nos backups. O bucket/arquivo de backup operacional é cifrado pelo próprio pipeline com GPG `AES256` antes de sair do processo de dump.
4. Política de backup com retenção máxima de 35 dias: o plano Neon `Free` não habilita `backup_schedule` (`GET` retorna `schedule=[]` e `PUT` retorna "backup schedule creation is not enabled for this project"); snapshots manuais têm expiração máxima de 35 dias e o pipeline usa `scripts/backup_pg_dump.sh` para dump diário cifrado + rotação comprovada por `scripts/verify_backup_retention.sh` (ver `docs/privacidade-retencao.md`).

### Backup operacional (Neon Free)

```bash
export DATABASE_URL='<dsn lido do cofre>'
export BACKUP_DIR='/var/backups/sitos'
export BACKUP_PASSPHRASE_FILE='/run/secrets/backup_passphrase'
export BACKUP_RETENTION_DAYS=35
scripts/backup_pg_dump.sh
scripts/verify_backup_retention.sh
```

Executar diariamente (cron/systemd) no host de backup. O script grava primeiro em `.tmp`, cifra com `gpg --symmetric --cipher-algo AES256`, publica atomicamente com `mv` e remove qualquer `sitos-*.dump.gpg` com mais de 35 dias (`-mmin +50400`). `BACKUP_RETENTION_DAYS` é limitado a 1–35. A senha do backup fica fora do repositório e do dump, somente no cofre/arquivo de segredo do host.

Estes itens dependem de ambiente implantado e não podem ser comprovados pelo repositório. O responsável definido é o agente **Engenheiro DevOps** (`1b7449e1-a65f-4a0e-a01d-42d1ff0c8b75`); sua ativação acompanha SIT-20 e as evidências devem ser entregues em SIT-21. Até lá, a publicação continua bloqueada.

## Segredos

| Variável | Uso |
| --- | --- |
| `DATABASE_URL` | conexão da aplicação com `sitos_app` |
| `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`, `DASHBOARD_ROLES_CLAIM`, `DASHBOARD_ROLES_CLAIM_REQUIRED` | validação do token e mapeamento de papéis (claim obrigatório por padrão; só desative explicitamente sem IdP com grupos) |
| `DASHBOARD_SESSION_SECRET` | assinatura do cookie de sessão |
| `PRIVACY_HASH_PEPPER` | pseudonimização de titulares em auditoria/lápides |
| `COMMERCIAL_WEBHOOK_URL`, `COMMERCIAL_WEBHOOK_TOKEN` | notificação comercial |
| `ENVIRONMENT`, `DASHBOARD_AUTH_MODE`, `DASHBOARD_DEV_SUBJECT` | perfil de execução (somente `dev` permite o último) |

Valores devem ser injetados pelo cofre da plataforma no deploy. Não persistir `.env` no repositório. Erros de webhook gravam apenas códigos estáveis (`WEBHOOK_HTTP_<status>`, `WEBHOOK_NETWORK_ERROR`, `WEBHOOK_TIMEOUT`, `WEBHOOK_FAILED`); detalhes ficam em log restrito.

## Dependências

`requirements.lock.txt` fixa versões com hashes SHA-256. Instalação reprodutível:

```bash
.venv/bin/python -m pip install --require-hashes -r requirements.lock.txt
```

O CI executa `pip-audit -r requirements.lock.txt` antes de publicar imagem.

## Validação local

```bash
.venv/bin/python -m pytest -q
node --check web/app.js
node --check web/dashboard.js
```
