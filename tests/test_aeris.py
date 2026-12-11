import pytest

from aeris_smart.advisors import Advice, FailingAdvisor, ScriptedAdvisor
from aeris_smart.aeris import CircuitBreaker, ContinuousFeedback, EventAwareness, Outcome, Proposal, ValidationError
from aeris_smart.scenarios import ORDER_SERVICES, build_order_pipeline


def order(event_id="e1", **payload):
    base = {"order_id": "o1", "amount": 100.0, "fraud_score": 0.1}
    base.update(payload)
    return {"event_id": event_id, "event_type": "order_created", "payload": base}


def ok_services(**overrides):
    services = {name: (lambda env: None) for name in ORDER_SERVICES}
    services.update(overrides)
    return services


def advisor_returning(choice, confidence):
    return ScriptedAdvisor(lambda task, ctx: Advice(choice, confidence, "test", "test"))


# Layer 1 ------------------------------------------------------------------------------
class TestEventAwareness:
    def test_normalizes_and_labels_sensitivity(self):
        aw = EventAwareness({"order_created": ["order_id"]})
        env = aw.process({"Event-ID": "e1", "Event Type": "order_created", "payload": {"Order-ID": "o1", "email": "x"}})
        assert env.event_id == "e1" and env.payload["order_id"] == "o1"
        assert env.sensitivity == "confidential"

    @pytest.mark.parametrize(
        "event",
        [
            {"event_type": "order_created", "payload": {}},
            {"event_id": "e1", "event_type": "unknown", "payload": {}},
            {"event_id": "e1", "event_type": "order_created", "payload": {}},
            {"event_id": "e1", "event_type": "order_created", "payload": "text"},
            "not an object",
        ],
    )
    def test_rejects_invalid_events(self, event):
        with pytest.raises(ValidationError):
            EventAwareness({"order_created": ["order_id"]}).process(event)

    def test_failing_enricher_is_noted_not_fatal(self):
        def broken(payload):
            raise RuntimeError("lookup down")

        env = EventAwareness({"t": []}, enrichers=[broken, lambda p: {"tier": "gold"}]).process(
            {"event_id": "e", "event_type": "t", "payload": {}}
        )
        assert env.context["tier"] == "gold" and env.context["enrichment_errors"]


# Layer 2 and the policy check -------------------------------------------------------------
class TestDecisionAndPolicy:
    def test_rules_only(self):
        r = build_order_pipeline(ok_services()).process(order(fraud_score=0.95))
        assert r.proposal.source == "rules" and r.record.action == "reject"

    def test_model_used_above_threshold(self):
        r = build_order_pipeline(ok_services(), advisor=advisor_returning("fulfill", 0.9)).process(order())
        assert r.proposal.source == "model" and r.record.action == "fulfill"

    def test_low_confidence_falls_back_to_rules(self):
        r = build_order_pipeline(ok_services(), advisor=advisor_returning("reject", 0.5)).process(order())
        assert r.proposal.source == "fallback" and r.proposal.action == "fulfill"

    def test_model_outage_falls_back(self):
        r = build_order_pipeline(ok_services(), advisor=FailingAdvisor()).process(order())
        assert r.proposal.source == "fallback" and r.outcome.status == "succeeded"

    def test_choice_outside_allow_list_is_refused(self):
        r = build_order_pipeline(ok_services(), advisor=advisor_returning("refund_twice", 0.99)).process(order())
        assert r.proposal.source == "fallback"

    def test_high_value_order_goes_to_review(self):
        r = build_order_pipeline(ok_services()).process(order(amount=5000, fraud_score=0.4))
        assert not r.policy.approved and r.record.action == "review"

    def test_unconfident_reject_goes_to_review(self):
        r = build_order_pipeline(ok_services(), advisor=advisor_returning("reject", 0.75)).process(order())
        assert r.record.action == "review"


# Layers 3 and 4 --------------------------------------------------------------------------
class TestOrchestrationAndExecution:
    def test_alternate_workflow_when_service_unhealthy(self):
        pipe = build_order_pipeline(ok_services(), health=lambda s: s != "fulfillment_primary")
        r = pipe.process(order())
        assert r.plan.workflow.name == "fulfill_alternate_region" and r.plan.is_alternate

    def test_defers_when_no_workflow_is_healthy(self):
        pipe = build_order_pipeline(
            ok_services(), health=lambda s: s not in ("fulfillment_primary", "fulfillment_alternate")
        )
        r = pipe.process(order())
        assert r.plan.workflow is None and r.outcome.status == "deferred"

    def test_compensates_completed_steps(self):
        undone = []

        def fail(env):
            raise RuntimeError("down")

        services = ok_services(
            fulfillment_primary=fail,
            release_primary=lambda env: undone.append("release"),
            void_payment=lambda env: undone.append("void"),
        )
        r = build_order_pipeline(services).process(order())
        assert r.outcome.status == "compensated" and undone == ["void", "release"]

    def test_retries_then_succeeds(self):
        calls = {"n": 0}

        def flaky(env):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("timeout")

        r = build_order_pipeline(ok_services(payments=flaky)).process(order())
        assert r.outcome.status == "succeeded" and calls["n"] == 2

    def test_circuit_breaker_opens_and_resets(self):
        t = {"now": 0}
        cb = CircuitBreaker(threshold=2, reset_after=10, clock=lambda: t["now"])
        cb.record(False)
        cb.record(False)
        assert not cb.allow()
        t["now"] = 11
        assert cb.allow()


# Layer 5 and the pipeline ------------------------------------------------------------------
class TestFeedbackAndRecords:
    def test_suspends_model_and_needs_named_approver(self):
        fb = ContinuousFeedback(window=10, max_error_rate=0.3, min_samples=5)
        wrong = Proposal("reject", 0.9, "", "model")
        for _ in range(5):
            fb.observe(wrong, Outcome("succeeded"), expected_action="fulfill")
        assert fb.suspended and fb.signals[0].kind == "suspend_model"
        with pytest.raises(ValueError):
            fb.resume("")
        fb.resume("ops-lead")
        assert not fb.suspended

    def test_suspended_model_is_not_consulted(self):
        advisor = advisor_returning("reject", 0.95)
        fb = ContinuousFeedback(min_samples=1, max_error_rate=0.0)
        pipe = build_order_pipeline(ok_services(), advisor=advisor, feedback=fb)
        pipe.process(order("e1"), expected_action="fulfill")
        r = pipe.process(order("e2"), expected_action="fulfill")
        assert fb.suspended and r.proposal.source == "rules"

    def test_records_are_complete_and_hold_no_payload(self):
        pipe = build_order_pipeline(ok_services())
        r = pipe.process(order(email="person@example.com"))
        assert r.record.is_complete()
        assert "person@example.com" not in str(r.record.to_dict())

    def test_invalid_event_is_recorded(self):
        pipe = build_order_pipeline(ok_services())
        r = pipe.process({"event_id": "bad", "event_type": "order_created", "payload": {}})
        assert r.record.outcome == "invalid_event" and pipe.audit.records[-1] is r.record
