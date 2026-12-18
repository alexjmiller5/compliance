
import pytest


def test_failed_refresh_keeps_complete_observation_and_next_success_replaces_it(tmp_path):
    from compliance.common import save_snapshot

    good = {"domain": "files", "items": [{"id": "file-1"}], "findings": [{"rule": "name", "object_id": "file-1"}], "coverage": {"status": "complete", "errors": []}}
    save_snapshot(tmp_path, good)
    partial = {"domain": "files", "items": [], "findings": [], "coverage": {"status": "unavailable", "errors": ["permission denied"]}}
    stale = save_snapshot(tmp_path, partial)
    assert stale["items"] == [{"id": "file-1"}]
    assert stale["stale"] is True
    assert stale["last_attempt"]["coverage"]["status"] == "unavailable"
    fresh = save_snapshot(tmp_path, {**good, "items": [], "findings": []})
    assert fresh["stale"] is False
    assert fresh["findings"] == []
    assert "last_attempt" not in fresh
    assert (tmp_path / "files.json").stat().st_mode & 0o777 == 0o600
    assert len(list(tmp_path.iterdir())) == 1


def test_partial_first_observation_is_not_clean(tmp_path):
    from compliance.common import save_snapshot

    result = save_snapshot(tmp_path, {"domain": "notes", "items": [], "findings": [], "coverage": {"status": "partial", "errors": ["account unavailable"]}})
    assert result["coverage"]["status"] == "partial"
    assert result["stale"] is True


def test_expired_exception_does_not_hide_current_finding():
    from compliance.common import apply_exceptions

    findings = [{"rule": "file.name", "object_id": "/sample", "title": "Bad name"}]
    old = {"domain": "files", "rule": "file.name", "object_id": "/sample", "reason": "temporary", "expires": "2000-01-01"}
    assert apply_exceptions("files", findings, [old]) == findings
    active = {**old, "expires": "2999-01-01"}
    assert apply_exceptions("files", findings, [active]) == []
    assert apply_exceptions("notes", findings, [active]) == findings
    forever = {key: value for key, value in old.items() if key != "expires"}
    assert apply_exceptions("files", findings, [forever]) == findings


def test_policy_is_json_state_and_missing_or_invalid_policy_fails(tmp_path):
    from compliance.common import load_policy

    path = tmp_path / "files.json"
    with pytest.raises(ValueError):
        load_policy(path)
    path.write_text('{"allowed": ["one"]}')
    assert load_policy(path) == {"allowed": ["one"]}
    path.write_text('["not", "an", "object"]')
    with pytest.raises(TypeError):
        load_policy(path)


def test_snapshot_rejects_unsafe_domain_path(tmp_path):
    from compliance.common import save_snapshot

    with pytest.raises(ValueError):
        save_snapshot(tmp_path, {"domain": "../elsewhere", "coverage": {"status": "complete"}, "items": [], "findings": []})


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
