"""``atlas tamper-demo``: the clean package passes and every forgery fails its target check."""

from pathlib import Path

from atlas.adversarial.tamper_demo import TAMPERS, run_demo


def test_every_tamper_is_caught_by_its_target_check(tmp_path: Path) -> None:
    clean_status, outcomes = run_demo(tmp_path, sessions=10)
    assert clean_status == "PASS"
    assert [o.tamper.name for o in outcomes] == [t.name for t in TAMPERS]
    for outcome in outcomes:
        assert outcome.package_status == "FAIL", outcome.tamper.name
        assert outcome.caught, (outcome.tamper.name, outcome.failed_checks)
    insiders = [o for o in outcomes if o.tamper.attacker == "insider"]
    assert insiders
    for outcome in insiders:
        # The insider holds the key: chain and checkpoints verify, so a semantic check caught it.
        assert "V1" not in outcome.failed_checks, outcome.tamper.name
        assert "V2" not in outcome.failed_checks, outcome.tamper.name
