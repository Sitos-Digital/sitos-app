# Privacidade, retenção e exclusão — funil Sitos

Documento operacional de SIT-17. A URL pública da política (`https://sitos.digital/privacidade`) e o canal público de contato (`https://sitos.digital/contato`) foram informados pelo solicitante em 2026-12-22. Não foram informados encarregado nomeado nem texto jurídico assinado; este documento descreve o comportamento **implementado no sistema** e não substitui a política legal aprovada.

## Publicação e titular

- Política de privacidade: `https://sitos.digital/privacidade`.
- Canal público de contato para exercício de direitos: `https://sitos.digital/contato`.
- Encarregado: não informado; o canal público é a via designada para solicitações.

## Finalidades e base

| Finalidade | Uso | Base registrada |
| --- | --- | --- |
| `atendimento` | responder à consulta enviada na landing | procedimentos preliminares de contrato / consentimento registrado |
| `material_gastos` | entregar a planilha de organização de gastos | consentimento registrado |
| `contato_comercial` | contato posterior opcional | consentimento opcional, revogável por finalidade |

O formulário coleta um único canal de contato. UTMs são limitadas a `utm_source`, `utm_medium`, `utm_campaign` e `utm_content`; `utm_content` aceita somente `^[a-z0-9][a-z0-9_-]{0,79}$`.

## Rotas operacionais

Todas exigem token OIDC (ou sessão BFF) e o papel `privacidade` em `app_user`:

| Método | Rota | Efeito |
| --- | --- | --- |
| `POST` | `/v1/privacy/requests` | registra `privacy_request` |
| `GET` | `/v1/privacy/requests[?lead_id=]` | consulta pedidos |
| `POST` | `/v1/privacy/leads/{lead_id}/consents/revocation` | escreve `revogado_em`, cria linha ativa sem a finalidade revogada e impede que nova captura a registre novamente |
| `PATCH` | `/v1/privacy/leads/{lead_id}` | corrige nome/e-mail/telefone/empresa |
| `GET` | `/v1/privacy/leads/{lead_id}/portability` | exporta lead, consentimentos e eventos em JSON |
| `DELETE` | `/v1/privacy/leads/{lead_id}` | elimina lead e todos os registros derivados |
| `GET` | `/v1/privacy/audit` | consulta auditoria sem PII |

`has_consent` considera somente consentimentos com `revogado_em IS NULL` e exige que **todas** as finalidades pedidas estejam ativas. A revogação é por finalidade: as demais finalidades permanecem em uma nova linha de `consent_log`.

## Eliminação e propagação

A eliminação é física e transacional. Na mesma transação:

1. `privacy_request`: `lead_id` passa a `NULL`, `titular_hash` recebe pseudônimo HMAC-SHA256, `status = concluido`, `resultado = ELIMINADO` e `notas = NULL`.
2. `reminder`, `maintenance_rule`, `service_order`, `maintenance_config`, `opportunity`, `commercial_notification`, `event`, `capture_request`, `consent_log` e `lead`: linhas associadas ao lead e ao mesmo `visit_id` são removidas.
3. `privacy_audit_log`: registra `LEAD_ELIMINADO` com ator, `titular_hash`, pedido e códigos de motivo — sem nome, e-mail, telefone ou texto livre.
4. `privacy_tombstone`: guarda apenas o pseudônimo, a data e o código do motivo para reaplicação em backup.

CSV não existe como arquivo no servidor: é gerado sob demanda a partir das mesmas consultas. Após a eliminação, o lead não aparece em `/v1/dashboard/leads-vendas`, no CSV, nem em qualquer tabela derivada. Downloads já feitos fora da aplicação não podem ser apagados por esta rotina; o procedimento interno deve determinar sua destruição e revogar acessos.

`notas` em `privacy_request` possui constraint `IS NULL`: pedidos não aceitam texto livre, evitando PII ou detalhes de infraestrutura nessa coluna.

## Retenção

| Registro | Retenção operacional |
| --- | --- |
| Lead e consentimento ativo | até a conclusão da finalidade, revogação ou eliminação; sem prazo comercial automático além do necessário ao atendimento |
| Lead não qualificado | até 180 dias sem interação; após isso, eliminação por `RETENCAO_EXPIRADA` |
| Oportunidade e dados comerciais | enquanto houver relação ativa; após encerramento, 30 dias para fechamento de rotinas internas |
| Eventos, UTMs e notificações | enquanto o lead associado existir; eliminados junto com ele |
| `privacy_request` | 24 meses após `concluido_em`, para comprovação do atendimento; sem PII |
| `privacy_audit_log` e `privacy_tombstone` | 60 meses, para prestação de contas; somente pseudônimo e códigos |
| CSV exportado | não retido no servidor; cópias locais devem seguir a política de descarte da área |

Os prazos acima foram aprovados pelo solicitante em 2026-12-22. A aplicação registra o motivo `RETENCAO_EXPIRADA` e remove os dados em cascata quando a rotina operacional aplica a retenção; não há job automático de limpeza nesta entrega.

## Backups e restauração

Backups devem ser criptografados em repouso, com chave gerenciada e retenção máxima de 35 dias. Situação verificável do projeto Neon `Sitos` (`frosty-sea-36304846`, PostgreSQL 18, `aws-sa-east-1`, plano Free): histórico PITR de 6 h, `backup_schedule=[]` e um snapshot manual `sit21-restore-validation-2026-12-23` com expiração em 2027-01-22 (30 dias, dentro do teto). Como o plano Free não habilita schedules, a política operacional é o dump diário cifrado com `scripts/backup_pg_dump.sh`:

```bash
export DATABASE_URL='<dsn lido do cofre>'
export BACKUP_DIR='/var/backups/sitos'
export BACKUP_PASSPHRASE_FILE='/run/secrets/backup_passphrase'
export BACKUP_RETENTION_DAYS=35
scripts/backup_pg_dump.sh
scripts/verify_backup_retention.sh
```

O dump usa `pg_dump --format=custom`, cifra com `gpg --symmetric --cipher-algo AES256` e remove qualquer arquivo `sitos-*.dump.gpg` com mais de 35 dias. `scripts/verify_backup_retention.sh` falha se existir backup acima de 35 dias. Snapshots manuais adicionais no Neon devem ser criados com `expires_at` no máximo 35 dias após a criação.

O procedimento obrigatório após qualquer restauração:

Responsável pela evidência: agente Engenheiro DevOps, com ativação em SIT-20 e entrega em SIT-21.

```bash
export DATABASE_URL='...'            # URL do banco restaurado, fornecida pelo cofre
export PRIVACY_HASH_PEPPER='...'     # mesmo pepper usado nas eliminações
.venv/bin/python -m app.migrate
.venv/bin/python -m app.privacy --reapply-tombstones
```

Em seguida, verificar:

```sql
SELECT acao, count(*) FROM privacy_audit_log
WHERE acao = 'BACKUP_RESTAURADO_REAPLICADO' GROUP BY acao;
SELECT titular_hash FROM privacy_tombstone
WHERE reaplicado_em IS NULL;
```

Se restarem linhas em `privacy_tombstone` sem `reaplicado_em`, a restauração não foi concluída: o banco restaurado contém dados de titulares eliminados e **não pode voltar a receber tráfego**. O pepper de pseudonimização é segredo de infraestrutura: nunca rotacione sem um plano de reprocessamento das lápides.
