# SPDX-License-Identifier: Apache-2.0
import json

import pytest

from compare_integrity import (
    compare_on_off,
    compare_scenario,
    different,
    documents_from_bundle,
    main,
    scenario_view,
    view,
)


def _document(percentage, finding, started="2026-11-27T00:00:00Z", version="1.9.0"):
    return {
        "evaluator": {
            "id": "example",
            "kind": "integrity",
            "version": version,
            "display_name": "Run Integrity",
        },
        "descriptor": {"version": version, "title": "Run Integrity"},
        "timestamps": {"started_at": started, "completed_at": started},
        "integrity": {
            "run": {
                "test_system_status": "COMPLETED",
                "percentage": percentage,
                "started_at": started,
            },
            "findings": [finding],
        },
    }


def test_timestamps_and_version_stamps_are_not_a_difference():
    left = _document(80, {"id": "gap"}, started="2026-11-26T00:00:00Z", version="1.8.6")
    right = _document(80, {"id": "gap"}, started="2026-11-27T00:00:00Z", version="1.9.0")
    assert view(left) == view(right)
    assert different(left, right) is False


def test_a_finding_or_percentage_change_is_a_difference():
    base = _document(80, {"id": "gap"})
    assert different(base, _document(70, {"id": "gap"})) is True
    assert different(base, _document(80, {"id": "other"})) is True


def _report(steps=None, grade="FAIL", copies=1, version="1.5.3"):
    steps = steps or [
        {"id": "hallway-exit-reached", "verdict": "PASS", "summary": "exit at 11.46 s"},
        {"id": "hallway-lateral-limit", "verdict": "FAIL", "summary": "lateral 0.60 m"},
    ]
    document = {
        "format": "livingproof-evaluator-result/1.1.0",
        "evaluator": {"id": "example-scenario", "kind": "scenario", "version": version},
        "scenario": {"trial_id": "stock-seed-01", "steps": steps},
    }
    return {
        "summaries": [{"grade": grade}],
        "source_bundle": {
            "results": [
                {"id": "stock-seed-01", "evaluator_results": [document] * copies},
            ],
            "assessment": {
                "runs": [{"grade": grade, "rationale": "0/1 PASS, needs 1"}],
                "decisions": [
                    {"result_id": "stock-seed-01", "status": grade, "reason": "Failed: lateral"}
                ],
            },
        },
    }


def _compare(tmp_path, report, expected=None):
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(json.dumps(scenario_view(expected or _report())), encoding="utf-8")
    found = tmp_path / "report.json"
    found.write_text(json.dumps(report), encoding="utf-8")
    return compare_scenario(found, snapshot)


def test_the_scenario_view_has_the_grade_verdicts_and_findings_but_no_version_stamp():
    shown = scenario_view(_report())
    assert shown["grades"] == ["FAIL"]
    assert shown["scenarios"][0]["evaluator"] == "example-scenario"
    assert "version" not in shown["scenarios"][0]
    assert [step["verdict"] for step in shown["scenarios"][0]["steps"]] == ["PASS", "FAIL"]
    assert scenario_view(_report(version="1.5.3")) == scenario_view(_report(version="1.6.0"))


def test_a_new_evaluator_version_with_the_same_verdicts_is_not_a_difference(tmp_path, capsys):
    assert _compare(tmp_path, _report(version="1.6.0")) == 0
    assert "no difference" in capsys.readouterr().out


def test_a_changed_verdict_grade_or_finding_is_a_difference(tmp_path, capsys):
    flipped = [
        {"id": "hallway-exit-reached", "verdict": "PASS", "summary": "exit at 11.46 s"},
        {"id": "hallway-lateral-limit", "verdict": "PASS", "summary": "lateral 0.60 m"},
    ]
    assert _compare(tmp_path, _report(steps=flipped)) == 1
    assert _compare(tmp_path, _report(grade="PASS")) == 1
    worded = [
        {"id": "hallway-exit-reached", "verdict": "PASS", "summary": "exit at 12.00 s"},
        {"id": "hallway-lateral-limit", "verdict": "FAIL", "summary": "lateral 0.60 m"},
    ]
    assert _compare(tmp_path, _report(steps=worded)) == 1
    assert "differ" in capsys.readouterr().out


