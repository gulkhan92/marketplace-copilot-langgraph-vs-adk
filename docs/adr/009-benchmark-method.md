# ADR 009: Benchmark method

Status: accepted (Phase 8)

## Context

The plan asks for a harness that compares the two frameworks with automatic metrics, a scorecard
and a report, and for conclusions that are evidence-backed and not a single declared winner. The
measurements need a real model server and a reviewed golden set, which a build machine without
them cannot produce, while the harness, the scorecard and the footprint can be built and verified
now.

## Decisions

1. **Separate the harness from the measurement.** `make bench-report` always works: with no stored
   results it writes a report whose results sections say "not measured", and the footprint and the
   scorecard (computed from the repository) are still real. Numbers appear only after `make bench`.
2. **A stand-in run is labelled.** `--stub` uses a scripted oracle model. The results file, the
   report banner and `latest.json` carry `kind: "stub"`, and the report says it is not a
   measurement. The public website must not present such a payload as a result.
3. **Bootstrap over questions.** The unit of resampling is the question, not the run, because
   repetitions of a question are not independent. Latency percentiles use all runs.
4. **Same model client for both adapters.** Temperature, seed and thinking mode are applied by one
   wrapper around the shared client, so the comparison does not depend on how each framework passes
   sampling parameters. The cost is that ADK's LiteLLM path is not measured.
5. **Faults wrap the shared pipeline.** The model client and the tool environment are wrapped, so
   both adapters face identical faults, and outcomes are classified from the normalized result.
6. **The scorecard is data with validation.** Scores, justifications and evidence live in YAML with
   a loader that rejects missing evidence and nonexistent evidence paths. Weights are separate and
   equal by default. The report prints the weighted totals next to the statement that they depend
   on the weights.
7. **No overall winner.** The report lists the metrics where the intervals do not overlap and
   states that the others show no detectable difference at the sample size. The scorecard average
   is shown with its weights and is not a verdict.

## Consequences

- The first real run must be made with `make bench` on the target machine, with the golden set
  reviewed, before any figure is quoted.
- The fault suite found a defect in the LangGraph adapter (a crashed only worker ended the run with
  no answer). It was fixed and recorded in `docs/LANGGRAPH.md`. A stand-in model is enough to expose
  orchestration defects of this kind, and it says nothing about model quality.
- The qualitative scores are one author's judgement. Anyone can change them and the weights, and the
  report is regenerated.
