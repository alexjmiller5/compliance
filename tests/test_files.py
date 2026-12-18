


def policy(root):
    return {"roots": [str(root)], "exclude_dirs": [".git", "node_modules", ".venv", "venv", "__pycache__"], "allowed_children": {str(root): ["work"]}, "special_names": ["README.md", ".gitignore"], "default_convention": "kebab", "contexts": [], "extension_conventions": {".py": "snake"}}


def test_full_scan_catches_renamed_existing_file_and_new_disallowed_root(tmp_path):
    from compliance.files import collect

    work = tmp_path / "work"
    work.mkdir()
    source = work / "good-name.txt"
    source.write_text("untouched content")
    first = collect(policy(tmp_path))
    assert first["findings"] == []
    source.rename(work / "Bad Name.txt")
    (tmp_path / "random").mkdir()
    second = collect(policy(tmp_path))
    by_rule = {x["rule"]: x for x in second["findings"]}
    assert by_rule["file.name"]["proposed"].endswith("bad-name.txt")
    assert by_rule["file.location"]["object_id"] == str(tmp_path / "random")
    assert second["coverage"]["status"] == "complete"


def test_prunes_dependencies_but_checks_other_hidden_names_and_symlinks(tmp_path):
    from compliance.files import collect

    root = tmp_path / "root"
    root.mkdir()
    work = root / "work"
    work.mkdir()
    dep = work / "node_modules"
    dep.mkdir()
    (dep / "Not Checked.txt").write_text("ignored")
    (work / ".Bad Hidden").write_text("visible to name check")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "Outside Bad.txt").write_text("not traversed")
    (work / "outside-link").symlink_to(outside, target_is_directory=True)
    result = collect(policy(root))
    paths = {x["path"] for x in result["items"]}
    assert str(dep / "Not Checked.txt") not in paths
    assert str(work / "outside-link") in paths
    assert not any("Outside Bad" in x for x in paths)
    assert any(x["object_id"].endswith(".Bad Hidden") for x in result["findings"])


def test_language_and_declared_context_rules_do_not_blanket_normalize_git_repos(tmp_path):
    from compliance.files import collect

    work = tmp_path / "work"
    work.mkdir()
    (work / ".git").mkdir()
    for name in ["README.md", "some_module.py", "some-file.js", "_private.py"]:
        (work / name).write_text("")
    result = collect(policy(tmp_path))
    assert result["findings"] == []


def test_missing_root_and_collision_are_explicit(tmp_path):
    from compliance.files import collect

    work = tmp_path / "work"
    work.mkdir()
    (work / "bad-name.txt").write_text("")
    (work / "Bad Name.txt").write_text("")
    configured = policy(tmp_path)
    configured["roots"].append(str(tmp_path / "absent"))
    result = collect(configured)
    assert result["coverage"]["status"] == "partial"
    assert any(x["rule"] == "file.collision" for x in result["findings"])


def test_naming_exemption_does_not_authorize_root_placement(tmp_path):
    from compliance.files import collect

    (tmp_path / "README.md").write_text("")
    result = collect(policy(tmp_path))
    assert any(x["rule"] == "file.location" for x in result["findings"])


def test_allowed_folder_name_is_not_permission_for_a_loose_file(tmp_path):
    from compliance.files import collect

    (tmp_path / "work").write_text("")
    configured = {**policy(tmp_path), "folders_only": [str(tmp_path)]}
    result = collect(configured)
    assert any(x["rule"] == "file.location" for x in result["findings"])


def test_preserved_app_tree_is_enumerated_without_rename_suggestions(tmp_path):
    from compliance.files import collect

    work = tmp_path / "work"
    work.mkdir()
    (work / "App Data.py").write_text("")
    configured = {**policy(tmp_path), "contexts": [{"path": str(work), "convention": "preserve"}]}
    result = collect(configured)
    assert len(result["items"]) == 2
    assert result["findings"] == []


def test_dependency_root_placement_is_checked_before_pruning(tmp_path):
    from compliance.files import collect

    (tmp_path / "node_modules").mkdir()
    result = collect(policy(tmp_path))
    assert any(x["rule"] == "file.location" for x in result["findings"])


