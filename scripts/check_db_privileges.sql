-- Evidência de menor privilégio. Execute com um administrador e com a URL da aplicação.
SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolinherit
FROM pg_roles
WHERE rolname IN ('sitos_app', 'sitos_migrator')
ORDER BY rolname;

SELECT table_name, string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges
FROM information_schema.role_table_grants
WHERE grantee = 'sitos_app'
GROUP BY table_name
ORDER BY table_name;

SELECT has_schema_privilege('sitos_app', 'public', 'CREATE') AS app_pode_criar_objetos;
SELECT has_table_privilege('sitos_app', 'schema_migration', 'INSERT') AS app_pode_alterar_migracoes;

-- Teste negativo (executar com DATABASE_URL da aplicação; deve falhar):
-- DROP TABLE lead;
