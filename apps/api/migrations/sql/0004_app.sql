CREATE TABLE app.roles (
    name        text PRIMARY KEY,
    description text NOT NULL);
INSERT INTO app.roles VALUES
    ('admin', 'Full access including user management and audit log'),
    ('analyst', 'All analytics, review search, copilot and framework lab'),
    ('seller', 'Own seller data only, copilot limited to own scope'),
    ('viewer', 'Read-only dashboards, no copilot');

CREATE TABLE app.users (
    user_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email         text NOT NULL,
    display_name  text NOT NULL,
    password_hash text NOT NULL,
    role          text NOT NULL REFERENCES app.roles,
    seller_id     text REFERENCES core.dim_seller,
    is_active     boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK ((role = 'seller') = (seller_id IS NOT NULL)));
CREATE UNIQUE INDEX ux_users_email ON app.users (lower(email));

CREATE TABLE app.refresh_tokens (
    token_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES app.users ON DELETE CASCADE,
    family_id   uuid NOT NULL,
    token_hash  text NOT NULL UNIQUE,
    expires_at  timestamptz NOT NULL,
    revoked_at  timestamptz,
    replaced_by uuid,
    created_at  timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_refresh_family ON app.refresh_tokens (family_id);

CREATE TABLE app.audit_log (
    audit_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts        timestamptz NOT NULL DEFAULT now(),
    actor_id  uuid,
    action    text NOT NULL,
    resource  text,
    detail    jsonb NOT NULL DEFAULT '{}',
    ip_hash   text);
CREATE INDEX ix_audit_ts ON app.audit_log (ts DESC);

CREATE FUNCTION app.audit_log_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'app.audit_log is append-only';
END $$;
CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON app.audit_log
    FOR EACH ROW EXECUTE FUNCTION app.audit_log_immutable();

CREATE TABLE app.conversations (
    conversation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES app.users ON DELETE CASCADE,
    title           text,
    created_at      timestamptz NOT NULL DEFAULT now());

CREATE TABLE app.messages (
    message_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES app.conversations ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    payload         jsonb NOT NULL DEFAULT '{}',
    created_at      timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_messages_conv ON app.messages (conversation_id, created_at);

CREATE TABLE app.agent_runs (
    run_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid REFERENCES app.conversations ON DELETE SET NULL,
    user_id         uuid REFERENCES app.users ON DELETE SET NULL,
    framework       text NOT NULL CHECK (framework IN ('langgraph', 'adk')),
    mode            text NOT NULL CHECK (mode IN ('A', 'B')),
    model           text NOT NULL,
    status          text NOT NULL,
    query           text NOT NULL,
    metrics         jsonb NOT NULL DEFAULT '{}',
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz);

CREATE TABLE app.agent_steps (
    step_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id     uuid NOT NULL REFERENCES app.agent_runs ON DELETE CASCADE,
    seq        integer NOT NULL,
    event_type text NOT NULL,
    node       text,
    payload    jsonb NOT NULL DEFAULT '{}',
    duration_ms integer,
    UNIQUE (run_id, seq));

CREATE TABLE app.benchmark_runs (
    benchmark_run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    framework        text NOT NULL,
    mode             text NOT NULL,
    model            text NOT NULL,
    split            text NOT NULL,
    temperature      real NOT NULL,
    config           jsonb NOT NULL DEFAULT '{}',
    started_at       timestamptz NOT NULL DEFAULT now(),
    finished_at      timestamptz);

CREATE TABLE app.benchmark_results (
    result_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    benchmark_run_id uuid NOT NULL REFERENCES app.benchmark_runs ON DELETE CASCADE,
    question_id      text NOT NULL,
    repetition       smallint NOT NULL,
    scores           jsonb NOT NULL,
    metrics          jsonb NOT NULL,
    trace            jsonb);

CREATE TABLE app.saved_views (
    view_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    uuid NOT NULL REFERENCES app.users ON DELETE CASCADE,
    name       text NOT NULL,
    page       text NOT NULL,
    filters    jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now());

CREATE TABLE app.feedback (
    feedback_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id      uuid NOT NULL REFERENCES app.agent_runs ON DELETE CASCADE,
    user_id     uuid REFERENCES app.users ON DELETE SET NULL,
    rating      smallint NOT NULL CHECK (rating IN (-1, 1)),
    reason      text,
    created_at  timestamptz NOT NULL DEFAULT now());

CREATE TABLE app.contact_requests (
    request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name       text NOT NULL,
    email      text NOT NULL,
    company    text,
    message    text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now());
