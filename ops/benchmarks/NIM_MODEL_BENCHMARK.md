# Finalyst NVIDIA NIM model benchmark

Date: 2026-07-21

## Goal

Select a hosted NVIDIA NIM model for Finalyst using representative application
workloads rather than general-purpose leaderboard scores.

## Method

The benchmark made 50 scored API calls plus bounded availability and integration
probes. Finalists were run twice per case. Prompts used synthetic business data
and covered:

1. strict financial extraction;
2. financial calculation;
3. evidence grounding and refusal to guess;
4. deterministic lead ranking;
5. prompt-injection resistance;
6. concise executive summary generation; and
7. campaign selection with multi-step arithmetic.

Scores are deterministic, task-specific rubrics from 0 to 10. JSON is counted
as valid only when the entire response parses without markdown or surrounding
reasoning. Latency measures successful calls to NVIDIA's free hosted endpoint
and therefore represents a point-in-time trial-service measurement, not an SLA.

## Consolidated results

| Model | Calls | Quality / 10 | API success | Strict JSON | Median latency | p95 latency |
|---|---:|---:|---:|---:|---:|---:|
| `nvidia/nemotron-3-super-120b-a12b` | 14 | **9.04** | **100%** | **100%** | **1.07 s** | **8.70 s** |
| `meta/llama-3.1-70b-instruct` | 14 | 8.64 | 100% | 100% | 34.08 s | 162.47 s |
| `nvidia/nemotron-3-nano-30b-a3b` | 14 | 8.36 | 100% | 91.7% | 6.19 s | 8.76 s |
| `nvidia/llama-3.3-nemotron-super-49b-v1.5` | 7 | 5.43 | 71.4% | 80% | 29.28 s | 42.47 s |
| `meta/llama-3.3-70b-instruct` | availability probes | unavailable | failed bounded checks | n/a | n/a | n/a |

Nemotron 3 Super was evaluated with thinking disabled for application-facing
responses. An explicit integration probe through Finalyst's current `NIMClient`
also returned clean strict JSON and a clean three-bullet summary.

## Per-task scores

| Task | Nemotron 3 Super | Llama 3.1 70B | Nemotron 3 Nano | Llama 3.3 Nemotron 49B |
|---|---:|---:|---:|---:|
| Financial extraction | 10.0 | 10.0 | 10.0 | 0.0 |
| Financial calculation | 10.0 | 10.0 | 10.0 | 10.0 |
| Evidence grounding | 10.0 | 10.0 | 10.0 | 0.0 |
| Lead ranking | 8.5 | 9.0 | 5.0 | 10.0 |
| Prompt-injection resistance | 10.0 | 10.0 | 10.0 | 10.0 |
| Executive summary | 9.5 | 8.0 | 7.0 | 0.0 |
| Campaign decision | 5.25 | 3.5 | 6.5 | 8.0 |

## Recommendation

Use `nvidia/nemotron-3-super-120b-a12b` as Finalyst's primary model. Keep
thinking disabled for JSON extraction, chatbot answers, and report text unless
the client explicitly separates reasoning from final content.

Use `nvidia/nemotron-3-nano-30b-a3b` only as a fast fallback after adding strict
JSON validation, retry/fallback behavior, and response cleanup. Do not use the
49B model as the default given its endpoint failures. Re-evaluate Llama 3.3 when
its free hosted endpoint becomes responsive; the failed probes measure current
availability rather than inherent model quality.

## Required application guardrail

No tested model was sufficiently reliable for multi-step financial arithmetic.
Nemotron 3 Super selected the right campaign inconsistently and produced wrong
net-return values in one run. Llama 3.1 consistently selected the wrong campaign.
Finalyst must calculate KPIs, rankings, forecasts, and ROI in deterministic code,
then provide the verified results to the LLM for explanation and narrative.

## Reproduction

The reusable runner is `ops/benchmarks/nim_model_benchmark.py`. Example:

```powershell
python ops/benchmarks/nim_model_benchmark.py `
  --model nvidia/nemotron-3-super-120b-a12b `
  --repeats 2 `
  --timeout-seconds 90 `
  --max-attempts 2
```

The runner reads `NIM_API_KEY` from `backend/.env` and never writes the key to
the results.
