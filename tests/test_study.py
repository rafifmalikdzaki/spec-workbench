from runpy import run_path

study = run_path("examples/study.py")


def test_split_keeps_groups_together():
    train, held_out = study["split"]()
    assert not {row[0] for row in train} & {row[0] for row in held_out}


def test_preprocessing_uses_training_only(monkeypatch):
    train, held_out = study["split"]()
    changed = [(group, label, value + 500) for group, label, value in held_out]
    calls = []
    fit_center = study["fit_center"]

    def record_fit(rows):
        calls.append(rows)
        return fit_center(rows)

    evaluate = study["evaluate"]
    monkeypatch.setitem(evaluate.__globals__, "fit_center", record_fit)
    evaluate(train, changed)
    assert calls == [train]


def test_baseline_reports_group_accuracy():
    result = study["evaluate"](*study["split"]())
    assert result["classification"] == "synthetic"
    assert result["held_out_groups"] == 4
    assert 0 <= result["group_accuracy"] <= 1
