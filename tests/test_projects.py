from __future__ import annotations

import base64
import json
from pathlib import Path

from compliance import projects


class FakeRunner:
    def __init__(self, responses: dict[tuple[str, ...], object | Exception]):
        self.responses = responses
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, argv: list[str], timeout: int = 60) -> object:
        key = tuple(argv)
        self.calls.append(key)
        value = self.responses[key]
        if isinstance(value, Exception):
            raise value
        return value


class FakeHTTP:
    def __init__(self, responses: dict[str, object]):
        self.responses = responses
        self.calls: list[str] = []

    def __call__(self, url: str, token: str, timeout: int = 60) -> object:
        assert token == "test-token"
        self.calls.append(url)
        return self.responses[url]


def encoded(text: str) -> dict:
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


def make_policy(root: Path) -> dict:
    return {
        "github": {
            "owner_command": ["gh", "api", "user"],
            "repo_limit": 1000,
            "approved_profile_omissions": ["approved-library"],
        },
        "catalog": {
            "command": ["soma", "sql", "select projects"],
            "historic_statuses": ["Canceled", "Completed"],
        },
        "local": {
            "roots": [str(root)],
            "ignored_directories": [],
            "name_check_exempt": [],
            "source_files": [
                "README.md",
                "package.json",
                "wrangler.jsonc",
                "App/App.entitlements",
                "App/Assets.xcassets/AppIcon.appiconset/icon.png",
                ".env.tpl",
            ],
            "icon_patterns": ["favicon.svg", "**/AppIcon.appiconset/*.png"],
            "icon_extensions": [".svg", ".png", ".ico", ".icns"],
            "icon_terms": ["icon", "favicon", "logo", "appicon"],
            "icon_asset_directories": ["assets", "static", "public", "AppIcon.appiconset"],
            "icon_max_root_depth": 2,
            "manifest_names": ["manifest.json", "manifest.webmanifest"],
            "entrypoint_files": ["package.json", "app.py", "src/main.py"],
        },
        "naming": {
            "durability_exempt": ["approved-library"],
            "banned_tokens": ["provider", "tool"],
            "legacy_names": {"old-name": "new-name"},
            "non_project_vaults": ["Personal"],
            "immutable_identifiers": {},
        },
        "vaults": {"command": ["vault-cli"], "account_scope": "full"},
        "providers": {
            "cloudflare": [
                {
                    "resource": "d1",
                    "command": ["wrangler", "d1", "list", "--json"],
                    "name_fields": ["name"],
                    "id_fields": ["uuid"],
                },
                {
                    "resource": "r2",
                    "command": ["wrangler", "r2", "bucket", "list", "--json"],
                    "name_fields": ["name"],
                    "id_fields": [],
                },
            ],
            "modal": [
                {
                    "resource": "app",
                    "command": ["modal", "app", "list", "--json"],
                    "name_fields": ["Description"],
                    "id_fields": ["App ID"],
                }
            ],
        },
    }


def make_repo(root: Path) -> None:
    repo = root / "new-name"
    (repo / "App/Assets.xcassets/AppIcon.appiconset").mkdir(parents=True)
    (repo / "README.md").write_text("# Old Name\n\nClone old-name to run it.\n")
    (repo / "package.json").write_text(
        json.dumps({"name": "old-name", "scripts": {"start": "vite"}})
    )
    (repo / "wrangler.jsonc").write_text(
        '{"name":"new-name","d1_databases":[{"database_name":"new-name-db"}]}'
    )
    (repo / "App/App.entitlements").write_text("com.example.new-name")
    (repo / ".env.tpl").write_text("TOKEN=op://New Name/New Name ENV/TOKEN\n")
    (repo / "App/Assets.xcassets/AppIcon.appiconset/icon.png").write_bytes(b"png")


