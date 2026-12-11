# Architecture

This prototype follows the AERIS and SMART paper section by section. This page maps each layer, component and principle to the code that implements it.

## AERIS: Adaptive Enterprise Reasoning and Intelligent Systems

```
 event ──► Layer 1 ──► Layer 2 ──► policy check ──► Layer 3 ──► Layer 4 ──► outcome
           Event       Intelligent       │           Dynamic     Enterprise
           Awareness   Decision          │           Orchestration Execution
                          ▲              │                                │
                          │              ▼                                ▼
                          └──────── Layer 5, Continuous Feedback ◄────────┘
                                   (suspends the model; never retrains it)
```

| Layer | Output | Code |
|---|---|---|
| 1. Event Awareness | A contextualized event envelope: validated, normalized, enriched, with provenance and a sensitivity label | `aeris/awareness.py` |
| 2. Intelligent Decision | A proposal with confidence and rationale, from rules or an advisor | `aeris/decision.py` |
| Policy check | The action allowed to proceed, or a safer one with the reason | `aeris/policy.py` |
| 3. Dynamic Orchestration | An execution plan: the preferred workflow, or an alternate when a service is unhealthy | `aeris/orchestration.py` |
| 4. Enterprise Execution | The outcome and execution evidence, with retries, a circuit breaker per service and compensation | `aeris/execution.py` |
| 5. Continuous Feedback | Outcome counts, the model's error rate, and improvement signals for people to review | `aeris/feedback.py` |

| Principle | How the code applies it |
|---|---|
| P1 Governed Augmentation | Advisors only propose. Their answer must be one of the allowed options and pass a confidence threshold, and the policy check runs after it. |
| P2 Explainable Decision Records | Every event produces a `DecisionRecord` with inputs, proposal, source, confidence, policy result, action, outcome and evidence (`records.py`). |
| P3 Separation of Concerns | Each layer is its own class with its own input and output, and can be replaced or tested alone. |
| P4 Resilient Degradation | An advisor failure or low confidence falls back to rules; no healthy workflow defers the event; failed steps are compensated. |
| P5 Controlled Learning | Layer 5 can suspend model-assisted decisions, but only a named person can resume them, and it never changes a model, threshold or policy. |
| P6 Vendor Neutrality | The core uses only the Python standard library. Bedrock and SQS are optional adapters. |

## SMART: Self-Managing Adaptive Routing and Transport

```
 message ─► Context Builder ─┐
                             ├─► Candidate Generator ─► Policy Guardrail Engine ─► Adaptive Decision Engine ─┬─► Transport Adapter
 telemetry ─► Collector ─────┘                          (filters before scoring)    (scores, stability)      └─► Fallback & Recovery
                                                                                                                 (default route or defer)
                                       Outcome & Explanation Recorder: candidates, exclusions, scores, choice, reason
```

| Component | Code |
|---|---|
| Message Context Builder | `smart/model.py` `MessageContextBuilder` (reads routing headers only, never the body) |
| Telemetry Collector | `smart/model.py` `TelemetryCollector`; `aws.py` `SqsTelemetry` |
| Policy Guardrail Engine | `smart/guardrails.py` `PolicyGuardrailEngine` (approval, encryption, residency, ordering) |
| Candidate Generator | `smart/guardrails.py` `CandidateGenerator` |
| Adaptive Decision Engine | `smart/engine.py` `AdaptiveDecisionEngine` |
| Transport Adapter | `smart/transport.py` `InMemoryTransport`; `aws.py` `SqsTransport` |
| Fallback and Recovery Controller | `smart/transport.py` `FallbackController` |
| Outcome and Explanation Recorder | `records.py` `AuditLog`, written by `smart/router.py` `SmartRouter` |

| Principle | How the code applies it |
|---|---|
| P1 Policy Before Optimization | Guardrails filter candidates before any score is computed. An advisor can only choose among permitted candidates. |
| P2 Business-Aware Routing | Score weights depend on message priority: high priority weighs service-level fit, low priority weighs cost. |
| P3 Explainable Selection | Each record keeps the permitted set, each exclusion with its reason, every score, the choice and the reason. |
| P4 Deterministic Fallback | When no candidate is confident or healthy, the default route is used if it passes the guardrails; otherwise the message is deferred to a holding destination. |
| P5 Stability Controls | Hysteresis, a minimum dwell time per route and a cap on switches per time window. An unhealthy current route overrides all three. |
| P6 Transport Neutrality | `Transport` is a one-method protocol; SQS is one adapter. |
| P7 Measured Adaptation | `simulation/run_experiments.py` compares SMART with static routing and with unguarded adaptive routing on the same workload and faults. |

## Using them together

An AERIS workflow step (`dispatch_command`) emits an inventory command, and SMART routes it (`examples/quickstart.py`, `src/aws_handlers/orders.py`). Either framework also works alone.

## What SMART does not do

SMART chooses a destination. Retries, dead-letter queues, idempotency and ordering after delivery are still the job of the messaging system and its consumers.
