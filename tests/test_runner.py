import json


def runner():
    from compliance import cli

    return cli


def test_scan_and_show_are_current_state_not_an_issue_log(tmp_path):
    module = runner()
    state, config = tmp_path / "state", tmp_path / "config"
    root = tmp_path / "root"
    root.mkdir()
    bad = root / "Bad Name.txt"
    bad.write_text("")
    policy = tmp_path / "files.json"
    policy.write_text(json.dumps({"roots": [str(root)]}))
    assert module.main(["--config-dir", str(config), "policy", "set", "files", str(policy)]) == 0
    first = module.scan_domain("files", state, config)
    assert len(module.present(first, [])["findings"]) == 1
    bad.rename(root / "good-name.txt")
    second = module.scan_domain("files", state, config)
    assert module.present(second, [])["findings"] == []
    assert len(list(state.iterdir())) == 1


def test_failed_attempt_cannot_display_complete_or_clean(tmp_path):
    module = runner()
    snapshot = {"domain": "files", "coverage": {"status": "complete"}, "stale": True,
                "findings": [{"rule": "file.name", "object_id": "f"}], "items": [1],
                "last_attempt": {"coverage": {"status": "unavailable", "errors": ["denied"]}, "findings": []}}
    visible = module.present(snapshot, [])
    assert visible["coverage"]["status"] == "unavailable"
    assert visible["stale"]
    assert len(visible["findings"]) == 1


def test_exception_filters_presentation_without_destroying_observation():
    module = runner()
    entry = {"rule": "file.name", "object_id": "f"}
    snapshot = {"domain": "files", "coverage": {"status": "complete"}, "findings": [entry], "items": []}
    exception = {"domain": "files", **entry, "reason": "active temporary repair", "expires": "2999-01-01"}
    visible = module.present(snapshot, [exception])
    assert visible["findings"] == []
    assert visible["excepted_count"] == 1
    assert snapshot["findings"] == [entry]


def test_connections_are_per_machine_config_read_by_scan(tmp_path):
    from compliance import cli as compliance

    config = tmp_path / "config"
    argv = ["--state-dir", str(tmp_path / "state"), "--config-dir", str(config)]
    assert compliance.main([*argv, "connections", "set", "browser", "port", "9222"]) == 0
    assert compliance.main([*argv, "connections", "set", "browser", "phone-session", "abc=="]) == 0
    assert compliance.main([*argv, "connections", "remove", "browser", "phone-session"]) == 0
    assert compliance.read_json(config / "connections.json", None) == {"browser": {"port": 9222}}


def test_missing_policy_is_unavailable_never_clean(tmp_path):
    module = runner()
    result = module.scan_domain("files", tmp_path / "state", tmp_path / "config")
    assert result["coverage"]["status"] == "unavailable"


def test_policy_set_rejects_non_objects(tmp_path):
    module = runner()
    source = tmp_path / "bad.json"
    source.write_text("[]")
    try:
        module.main(["--config-dir", str(tmp_path), "policy", "set", "files", str(source)])
    except SystemExit as exit:
        assert exit.code == 2
    else:
        raise AssertionError("non-object policy accepted")
    assert not (tmp_path / "policy/files.json").exists()


def test_action_commands_keep_their_own_options(tmp_path, mocker):
    module = runner()
    notes = mocker.patch("compliance.notes.main", return_value=0)
    assert module.main(["--config-dir", str(tmp_path), "notes", "read", "--id", "n1"]) == 0
    notes.assert_called_once_with(["read", "--id", "n1"], tmp_path / "policy/notes.json")