def fake_responses(
    owner: str = "example-owner",
) -> dict[tuple[str, ...], object | Exception]:
    repos = [
        {
            "id": "repo-1",
            "name": "new-name",
            "nameWithOwner": f"{owner}/new-name",
            "description": "",
            "repositoryTopics": [],
            "defaultBranchRef": {"name": "trunk"},
            "visibility": "PUBLIC",
            "isPrivate": False,
            "isFork": False,
            "isArchived": False,
            "url": f"https://github.example/{owner}/new-name",
            "homepageUrl": "",
        },
        {
            "id": "repo-2",
            "name": "approved-library",
            "nameWithOwner": f"{owner}/approved-library",
            "description": "Library description",
            "repositoryTopics": [{"name": "python"}],
            "defaultBranchRef": {"name": "main"},
            "visibility": "PUBLIC",
            "isPrivate": False,
            "isFork": False,
            "isArchived": False,
            "url": f"https://github.example/{owner}/approved-library",
            "homepageUrl": "",
        },
    ]
    fields = "id,name,nameWithOwner,description,repositoryTopics,defaultBranchRef,visibility,isPrivate,isFork,isArchived,url,homepageUrl"
    return {
        ("gh", "api", "user"): {"login": owner},
        ("gh", "repo", "list", owner, "--limit", "1000", "--json", fields): repos,
        (
            "gh",
            "api",
            f"repos/{owner}/{owner}/readme",
        ): encoded(
            f"- 🚀 **[new-name](https://github.example/{owner}/new-name)** - thing\n"
            f'<img src="https://raw.githubusercontent.com/{owner}/new-name/main/favicon.svg" width="16" height="16">\n'
        ),
        ("soma", "sql", "select projects"): [
            {
                "id": "page-1",
                "source_page_url": "https://notion.example/page-1",
                "title": "New Name",
                "status": "In Progress",
                "github_repos": f"https://github.example/{owner}/new-name",
            },
            {
                "id": "page-2",
                "source_page_url": "",
                "title": "Old Thing",
                "status": "Completed",
                "github_repos": f"https://github.example/{owner}/gone",
            },
        ],
        ("vault-cli", "vault", "list", "--format", "json"): [
            {"id": "vault-1", "name": "New Name"}
        ],
        ("wrangler", "d1", "list", "--json"): [{"uuid": "d1-1", "name": "new-name-db"}],
        ("wrangler", "r2", "bucket", "list", "--json"): RuntimeError("scope denied"),
        ("modal", "app", "list", "--json"): [
            {"App ID": "app-1", "Description": "new-name"}
        ],
        (
            "gh",
            "api",
            f"repos/{owner}/approved-library/readme?ref=main",
        ): encoded("# Approved Library\n\nCurrent documentation.\n"),
        (
            "gh",
            "api",
            f"repos/{owner}/approved-library/git/trees/main?recursive=1",
        ): {
            "tree": [
                {"path": "assets/product-logo.svg", "type": "blob"},
                {"path": "src/icons/action.svg", "type": "blob"},
            ]
        },
    }


def test_collect_joins_catalog_and_gathers_review_evidence(tmp_path: Path) -> None:
    make_repo(tmp_path)

    result = projects.collect(
        make_policy(tmp_path), runner=FakeRunner(fake_responses())
    )

    rules = {finding["rule"] for finding in result["findings"]}
    assert result["domain"] == "projects"
    assert result["coverage"]["status"] == "partial"
    assert {
        "projects.repo_missing_description",
        "projects.repo_missing_topics",
        "projects.profile_emoji_fallback",
        "projects.profile_stale_default_branch",
        "projects.source_name_drift",
        "projects.readme_contradiction",
    } <= rules
    assert "projects.profile_missing" not in rules
    assert any(
        item.get("kind") == "project" and item.get("repo_id") == "repo-1"
        for item in result["items"]
    )
    project = next(item for item in result["items"] if item.get("kind") == "project")
    assert project["title"] == "New Name"
    assert project["notion_page_id"] == "page-1"
    assert "projects.catalog_repo_missing" not in rules
    assert project["icon_candidates"]
    assert project["readme_excerpt"]
    assert project["entrypoint_excerpt"]
    assert project["source_identifiers"]["package"] == ["old-name"]
    assert any(
        item.get("kind") == "provider_resource" and item.get("provider") == "cloudflare"
        for item in result["items"]
    )
    assert any("scope denied" in error for error in result["coverage"]["errors"])


def test_profile_approved_omission_is_not_flagged(tmp_path: Path) -> None:
    make_repo(tmp_path)
    result = projects.collect(
        make_policy(tmp_path), runner=FakeRunner(fake_responses())
    )

    missing = {
        finding["object_id"]
        for finding in result["findings"]
        if finding["rule"] == "projects.profile_missing"
    }
    assert "repo-2" not in missing


def test_profile_missing_public_repo_is_actionable(tmp_path: Path) -> None:
    make_repo(tmp_path)
    fixture = fake_responses()
    fixture[("gh", "api", "repos/example-owner/example-owner/readme")] = encoded(
        "# Profile\n"
    )

    result = projects.collect(make_policy(tmp_path), runner=FakeRunner(fixture))

    missing = [f for f in result["findings"] if f["rule"] == "projects.profile_missing"]
    assert {f["object_id"] for f in missing} == {"repo-1"}
    assert (
        missing[0]["proposed"]
        == "Add new-name to the profile README or record an approved omission"
    )


def test_renamed_default_branch_and_incomplete_provider_inventory_are_explicit(
    tmp_path: Path,
) -> None:
    make_repo(tmp_path)

    result = projects.collect(
        make_policy(tmp_path), runner=FakeRunner(fake_responses())
    )

    assert any(
        f["rule"] == "projects.profile_stale_default_branch" for f in result["findings"]
    )
    assert result["coverage"]["status"] == "partial"
    assert any(
        "cloudflare r2" in error.lower() for error in result["coverage"]["errors"]
    )


