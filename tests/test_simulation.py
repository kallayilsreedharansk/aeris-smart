import run_experiments as sim


def test_smart_experiment_properties():
    static, unguarded, smart = (sim.run_smart(s, 3) for s in ("static", "unguarded_adaptive", "smart"))
    assert smart["policy_violations"] == 0 and static["policy_violations"] == 0
    assert unguarded["policy_violations"] > 0
    assert smart["high_priority_sla_met_pct"] > static["high_priority_sla_met_pct"]
    assert smart["audit_completeness_pct"] == 100.0


def test_aeris_experiment_properties():
    base = sim.run_aeris("baseline", 3)
    rules = sim.run_aeris("aeris_rules_only", 3)
    model = sim.run_aeris("aeris_with_model", 3)
    outage = sim.run_aeris("aeris_model_outage", 3)
    assert rules["seconds_to_alternate_workflow"] is not None and base["seconds_to_alternate_workflow"] is None
    assert rules["left_half_done"] == 0 and base["left_half_done"] > 0
    assert outage["decisions_completed_pct"] == 100.0 and outage == rules
    assert model["model_suspended_after_drift_s"] is not None