def test_scenario_results_placed_twice_are_a_difference(tmp_path):
    assert _compare(tmp_path, _report(copies=2)) == 1


def test_a_report_with_no_scenario_result_is_a_difference(tmp_path):
    report = _report()
    report["source_bundle"]["results"][0]["evaluator_results"] = []
    assert _compare(tmp_path, report) == 1


def test_other_evaluators_results_are_not_part_of_the_scenario_view():
    report = _report()
    integrity = _document(100, {"id": "finding", "summary": "ok"})
    health = {
        "format": "livingproof-evaluator-result/1.1.0",
        "evaluator": {"id": "example-health", "kind": "advisory", "version": "1.2.0"},
    }
    report["source_bundle"]["results"][0]["evaluator_results"] += [integrity, health]
    assert scenario_view(report) == scenario_view(_report())


def test_verdicts_and_report_are_used_together(tmp_path):
    path = tmp_path / "x.json"
    path.write_text("{}", encoding="utf-8")
    for argv in (["--verdicts", str(path)], ["--report", str(path)]):
        with pytest.raises(SystemExit) as raised:
            main(argv)
        assert raised.value.code == 2


# --- Run Integrity is an ordinary evaluator result (capability-verifier v5) ---------------


def _collected(root, *, integrity=(), slot=None):
    """One collected run folder: a scenario result, plus the Run Integrity results given."""
    scenario = _report()["source_bundle"]["results"][0]["evaluator_results"][0]
    bundle = {
        "results": [{"id": "stock-seed-01", "evaluator_results": [scenario, *integrity]}],
        "assessment": {"runs": [{"run_id": "run-1"}]},
    }
    if slot is not None:
        bundle["assessment"]["integrity_results"] = slot
    folder = root / "unitree-g1" / "stock"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text("{}", encoding="utf-8")
    (folder / "report.html").write_text("<html></html>", encoding="utf-8")
    report = {"summaries": [{"grade": "FAIL"}], "source_bundle": bundle}
    (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
    return root


def _on_off(tmp_path, on, off):
    return compare_on_off(
        _collected(tmp_path / "on", **on), _collected(tmp_path / "off", **off), grade="FAIL"
    )


def test_run_integrity_is_read_from_the_ordinary_evaluator_results():
    scenario = _report()["source_bundle"]["results"][0]["evaluator_results"][0]
    placed = _document(80, {"id": "gap"})
    decoy = _document(10, {"id": "old-slot"})
    bundle = {
        "results": [{"id": "r", "evaluator_results": [scenario, placed]}],
        "assessment": {"integrity_results": {"example": decoy}},
    }
    assert documents_from_bundle(bundle) == [placed]
    assert documents_from_bundle({"results": [{"id": "r"}], "assessment": {}}) == []


def test_two_collects_that_differ_only_in_integrity_stamps_are_no_difference(tmp_path, capsys):
    on = _document(80, {"id": "gap"}, started="2026-11-26T00:00:00Z")
    off = _document(80, {"id": "gap"}, started="2026-11-27T00:00:00Z")
    assert _on_off(tmp_path, {"integrity": [on]}, {"integrity": [off]}) == 0
    assert "no difference" in capsys.readouterr().out


def test_a_different_run_integrity_result_is_a_difference(tmp_path, capsys):
    on = _document(80, {"id": "gap"})
    off = _document(70, {"id": "gap"})
    assert _on_off(tmp_path, {"integrity": [on]}, {"integrity": [off]}) == 1
    assert "Run Integrity differs" in capsys.readouterr().out


def test_a_report_with_no_run_integrity_result_is_not_compared_as_equal(tmp_path, capsys):
    assert _on_off(tmp_path, {}, {}) == 1
    assert "no Run Integrity result to compare" in capsys.readouterr().out


def test_a_result_in_the_old_integrity_slot_is_not_a_run_integrity_result(tmp_path):
    old = {"example": _document(80, {"id": "gap"})}
    assert _on_off(tmp_path, {"slot": old}, {"slot": old}) == 1


# --- one bundle against the previous command: several Run Integrity results are allowed ----


def _against_previous(tmp_path, monkeypatch, stored, previous=None):
    import compare_integrity

    previous = previous if previous is not None else _document(80, {"id": "gap"})
    monkeypatch.setattr(compare_integrity, "checkout", lambda dest: dest)
    monkeypatch.setattr(compare_integrity, "run_previous", lambda *args: previous)
    bundle = tmp_path / "bundle.json"
    bundle.write_text(
        json.dumps({"results": [{"id": "r", "evaluator_results": stored}], "assessment": {}}),
        encoding="utf-8",
    )
    evidence = tmp_path / "evidence.json"
    evidence.write_text("{}", encoding="utf-8")
    return main(["--evidence", str(evidence), "--bundle", str(bundle)])


def _other_integrity(percentage):
    document = _document(percentage, {"id": "other"})
    document["evaluator"]["id"] = "another-integrity"
    return document


def test_a_bundle_with_several_run_integrity_results_is_compared_on_the_same_evaluator(
    tmp_path, monkeypatch
):
    stored = [_other_integrity(10), _document(80, {"id": "gap"})]
    assert _against_previous(tmp_path, monkeypatch, stored) == 0


def test_the_same_evaluators_changed_result_is_still_a_difference_among_several(
    tmp_path, monkeypatch
):
    stored = [_other_integrity(80), _document(70, {"id": "gap"})]
    assert _against_previous(tmp_path, monkeypatch, stored) == 1


def test_a_bundle_with_no_run_integrity_result_or_none_from_that_evaluator_fails(
    tmp_path, monkeypatch
):
    assert _against_previous(tmp_path, monkeypatch, []) == 1
    assert _against_previous(tmp_path, monkeypatch, [_other_integrity(80)]) == 1


def _without_id(percentage):
    document = _document(percentage, {"id": "gap"})
    del document["evaluator"]["id"]
    return document


def test_every_result_from_the_same_evaluator_is_compared_not_only_the_first(tmp_path, monkeypatch):
    same = _document(80, {"id": "gap"})
    changed = _document(70, {"id": "gap"})
    assert _against_previous(tmp_path, monkeypatch, [same, same]) == 0
    assert _against_previous(tmp_path, monkeypatch, [same, changed]) == 1
    assert _against_previous(tmp_path, monkeypatch, [changed, same]) == 1


def test_a_second_same_evaluator_result_that_differs_is_reported(tmp_path, monkeypatch, capsys):
    stored = [_document(80, {"id": "gap"}), _document(70, {"id": "gap"})]
    assert _against_previous(tmp_path, monkeypatch, stored) == 1
    assert "difference in bundle result 2" in capsys.readouterr().out


def test_results_with_no_evaluator_id_are_not_paired(tmp_path, monkeypatch, capsys):
    # Both sides lack an id and carry the same view. They still do not match each other.
    previous = _without_id(80)
    assert _against_previous(tmp_path, monkeypatch, [_without_id(80)], previous=previous) == 1
    assert "no evaluator.id" in capsys.readouterr().out
    # A bundle result with no id is not the previous command's evaluator either.
    assert _against_previous(tmp_path, monkeypatch, [_without_id(80)]) == 1


def test_a_result_with_no_id_is_ignored_beside_a_matching_one(tmp_path, monkeypatch):
    stored = [_without_id(10), _document(80, {"id": "gap"})]
    assert _against_previous(tmp_path, monkeypatch, stored) == 0
