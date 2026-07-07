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
    assert should_skip(Path("/x/__pycache__/mod.pyc"))
    assert not should_skip(Path("/x/src/mod.py"))
