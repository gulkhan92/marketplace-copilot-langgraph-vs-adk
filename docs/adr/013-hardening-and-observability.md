# ADR 013: Hardening, observability and resilience

Status: accepted (Phase 12)

## Context

The application works end to end. Phase 12 has to make it safe to run and possible to diagnose:
a security review, signals that find one request across the API, the agents and the database,
behaviour when a dependency fails, a measured capacity, and gates that keep these properties.
The deployment is a single machine with one local model server, so the choices favour parts that
need no extra service.

## Decisions

1. **One trace id per request, carried by context variables.** The id is the caller's W3C
   `traceparent` trace id when valid, else random. It is bound to the log context, copied into
   worker threads by the standard library, written into the database session name
   (`application_name`, transaction local) and set on spans. No service is needed to follow a
   request with `grep` and `pg_stat_activity`.
2. **Metrics are a small in-process registry rendered as Prometheus text** instead of a client
   library: counters and histograms with labels, about 100 lines, thread safe, used by the API and
   by the agent core. The endpoint is off by default, protected by a token, absent from the API
   schema, and mandatory to protect in production. Route labels are templates, so a scan cannot
   create series.
3. **Spans use the OpenTelemetry API, which is a no-op until an SDK is installed.** Export is an
   optional extra (`tracing`) configured by the standard environment variables. The API library is
   the only new required dependency. Spans and labels carry names, roles, counts and durations,
   never text of questions or SQL parameters, and a test checks it.
4. **Instrument the shared layer, not each framework.** Model calls and tools are instrumented
   once in `agent_core` (`InstrumentedChat`, `traced_tool`), so LangGraph and ADK produce the same
   signals. ADK also emits its own spans when an SDK is configured.
5. **The model server is optional for readiness.** `ready` reports it but does not depend on it;
   Copilot admission checks a cached probe and answers 503 `llm-unavailable` before storing
   anything; the page shows the state and checks again by itself. Dashboards never depend on it.
6. **Every wait has a bound, and the failure has a name.** Statement timeout, pool timeout and
   connect timeout are settings; a cancelled statement is a 504, a lost connection or a full pool
   a retryable 503, each with a problem type and `Retry-After` where it helps.
7. **Production refuses to start when the database is unreachable or not migrated**, and with an
   unprotected metrics endpoint. Other environments log the problem and start, so the health and
   documentation endpoints stay reachable for diagnosis.
8. **The security suite uses a hostile model.** A scripted model that obeys every attack tests
   the defences instead of the model, which makes the result repeatable. The cost is that it says
   nothing about how a real small model behaves, and the documentation says so.
9. **bandit runs with a baseline.** The 41 findings of string built SQL were reviewed one by one
   and recorded; a new one fails the build. A blanket skip of the rule would hide the next real
   injection.
10. **Content Security Policy with strict scripts and inline styles.** Two libraries add
    `<style>` elements at run time; scripts remain `'self'` only. A browser test fails on any
    violation, so the policy cannot drift from what the application does.
11. **Gates are numbers in configuration:** coverage thresholds in `pyproject.toml` and
    `vite.config.ts`, the bundle budget in `bundle-budget.json`, the latency budget in the load
    test script. They fail the build; none is a recommendation.

## Alternatives considered

* `prometheus-client` and the OpenTelemetry SDK as required dependencies: more code and weight for
  a feature that is off by default.
* A nonce based style policy: needs a server that renders the page, and the application is a
  static single page build.
* Failing readiness when the model server is down: a restart loop or a removed instance for a
  problem that does not affect most of the product.
* Skipping the string built SQL rule in bandit: simpler, but silent.

## Consequences

* A failed model server never takes down the dashboards, and the page says what is wrong.
* Metrics reset on restart and are per process. With several workers each reports its own values.
* Inline styles stay allowed. Removing them needs replacing or patching the two libraries.
* The coverage gate measures the services and the agent core. The API routers and the frontend
  pages are covered by tests that call them, but are not part of the backend threshold.
* The continuous integration workflow was written but has not run on a hosted runner: its first
  run may need small corrections (see `docs/SECURITY.md`, open items).
