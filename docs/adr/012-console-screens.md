# ADR 012: Copilot, lab, administration and settings screens

Status: accepted (Phase 11)

## Context

The copilot streams typed events from two frameworks, administrators manage accounts, and the lab must show benchmark
evidence without claiming more than exists. No model server or golden question set is available in the repository.

## Decisions

1. **Stream with `fetch`, parse incrementally, fold with a pure reducer.** Every state of a run is a value, so the loading, error,
   refused, retry, fallback, stopped and disconnected states are unit tested and designed rather than incidental.
2. **Recover from the server, not from the client.** A lost connection asks for the stored conversation; a run that was still
   streaming cannot be resumed and the page says so.
3. **Render answers as text.** Markdown without an HTML plugin, restricted links, no images.
4. **Redact SQL in the API**, not in the page, for roles that do not work with the data.
5. **A scripted stand-in model for demos and browser tests**, labeled as such in every run, running the real adapters, tools and
   database. It is not used by the test suites of the packages and is never presented as a measurement.
6. **The lab reports what is missing.** Without the golden set it cannot show questions or start a run, and says so; scorecard
   weights are the reader's, and no winner is declared.
7. **Password change under `/auth`**, because the refresh cookie path decides which session may be kept.

## Consequences

* The complete flow can be demonstrated and tested without a GPU, but answer quality on a real model is unverified here.
* Model settings are read-only: changing them means editing the environment and restarting.
