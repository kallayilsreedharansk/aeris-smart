import pytest

from aeris_smart.advisors import Advice, FailingAdvisor, ScriptedAdvisor
from aeris_smart.scenarios import DESTINATIONS, MESSAGE_PROFILES, build_router
from aeris_smart.smart import (
    AdaptiveDecisionEngine,
    ContextError,
    InMemoryTransport,
    MessageContextBuilder,
    PolicyGuardrailEngine,
    Telemetry,
)

BY_NAME = {d.name: d for d in DESTINATIONS}


def telemetry(**overrides):
    readings = {
        "us-east-primary": Telemetry(latency_ms=40),
        "us-west-secondary": Telemetry(latency_ms=90),
        "eu-central": Telemetry(latency_ms=30),
        "bulk-unencrypted": Telemetry(latency_ms=30),
    }
    readings.update(overrides)
    return readings


def router_for(readings, **kwargs):
    transport = kwargs.pop("transport", InMemoryTransport())
    return build_router(lambda d: readings[d.name], transport, **kwargs), transport


def msg(cls, mid="m1", **headers):
    return {"message_id": mid, "message_class": cls, "headers": headers}


class TestContextAndGuardrails:
    def test_context_uses_profile_and_headers(self):
        ctx = MessageContextBuilder(MESSAGE_PROFILES).build(msg("statement", priority="high", residency="EU"))
        assert ctx.priority == "high" and ctx.residency == "EU" and ctx.sensitivity == "confidential"

    @pytest.mark.parametrize(
        "message", [{"message_class": "fraud_alert"}, {"message_id": "x", "message_class": "nope"}]
    )
    def test_invalid_context(self, message):
        with pytest.raises(ContextError):
            MessageContextBuilder(MESSAGE_PROFILES).build(message)

    def test_policy_excludes_by_residency_encryption_and_ordering(self):
        builder = MessageContextBuilder(MESSAGE_PROFILES)
        engine = PolicyGuardrailEngine()
        _, excluded = engine.filter(builder.build(msg("fraud_alert")), DESTINATIONS)
        assert excluded["eu-central"].startswith("residency")
        _, excluded = engine.filter(builder.build(msg("statement")), DESTINATIONS)
        assert excluded["bulk-unencrypted"].startswith("encryption")
        _, excluded = engine.filter(builder.build(msg("inventory_command")), DESTINATIONS)
        assert "eu-central" in excluded


class TestRouting:
    def test_fraud_alert_never_leaves_us_even_when_cheaper_and_faster(self):
        router, _ = router_for(telemetry(**{"us-east-primary": Telemetry(latency_ms=900, queue_depth=900)}))
        d = router.route(msg("fraud_alert"), now=0)
        assert d.destination == "us-west-secondary"
        assert "eu-central" in d.record.policy_result["excluded"]

    def test_public_marketing_may_use_cheap_unencrypted_route(self):
        router, _ = router_for(telemetry())
        assert router.route(msg("marketing"), now=0).destination == "bulk-unencrypted"

    def test_unhealthy_route_is_avoided(self):
        router, _ = router_for(telemetry(**{"us-east-primary": Telemetry(healthy=False)}))
        d = router.route(msg("transaction_alert"), now=0)
        assert (
            d.destination == "us-west-secondary"
            and d.record.policy_result["excluded"]["us-east-primary"] == "unhealthy"
        )

    def test_missing_telemetry_is_not_assumed_healthy(self):
        readings = telemetry()

        def source(dest):
            if dest.name == "us-east-primary":
                raise TimeoutError("metrics down")
            return readings[dest.name]

        router = build_router(source, InMemoryTransport())
        d = router.route(msg("fraud_alert"), now=0)
        assert d.destination == "us-west-secondary"
        assert d.record.policy_result["excluded"]["us-east-primary"] == "telemetry unavailable"

    def test_defers_when_no_permitted_route_is_healthy(self):
        router, transport = router_for(
            telemetry(**{"us-east-primary": Telemetry(healthy=False), "us-west-secondary": Telemetry(healthy=False)})
        )
        d = router.route(msg("fraud_alert"), now=0)
        assert d.action == "deferred" and d.destination == "holding-us"

    def test_send_failure_uses_fallback(self):
        transport = InMemoryTransport(failing={"us-west-secondary"})
        router, _ = router_for(
            telemetry(**{"us-east-primary": Telemetry(latency_ms=900, queue_depth=900)}), transport=transport
        )
        d = router.route(msg("fraud_alert"), now=0)
        assert d.destination == "us-east-primary" and d.action == "fallback_route"

    def test_invalid_message_is_rejected_and_recorded(self):
        router, _ = router_for(telemetry())
        d = router.route({"message_id": "x", "message_class": "unknown"}, now=0)
        assert d.action == "rejected" and router.audit.records[-1].outcome == "invalid_message"

    def test_records_are_complete(self):
        router, _ = router_for(telemetry())
        for i, cls in enumerate(MESSAGE_PROFILES):
            router.route(msg(cls, f"m{i}"), now=0)
        assert router.audit.completeness() == 1.0

    def test_static_mode_uses_default_route(self):
        router, _ = router_for(telemetry(), adaptive=False)
        d = router.route(msg("statement"), now=0)
        assert d.destination == "us-east-primary" and d.action == "fallback_route"


