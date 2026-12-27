from backend.tasks.crew_tasks import missing_outcome


def test_measured_counts_and_context():
    for result in ("106B MoE and 120B open-source parameters", "Tens of millions of parts", "12,500 devices onboarded", "18 projects approved", "12 sensors calibrated", "0.4% failed"):
        assert not missing_outcome(result)
    for context in ("Rural Punjab", "Between February 2023 and January 2024", "2024 to 2026", "12 districts"):
        assert missing_outcome(context)
