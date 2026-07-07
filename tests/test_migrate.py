from pathlib import Path

from job.migrate import build_plan, render


def make(p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")


# --- build_plan ---


def test_conformant_files_excluded_and_counted(tmp_path):
    make(tmp_path / "already-fine.txt")
    make(tmp_path / "My File.txt")
    plan = build_plan(tmp_path)
    assert plan.conformant == 1
    assert [(e.rel, e.new_name) for e in plan.renames] == [("My File.txt", "my-file.txt")]
    assert plan.git_renames == []
    assert plan.collisions == []


def test_git_repo_files_go_to_separate_section(tmp_path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    make(tmp_path / "repo" / "My Module.py")
    make(tmp_path / "Loose File.txt")
    plan = build_plan(tmp_path)
    assert [(e.rel, e.new_name) for e in plan.git_renames] == [
        ("repo/My Module.py", "my_module.py")
    ]
    assert [(e.rel, e.new_name) for e in plan.renames] == [("Loose File.txt", "loose-file.txt")]


def test_sibling_collision_needs_human_decision(tmp_path):
    make(tmp_path / "My File.txt")
    make(tmp_path / "My_File.txt")
    plan = build_plan(tmp_path)
    assert plan.renames == []
    assert len(plan.collisions) == 1


def test_target_exists_collision(tmp_path):
    make(tmp_path / "My File.txt")
    make(tmp_path / "my-file.txt")  # conformant, already occupies the target
    plan = build_plan(tmp_path)
    assert plan.renames == []
    assert len(plan.collisions) == 1
    assert plan.conformant == 1


def test_case_only_rename_is_not_a_collision(tmp_path):
    make(tmp_path / "FOO.txt")
    plan = build_plan(tmp_path)
    assert [(e.rel, e.new_name) for e in plan.renames] == [("FOO.txt", "foo.txt")]
    assert plan.collisions == []


def test_directories_are_candidates_reported_deepest_first(tmp_path):
    make(tmp_path / "Outer Dir" / "Inner Dir" / "Some File.txt")
    plan = build_plan(tmp_path)
    assert [e.rel for e in plan.renames] == [
        "Outer Dir/Inner Dir/Some File.txt",
        "Outer Dir/Inner Dir",
        "Outer Dir",
    ]
    assert [e.is_dir for e in plan.renames] == [False, True, True]


def test_skip_predicate_applies(tmp_path):
    make(tmp_path / "node_modules" / "Some Pkg" / "Bad Name.js")
    make(tmp_path / ".hidden" / "Bad Name.txt")
    make(tmp_path / ".DS_Store")
    plan = build_plan(tmp_path)
    assert plan.renames == [] and plan.git_renames == [] and plan.collisions == []
    assert plan.conformant == 0


def test_naming_dotfile_override_respected(tmp_path):
    (tmp_path / "forced").mkdir()
    (tmp_path / "forced" / ".naming").write_text("underscores")
    make(tmp_path / "forced" / "My File.txt")
    plan = build_plan(tmp_path)
    assert ("forced/My File.txt", "my_file.txt") in [(e.rel, e.new_name) for e in plan.renames]


def test_build_plan_never_renames(tmp_path):
    make(tmp_path / "My File.txt")
    make(tmp_path / "Outer Dir" / "CamelCase.pdf")
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    build_plan(tmp_path)
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before


# --- render ---


def test_render_is_well_formed_markdown(tmp_path):
    make(tmp_path / "My File.txt")
    make(tmp_path / "Clash A.txt")
    make(tmp_path / "Clash_A.txt")
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    make(tmp_path / "repo" / "My Module.py")
    out = render([build_plan(tmp_path)])
    assert f"## Root: {tmp_path}" in out
    assert "| `My File.txt` | `my-file.txt` |" in out
    assert "Code repos" in out and "| `repo/My Module.py` | `my_module.py` |" in out
    assert "NEEDS HUMAN DECISION" in out
    assert "1 conformant / 2 to rename / 1 collisions" in out  # repo dir is conformant
    assert "DRY RUN" in out and "iCloud" in out