class TestStability:
    def make(self, readings, **engine_kwargs):
        engine = AdaptiveDecisionEngine(**engine_kwargs)
        return build_router(lambda d: readings[d.name], InMemoryTransport(), engine=engine)

    def test_hysteresis_keeps_current_route_for_small_gains(self):
        readings = telemetry()
        router = self.make(readings, hysteresis=0.5, min_dwell_s=0)
        assert router.route(msg("transaction_alert"), now=0).destination == "us-east-primary"
        readings["us-east-primary"] = Telemetry(latency_ms=60, queue_depth=200)
        d = router.route(msg("transaction_alert", "m2"), now=100)
        assert d.destination == "us-east-primary" and "hysteresis" in d.record.rationale

    def test_minimum_dwell_time(self):
        readings = telemetry()
        router = self.make(readings, hysteresis=0.0, min_dwell_s=60)
        router.route(msg("transaction_alert"), now=0)
        readings["us-east-primary"] = Telemetry(latency_ms=2900, queue_depth=900)
        assert router.route(msg("transaction_alert", "m2"), now=10).destination == "us-east-primary"
        assert router.route(msg("transaction_alert", "m3"), now=61).destination == "us-west-secondary"

    def test_switch_limit(self):
        readings = telemetry()
        router = self.make(readings, hysteresis=0.0, min_dwell_s=0, max_switches=1, switch_window_s=1000)
        router.route(msg("transaction_alert"), now=0)
        readings["us-east-primary"] = Telemetry(latency_ms=2900, queue_depth=900)
        assert router.route(msg("transaction_alert", "m2"), now=1).destination == "us-west-secondary"
        readings["us-east-primary"] = Telemetry(latency_ms=10)
        readings["us-west-secondary"] = Telemetry(latency_ms=2900, queue_depth=900)
        d = router.route(msg("transaction_alert", "m3"), now=2)
        assert d.destination == "us-west-secondary" and "switch limit" in d.record.rationale

    def test_unhealthy_current_route_overrides_stability(self):
        readings = telemetry()
        router = self.make(readings, hysteresis=1.0, min_dwell_s=1000, max_switches=0)
        router.route(msg("transaction_alert"), now=0)
        readings["us-east-primary"] = Telemetry(healthy=False)
        assert router.route(msg("transaction_alert", "m2"), now=1).destination == "us-west-secondary"


class TestAdvisorInRouting:
    def test_advisor_can_choose_among_permitted_top_candidates(self):
        advisor = ScriptedAdvisor(lambda task, ctx: Advice("us-west-secondary", 0.9, "prefer west", "t"))
        router, _ = router_for(telemetry(), advisor=advisor)
        d = router.route(msg("fraud_alert"), now=0)
        assert d.destination == "us-west-secondary" and d.record.source == "model"

    def test_advisor_cannot_pick_a_forbidden_route(self):
        advisor = ScriptedAdvisor(lambda task, ctx: Advice("eu-central", 0.99, "cheaper", "t"))
        router, _ = router_for(telemetry(), advisor=advisor)
        assert router.route(msg("fraud_alert"), now=0).destination == "us-east-primary"

    def test_advisor_outage_does_not_stop_routing(self):
        router, _ = router_for(telemetry(), advisor=FailingAdvisor())
        assert router.route(msg("fraud_alert"), now=0).destination == "us-east-primary"
