# AERIS and SMART: Reference Prototype

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25108397-blue)](https://doi.org/10.5281/zenodo.25108397)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

**Governance-first AI decision-making and adaptive message routing for enterprise event-driven systems**

> Reference prototype for the two frameworks introduced in the book *AI-Enabled Event-Driven Architectures: Building Intelligent Enterprise Cloud Systems* (Sarath Kumar Kallayil Sreedharan, 2026) and presented in *"AERIS and SMART: Two Governance-First Frameworks for AI-Assisted Decision-Making and Adaptive Message Routing in Enterprise Event-Driven Systems"* (IEEE ETIC 2026, Los Angeles).

## Overview

- **AERIS (Adaptive Enterprise Reasoning and Intelligent Systems)** separates understanding an event, deciding what it means, planning, acting and learning, and puts a policy check between the decision and the action.
- **SMART (Self-Managing Adaptive Routing and Transport)** routes messages using business context and live telemetry, with policy filters before any scoring, stability controls and a deterministic fallback.

The book and the paper present the frameworks as conceptual proposals. This repository is the first step of the paper's validation roadmap: a prototype, a failure-injection testbed with conventional baselines, and an AWS deployment.

**Status: v0.1.0, research prototype.** The simulation results below come from a synthetic workload. They show that the mechanisms behave as designed; they are not evidence of benefit in a production system.

## Quick start

Python 3.10 or later. The core has no dependencies.

```bash
git clone https://github.com/kallayilsreedharansk/aeris-smart.git
cd aeris-smart

python examples/quickstart.py              # AERIS and SMART together, with a regional failure
python simulation/run_experiments.py       # failure-injection experiments; writes simulation/results/

pip install -r requirements-dev.txt
pytest                                     # 58 tests
```

## What is in the box

```
src/aeris_smart/
├── aeris/          # the five layers and the policy check
├── smart/          # the eight components and the router
├── advisors/       # rules, Amazon Bedrock, and test advisors (outage, scripted)
├── records.py      # decision records and the audit log
├── scenarios.py    # the two scenarios from the paper, ready to run
└── aws.py          # SQS transport and telemetry for SMART
src/aws_handlers/   # Lambda handlers for the AWS deployment
aws/template.yaml   # SAM template with fault-injection parameters
simulation/         # seeded failure-injection experiments and results
examples/           # quickstart
docs/ARCHITECTURE.md  # each layer, component and principle mapped to code
```

## How it works

**AERIS** processes one event through five layers. Rules always produce a proposal. An optional advisor (for example, a model on Amazon Bedrock) may produce a better one, but its answer must be one of the allowed actions and clear a confidence threshold, or the rules' proposal is used. A policy check then approves the action or replaces it with a safer one, such as human review. Orchestration picks a workflow whose services are healthy, execution runs it with retries and compensation, and the feedback layer suspends model-assisted decisions if their error rate gets too high, until a named person resumes them.

**SMART** routes one message at a time. It builds the routing context from headers (never the body), lists the destinations approved for the message class, removes any that break encryption, residency or ordering rules, drops unhealthy ones, and scores the rest with weights set by priority. Hysteresis, a minimum dwell time and a switch limit keep routes stable. If nothing is good enough, the default route is used, but only if it passes the same rules; otherwise the message is held for retry or review.

Every decision in both frameworks writes a record with its inputs, proposal, source, confidence, policy result, action and outcome. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full mapping.

## Simulation results

`simulation/run_experiments.py` runs both frameworks and their baselines on the same seeded workload. The primary region degrades from 120 s to 420 s and is down from 240 s to 300 s; health checks see each change 15 s late. In the AERIS runs, the stand-in model starts confidently rejecting legitimate orders at 450 s, to test the feedback layer.

<!-- results:start -->
### SMART: routing 3,600 messages

| Measure | Static routing | Adaptive, no guardrails | SMART |
|---|---|---|---|
| High-priority messages within SLA (%) | 20.3 | 100.0 | 100.0 |
| High-priority within SLA during the fault (%) | 0.3 | 100.0 | 100.0 |
| High-priority p95 delivery time (ms) | 600,600 | 40 | 90 |
| Policy violations (residency, encryption, ordering) | 0 | 2,784 | 0 |
| Route switches | 0 | 2 | 3 |
| Messages deferred | 0 | 0 | 0 |
| Mean cost per message (relative) | 1.0 | 0.634 | 1.025 |

### AERIS: processing 1,200 orders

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
<!-- results:end -->

All 13 legitimate orders rejected in the "AERIS with model" run were rejected by the drifted model between 450 s and 458.5 s, before Layer 5 suspended it.

What the baselines are:

- **Static routing:** every message goes to its class's fixed destination, as with a hard-coded routing key.
- **Adaptive, no guardrails:** the same scoring as SMART, with no policy filters and no stability controls. It shows why policy comes before optimization: it meets the SLA by sending messages to destinations they are not allowed to use.
- **Conventional pipeline:** one fixed fraud-score rule, one workflow, retries, and no policy check, alternate region or compensation.
- **The stand-in model** is a synthetic scoring function that combines more signals than the rule. It is not an LLM. To use a real model, pass `BedrockAdvisor()`.

Results with other seeds are similar (`--seed 1`, `--seed 7`). Layer 5 uses the correct label for each order immediately; in a real system, labels such as confirmed fraud arrive later, so suspension would be slower.

## Deploy on AWS

The `aws/` folder deploys both frameworks with AWS SAM: an orders queue processed by AERIS, an alerts queue routed by SMART, destination queues, a holding queue and a review queue.

```bash
cd aws
sam build
sam deploy --guided
```

| Parameter | Default | What it does |
|---|---|---|
| `UseModel` | `false` | `true` lets a Bedrock model advise decisions |
| `BedrockModelId` | `anthropic.claude-3-haiku-20240307-v1:0` | Model or inference profile used when `UseModel` is `true` |
| `UnhealthyServices` | empty | Fault injection: order services to treat as down, such as `fulfillment_primary` |
| `UnhealthyDestinations` | empty | Fault injection: SMART destinations to report unhealthy, such as `us-east-primary` |

Send sample events from `aws/events/` to the ingest queues, then read the decision records in CloudWatch Logs:

```
fields decision_record.framework, decision_record.subject_id, decision_record.action, decision_record.outcome, decision_record.rationale
| filter ispresent(decision_record.framework)
| sort @timestamp desc
```

In this demo, all queues are in one region and the order services are stubs. The residency labels (US, EU) come from the SMART configuration in `src/aeris_smart/scenarios.py`; in a real deployment, put each queue where its label says, and replace the stubs with your services. Consumers of the order queue should be idempotent, since a failed batch item is redelivered.

## Limitations

- The simulation is synthetic: one workload, one fault pattern and a stand-in model. Real validation needs real workloads, real models and repeated trials.
- The AERIS and SMART configurations in `scenarios.py` are examples. Thresholds, weights and policies need tuning for each system.
- Each decision adds work: a model call, if enabled, adds its latency and cost. The AWS deployment has not been load-tested.
- Layer 5 needs correct labels to measure the model's error rate, and those often arrive late.

## Related project

[AI Message Queue Patterns](https://github.com/kallayilsreedharansk/ai-message-queue-patterns) is a smaller, separate project: three AI-assisted queue patterns (routing, priority, retry) with deterministic fallback, evaluated on a labeled test set. It implements a slice of the ideas here; it is not an implementation of AERIS or SMART.

## Citation

If you use this prototype, please cite it (see [CITATION.cff](CITATION.cff)), the book and the paper:

> S. Kallayil Sreedharan, *AI-Enabled Event-Driven Architectures: Building Intelligent Enterprise Cloud Systems*, 1st ed., 2026.

> S. Kallayil Sreedharan, "AERIS and SMART: Two Governance-First Frameworks for AI-Assisted Decision-Making and Adaptive Message Routing in Enterprise Event-Driven Systems," in *Proc. IEEE Engineering, Technology and Innovation Conference (ETIC)*, Los Angeles, CA, USA, Dec. 2026, to be published.

## Author

**Sarath Kumar Kallayil Sreedharan**
Independent Researcher · IEEE Senior Member
[ORCID: 0009-0003-7867-4187](https://orcid.org/0009-0003-7867-4187) · kallayilsreedharansk@ieee.org

## License

MIT. See [LICENSE](LICENSE).
