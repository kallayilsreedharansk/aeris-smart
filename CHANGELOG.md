# Changelog

## [0.1.0] - 2026-12-11

First prototype.

- AERIS: the five layers (Event Awareness, Intelligent Decision, Dynamic Orchestration, Enterprise Execution, Continuous Feedback) with a policy check between decision and action.
- SMART: the eight components (Message Context Builder, Telemetry Collector, Policy Guardrail Engine, Candidate Generator, Adaptive Decision Engine, Transport Adapter, Fallback and Recovery Controller, Outcome and Explanation Recorder), with stability controls.
- Advisors: rules, Amazon Bedrock (Converse API), and test advisors for outages and scripted answers.
- A seeded failure-injection simulation comparing both frameworks with conventional baselines.
- An AWS deployment (SAM, Lambda, SQS, optional Bedrock) with fault-injection parameters.
