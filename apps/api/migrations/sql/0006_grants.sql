-- Privileges. Row Level Security policies are added in Phase 2.
GRANT SELECT ON ALL TABLES IN SCHEMA core, rag, analytics TO app_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO app_user;
REVOKE UPDATE, DELETE, TRUNCATE ON app.audit_log FROM app_user;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA app TO app_user;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO agent_ro;
GRANT CREATE ON SCHEMA lg, adk TO app_user;
