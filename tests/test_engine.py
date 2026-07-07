from pathlib import Path

from job.engine import Convention, detect_convention, normalize, should_skip

H = Convention.HYPHENS
U = Convention.UNDERSCORES


# --- normalize ---


def test_space_to_hyphen():
    assert normalize("My File.pdf", H) == "my-file.pdf"


def test_underscore_to_hyphen():
    assert normalize("my_file.pdf", H) == "my-file.pdf"


def test_hyphen_to_underscore():
    assert normalize("my-file.py", U) == "my_file.py"


def test_camel_case_split():
    assert normalize("MyFile.pdf", H) == "my-file.pdf"


def test_acronym_split():
    assert normalize("HTTPServer.py", U) == "http_server.py"


def test_multi_part_extension_preserved():
    assert normalize("My Archive.tar.gz", H) == "my-archive.tar.gz"


def test_version_dots_stay_in_stem():
    assert normalize("report v1.2.pdf", H) == "report-v1.2.pdf"


def test_collapses_separator_runs():
    assert normalize("a -- b__c.txt", H) == "a-b-c.txt"


def test_strips_leading_trailing_separators():
    assert normalize("-file-.txt", H) == "file.txt"


def test_already_conformant_unchanged():
    assert normalize("my-file.pdf", H) == "my-file.pdf"


def test_idempotent():
    for name in ["My Messy File_v2.tar.gz", "SomeCamelCase Thing.txt", "ok.md"]:
        once = normalize(name, H)
        assert normalize(once, H) == once


def test_dotfile_untouched():
    assert normalize(".bashrc", H) == ".bashrc"
    assert normalize(".env.tpl", U) == ".env.tpl"


def test_extension_only_no_stem_untouched():
    assert normalize("---.txt", H) == "---.txt"


# --- detect_convention ---


def test_inside_git_repo_gets_underscores(tmp_path):
    (tmp_path / ".git").mkdir()
    sub = tmp_path / "docs"
    sub.mkdir()
    assert detect_convention(sub / "my-notes.txt") == U


def test_code_extension_outside_git_gets_underscores(tmp_path):
    assert detect_convention(tmp_path / "script.py") == U


def test_plain_file_outside_git_gets_hyphens(tmp_path):
    assert detect_convention(tmp_path / "notes.txt") == H


# --- .naming override ---


def test_naming_override_beats_git_detection(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".naming").write_text("hyphens")
    assert detect_convention(tmp_path / "script.py") == H


def test_naming_override_forces_underscores_in_plain_dir(tmp_path):
    (tmp_path / ".naming").write_text("underscores")
    assert detect_convention(tmp_path / "notes.txt") == U


def test_naming_override_applies_recursively(tmp_path):
    (tmp_path / ".naming").write_text("underscores")
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert detect_convention(deep / "notes.txt") == U


def test_nested_overrides_nearest_wins(tmp_path):
    (tmp_path / ".naming").write_text("underscores")
    inner = tmp_path / "inner"
    inner.mkdir()
    (inner / ".naming").write_text("hyphens")
    assert detect_convention(inner / "script.py") == H
    assert detect_convention(tmp_path / "notes.txt") == U


def test_naming_synonyms_case_and_whitespace(tmp_path):
    for content, expected in [
        ("  Kebab \n", H),
        ("HYPHENS", H),
        ("snake", U),
        ("\tUnderscores\n", U),
    ]:
        (tmp_path / ".naming").write_text(content)
        assert detect_convention(tmp_path / "notes.txt") == expected


def test_invalid_naming_content_ignored_falls_through(tmp_path):
    (tmp_path / ".naming").write_text("camelCase")
    assert detect_convention(tmp_path / "script.py") == U  # auto-detect: code ext
    assert detect_convention(tmp_path / "notes.txt") == H  # auto-detect: default


def test_invalid_naming_content_logs_warning(tmp_path, mocker):
    warn = mocker.patch("job.engine.log.warning")
    (tmp_path / ".naming").write_text("bogus")
    detect_convention(tmp_path / "notes.txt")
    warn.assert_called_once()


def test_naming_search_stops_at_home(tmp_path, monkeypatch):
    (tmp_path / ".naming").write_text("underscores")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    # .naming sits ABOVE $HOME — must not be found
    assert detect_convention(home / "notes.txt") == H


# --- should_skip ---


def test_skips_dotfiles_and_finder_junk():
    assert should_skip(Path("/x/.hidden"))
    assert should_skip(Path("/x/.DS_Store"))
    assert should_skip(Path("/x/Icon\r"))
    assert not should_skip(Path("/x/normal.txt"))


def test_skips_files_under_ignored_dirs():
    assert should_skip(Path("/x/.git/config"))
    assert should_skip(Path("/x/node_modules/pkg/index.js"))
    assert should_skip(Path("/x/.venv/bin/python"))
    assert should_skip(Path("/x/venv/lib/site-packages/click/_utils.py"))
    assert should_skip(Path("/x/__pycache__/mod.pyc"))
    assert not should_skip(Path("/x/src/mod.py"))
