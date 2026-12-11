# Simulation results

Seed 42. 600 s of simulated traffic; primary region degraded from 120 s to 420 s and down from 240 s to 300 s; health checks see changes after 15 s. Synthetic workload and faults: these numbers show the mechanisms working, not real-world benefit.

## SMART: routing 3,600 messages

| Measure | Static routing | Adaptive, no guardrails | SMART |
|---|---|---|---|
| High-priority messages within SLA (%) | 20.3 | 100.0 | 100.0 |
| High-priority within SLA during the fault (%) | 0.3 | 100.0 | 100.0 |
| High-priority p95 delivery time (ms) | 600,600 | 40 | 90 |
| Policy violations (residency, encryption, ordering) | 0 | 2,784 | 0 |
| Route switches | 0 | 2 | 3 |
| Messages deferred | 0 | 0 | 0 |
| Mean cost per message (relative) | 1.0 | 0.634 | 1.025 |

## AERIS: processing 1,200 orders

| Measure | Conventional pipeline | AERIS, rules only | AERIS with model | AERIS, model outage |
|---|---|---|---|---|
| Legitimate orders fulfilled (%) | 63.4 | 94.1 | 95.2 | 94.1 |
| Legitimate orders fulfilled during the fault (%) | 27.1 | 91.1 | 94.6 | 91.1 |
| Fraudulent orders fulfilled | 57 | 46 | 22 | 46 |
| Legitimate orders rejected | 0 | 0 | 13 | 0 |
| Orders sent to human review | 0 | 72 | 43 | 72 |
| Orders left half-done (no compensation) | 433 | 0 | 0 | 0 |
| Seconds from fault to alternate workflow | n/a | 15.0 | 15.0 | 15.0 |
| Decisions completed (%) | 100.0 | 100.0 | 100.0 | 100.0 |
| Seconds from model drift to suspension | n/a | n/a | 8.5 | n/a |
| Audit records complete (%) | n/a | 100.0 | 100.0 | 100.0 |

Fraudulent orders in the workload: 86.
