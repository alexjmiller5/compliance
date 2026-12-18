from __future__ import annotations

from compliance import onepassword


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


def policy(*, full_account: bool = True) -> dict:
    return {
        "command": ["vault-cli" if full_account else "op"],
        "account_scope": "full" if full_account else "visible",
        "service_accounts": {"mode": "unavailable"},
        "owner_prefix_exempt_vaults": ["Personal", "Apple Signing"],
        "fixed_titles": {"Apple Signing": ["Apple Distribution Cert"]},
        "abbreviations": {"bofa": "Bank of America"},
        "legacy_titles": [
            {"pattern": "^{vault} Env$", "proposed": "{vault} ENV"},
            {"pattern": "^Modal .+$", "proposed": "{vault} CI Modal Token"},
        ],
    }


def responses(
    command: str = "vault-cli",
) -> dict[tuple[str, ...], object | Exception]:
    return {
        (command, "vault", "list", "--format", "json"): [
            {"id": "vault-a", "name": "Project One"},
            {"id": "vault-b", "name": "Project One"},
        ],
        (command, "vault", "get", "vault-a", "--format", "json"): {
            "id": "vault-a",
            "name": "Project One",
            "description": "Project credentials",
        },
        (command, "vault", "get", "vault-b", "--format", "json"): {
            "id": "vault-b",
            "name": "Project One",
            "description": "Project credentials",
        },
        (command, "item", "list", "--vault", "vault-a", "--format", "json"): [
            {
                "id": "item-1",
                "title": "Project One Env",
                "category": "API_CREDENTIAL",
                "tags": [],
                "fields": [{"id": "credential", "value": "must-not-leak"}],
            },
            {
                "id": "item-1",
                "title": "Project One Env",
                "category": "API_CREDENTIAL",
                "tags": ["Projects"],
            },
        ],
        (command, "item", "list", "--vault", "vault-b", "--format", "json"): [
            {
                "id": "item-2",
                "title": "bofa Login",
                "category": "LOGIN",
                "tags": ["Sensitive"],
            }
        ],
    }


def test_collect_reports_duplicates_missing_tags_and_sanitizes_metadata() -> None:
    result = onepassword.collect(policy(), runner=FakeRunner(responses()))

    rules = {finding["rule"] for finding in result["findings"]}
    assert result["domain"] == "onepassword"
    assert result["coverage"]["status"] == "partial"
    assert {
        "onepassword.vault_duplicate_name",
        "onepassword.item_duplicate_id",
        "onepassword.item_duplicate_title",
        "onepassword.item_missing_tags",
        "onepassword.item_legacy_title",
        "onepassword.item_abbreviated_service",
    } <= rules
    assert any(
        "service account" in error.lower() for error in result["coverage"]["errors"]
    )
    serialized = repr(result)
    assert "must-not-leak" not in serialized
    assert "fields" not in serialized


def test_account_limited_inventory_never_claims_complete() -> None:
    fake = FakeRunner(responses("op"))

    result = onepassword.collect(policy(full_account=False), runner=fake)

    assert result["coverage"]["status"] == "partial"
    assert any(
        "account" in error.lower() and "limited" in error.lower()
        for error in result["coverage"]["errors"]
    )


def test_failed_vault_list_is_unavailable() -> None:
    fake = FakeRunner(
        {
            ("vault-cli", "vault", "list", "--format", "json"): RuntimeError(
                "not signed in"
            )
        }
    )

    result = onepassword.collect(policy(), runner=fake)

    assert result["items"] == []
    assert result["coverage"]["status"] == "unavailable"
    assert "not signed in" in result["coverage"]["errors"][0]


def test_known_duplicate_titles_are_not_findings() -> None:
    baseline = onepassword.collect(policy(), runner=FakeRunner(responses()))
    duplicates = [f["object_id"] for f in baseline["findings"] if f["rule"] == "onepassword.item_duplicate_title"]
    assert duplicates

    allowed = {**policy(), "known_duplicate_items": duplicates}
    result = onepassword.collect(allowed, runner=FakeRunner(responses()))

    assert not [f for f in result["findings"] if f["rule"] == "onepassword.item_duplicate_title"]


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-q"]))
