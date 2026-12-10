# Model bake-off

Status: **harness built and verified, not yet run on real models.** The run needs the local MLX
server with the candidate models downloaded and the golden question set generated from the real
dataset (`make data-download data-load data-eval`). Neither exists in the environment where Phase 4
was built, so this document contains no measured model results. The default model stays the
plan's provisional choice until the run is done (ADR 006).

## Candidates

| Label | Model |
|---|---|
| qwen | Qwen3.5-2B, 4-bit MLX build (`mlx-community/Qwen3.5-2B-OptiQ-4bit`) |
| granite | IBM Granite 4.2 3B |
| smollm | SmolLM3-3B |
| gemma | Gemma 4 E2B |

Each candidate runs with thinking mode off and on, on the same server settings, temperature 0 and a
fixed seed. Only the dev split (30 percent of the golden set) is used, so prompts and the choice of
model are not tuned on test questions.

## What is measured

| Column | Meaning |
|---|---|
| Route | Plan workers equal the expected route (including clarify and refuse) |
| Refusal | Questions that must be refused are refused |
| Plan 1st try | The supervisor produced a valid plan without repair or fallback |
| Spec valid | The analytics worker's structured query compiled and ran on the spec path (no SQL fallback) |
| Values | Every expected fact (computed from the database) appears in the worker data within tolerance |
| Citations | Review answers cite at least the required number of retrieved reviews |
| Verified | The composed answer passes the number and citation verifier |
| Fallback | Share of runs where the fallback router built the plan |
| Tool call valid | Executed/attempted: the model called the right tool with valid arguments and the call ran |
| Tok/s, TTFT | Median generation speed and time to first token from a fixed prompt (streaming) |
| p50, p95 | End-to-end latency per question |
| Mem MB | Resident memory of the model server process, when the harness starts it |

Scoring is deterministic. There is no model-as-judge.

## How to run

```
make data-download data-load data-nlp data-eval     # golden set from the real data
make llm-smoke                                      # server answers a chat and a tool call
make bakeoff                                        # edit the candidates in the Makefile if needed
```

The harness writes `docs/BAKEOFF.generated.md` and a JSON file next to it. Copy the table into
this file and into ADR 006, then change the status line above.

## Harness verification

`tests/agent/test_bakeoff.py` runs the harness with stand-in models against the synthetic
warehouse: an oracle model that answers from the golden expectations scores 1.0 on route, values,
first-try plans and verification; a model that returns prose instead of JSON scores 0.0 on first-try
plans, falls back to the router on every item and shows the retry count; a scripted model that
calls tools with valid or invalid arguments is counted correctly by the tool-call probe. These
checks show the scoring is wired correctly. They say nothing about the candidates.

## Results

Not yet available.