def test_account_limited_vault_inventory_does_not_flag_unseen_project_vaults(
    tmp_path: Path,
) -> None:
    make_repo(tmp_path)
    current_policy = make_policy(tmp_path)
    current_policy["vaults"] = {"command": ["op"], "account_scope": "visible"}
    fixture = fake_responses()
    fixture[("op", "vault", "list", "--format", "json")] = [
        {"id": "agent-vault", "name": "AI Agent"}
    ]

    result = projects.collect(current_policy, runner=FakeRunner(fixture))

    assert not any(
        f["rule"] == "projects.bootstrap_vault_missing" for f in result["findings"]
    )
    assert any("account-limited" in error for error in result["coverage"]["errors"])


def test_cloudflare_rest_inventory_paginates_without_persisting_token(
    tmp_path: Path,
) -> None:
    make_repo(tmp_path)
    current_policy = make_policy(tmp_path)
    current_policy["providers"]["cloudflare"] = [
        {
            "resource": "workers",
            "api_path": "workers/scripts",
            "result_path": ["result"],
            "name_fields": ["id"],
            "id_fields": ["tag", "id"],
            "pagination": "none",
        },
        {
            "resource": "r2",
            "api_path": "r2/buckets",
            "result_path": ["result", "buckets"],
            "name_fields": ["name"],
            "id_fields": [],
            "pagination": "cursor",
        },
    ]
    current_policy["provider_auth"] = {
        "cloudflare": {
            "base_url": "https://api.example/client/v4",
            "account_id": "account-id",
            "token_env": "TEST_CF_TOKEN",
            "token_command": ["op", "read", "op://vault/item/credential"],
        }
    }
    http = FakeHTTP(
        {
            "https://api.example/client/v4/accounts/account-id/workers/scripts": {
                "success": True,
                "result": [{"id": "new-name", "tag": "worker-stable"}],
            },
            "https://api.example/client/v4/accounts/account-id/r2/buckets?per_page=1000": {
                "success": True,
                "result": {"buckets": [{"name": "new-name-assets"}]},
                "result_info": {"cursor": "next"},
            },
            "https://api.example/client/v4/accounts/account-id/r2/buckets?per_page=1000&cursor=next": {
                "success": True,
                "result": {"buckets": [{"name": "new-name-archive"}]},
                "result_info": {},
            },
        }
    )

    result = projects.collect(
        current_policy,
        runner=FakeRunner(fake_responses()),
        http_get=http,
        read_secret=lambda _argv, _timeout: "test-token",
    )

    resources = [item for item in result["items"] if item.get("kind") == "provider_resource"]
    assert {(item["resource"], item["name"]) for item in resources} >= {
        ("workers", "new-name"),
        ("r2", "new-name-assets"),
        ("r2", "new-name-archive"),
    }
    assert "test-token" not in repr(result)
    assert len(http.calls) == 3


def test_remote_public_repo_gets_readme_and_broad_icon_evidence(tmp_path: Path) -> None:
    make_repo(tmp_path)

    result = projects.collect(
        make_policy(tmp_path), runner=FakeRunner(fake_responses())
    )

    remote = next(item for item in result["items"] if item.get("repo") == "approved-library")
    assert remote["readme_excerpt"].startswith("# Approved Library")
    assert remote["icon_candidates"] == ["assets/product-logo.svg"]


def test_remote_public_repo_without_readme_is_a_finding_not_a_coverage_error(tmp_path: Path) -> None:
    make_repo(tmp_path)
    fixture = fake_responses()
    fixture[("gh", "api", "repos/example-owner/approved-library/readme?ref=main")] = RuntimeError(
        "gh exited 1"
    )

    result = projects.collect(make_policy(tmp_path), runner=FakeRunner(fixture))

    rules = {(item["rule"], item["title"]) for item in result["findings"]}
    assert ("projects.readme_missing", "approved-library") in rules
    assert not any("approved-library" in error for error in result["coverage"]["errors"])


def test_derived_component_names_and_template_placeholders_are_not_drift(tmp_path: Path) -> None:
    make_repo(tmp_path)
    repo = tmp_path / "new-name"
    (repo / "package.json").write_text(json.dumps({"name": "new-name-hub"}))
    (repo / ".env.tpl").write_text("A=op://CHANGEME-vault/item/field\n")

    result = projects.collect(make_policy(tmp_path), runner=FakeRunner(fake_responses()))

    rules = {item["rule"] for item in result["findings"] if item["title"] == "new-name"}
    assert "projects.source_name_drift" not in rules
    assert "projects.bootstrap_vault_missing" not in rules


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-q"]))
