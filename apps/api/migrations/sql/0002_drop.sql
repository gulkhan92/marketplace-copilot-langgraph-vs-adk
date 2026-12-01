DROP TABLE IF EXISTS
    rag.intent_examples, rag.sql_examples, rag.review_sentiment,
    rag.review_topic_assignments, rag.review_topics, rag.review_chunks CASCADE;
DROP TABLE IF EXISTS
    app.contact_requests, app.feedback, app.saved_views, app.benchmark_results,
    app.benchmark_runs, app.agent_steps, app.agent_runs, app.messages, app.conversations,
    app.audit_log, app.refresh_tokens, app.users, app.roles CASCADE;
DROP FUNCTION IF EXISTS app.audit_log_immutable();