def test_icloud_logical_name_is_checked_without_opening_contents(tmp_path):
    from compliance.files import collect

    work = tmp_path / "work"
    work.mkdir()
    (work / ".Bad Name.txt.icloud").write_text("")
    result = collect({**policy(tmp_path), "special_patterns": [".*.icloud"]})
    assert any(x["rule"] == "file.name" and x["proposed"].endswith("bad-name.txt") for x in result["findings"])


def test_explicit_allowed_folder_spelling_is_canonical(tmp_path):
    from compliance.files import collect

    (tmp_path / "Automator").mkdir()
    configured = {**policy(tmp_path), "allowed_children": {str(tmp_path): ["Automator"]}}
    assert collect(configured)["findings"] == []


def test_scripts_directories_keep_kebab_python_names(tmp_path):
    from compliance.files import collect

    (tmp_path / "proj/scripts").mkdir(parents=True)
    (tmp_path / "proj/scripts/cf-access.py").write_text("")
    (tmp_path / "proj/cf-access.py").write_text("")
    policy = {"roots": [str(tmp_path)], "default_convention": "kebab", "extension_conventions": {".py": "snake"}, "extension_exempt_dirs": ["scripts"]}
    flagged = {f["object_id"] for f in collect(policy)["findings"]}
    assert str(tmp_path / "proj/cf-access.py") in flagged
    assert str(tmp_path / "proj/scripts/cf-access.py") not in flagged


def test_context_star_matches_one_segment_and_inherits_downward(tmp_path):
    from compliance.files import collect

    (tmp_path / "coding/proj/data/export").mkdir(parents=True)
    (tmp_path / "coding/proj/data/export/Raw File.csv").write_text("")
    (tmp_path / "coding/proj/src").mkdir()
    (tmp_path / "coding/proj/src/Bad Name.txt").write_text("")
    policy = {"roots": [str(tmp_path)], "default_convention": "kebab", "contexts": [
        {"path": f"{tmp_path}/coding/*", "convention": "source"},
        {"path": f"{tmp_path}/coding/*/data", "convention": "preserve"},
    ]}
    flagged = {f["object_id"] for f in collect(policy)["findings"] if f["rule"] == "file.name"}
    assert str(tmp_path / "coding/proj/src/Bad Name.txt") in flagged
    assert str(tmp_path / "coding/proj/data/export/Raw File.csv") not in flagged


def test_voice_memos_live_recordings_are_findings_deleted_ignored_absent_unavailable(tmp_path):
    import sqlite3

    from compliance.files import collect

    library = tmp_path / "Recordings"
    library.mkdir()
    db = sqlite3.connect(library / "CloudRecordings.db")
    db.execute("CREATE TABLE ZCLOUDRECORDING (Z_PK INTEGER PRIMARY KEY, ZDATE REAL, ZENCRYPTEDTITLE TEXT, ZCUSTOMLABEL TEXT, ZPATH TEXT, ZUNIQUEID TEXT, ZEVICTIONDATE REAL)")
    db.execute("INSERT INTO ZCLOUDRECORDING VALUES (1, 800000000, 'Sample Live Memo', NULL, '20260125 120000-AAAA.m4a', 'AAAA', NULL)")
    db.execute("INSERT INTO ZCLOUDRECORDING VALUES (2, 800000000, 'Sample Deleted Memo', NULL, '20260125 120000-BBBB.m4a', 'BBBB', 813000000)")
    db.commit()
    db.close()
    work = tmp_path / "work"
    work.mkdir()
    configured = {**policy(tmp_path), "voice_memos": {"library": str(library), "archive": str(tmp_path / "archive")}}
    result = collect(configured)
    memos = [f for f in result["findings"] if f["rule"] == "file.voice-memos-empty"]
    assert [f["object_id"] for f in memos] == ["AAAA"]
    assert " - Sample Live Memo.m4a" in memos[0]["proposed"] and "delete in Voice Memos" in memos[0]["proposed"]
    assert result["coverage"]["voice_memos"]["status"] == "complete"
    assert result["coverage"]["status"] == "complete"

    configured["voice_memos"]["library"] = str(tmp_path / "absent")
    absent = collect(configured)
    assert absent["coverage"]["voice_memos"]["status"] == "unavailable"
    assert not any(f["rule"] == "file.voice-memos-empty" for f in absent["findings"])


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-q"]))
