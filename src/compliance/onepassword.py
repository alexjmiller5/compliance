"""Collect 1Password vault and item metadata without reading secret fields."""

from __future__ import annotations

import re
from collections.abc import Callable

from .common import finding, run_json

EXPECTED_ERRORS = (OSError, RuntimeError, TypeError, ValueError, KeyError)


def _call(runner: Callable[..., object], argv: list[str], timeout: int) -> object:
    return runner(argv, timeout=timeout)


def _message(error: Exception) -> str:
    return " ".join(str(error).split())[:300]


def _legacy_title(title: str, vault: str, rules: list[dict]) -> str | None:
    for rule in rules:
        pattern = str(rule["pattern"]).replace("{vault}", re.escape(vault))
        if re.fullmatch(pattern, title):
            return str(rule["proposed"]).format(vault=vault)
    return None


def _replace_abbreviation(title: str, abbreviations: dict[str, str]) -> str | None:
    proposed = title
    for short, full in abbreviations.items():
        proposed = re.sub(rf"(?i)(?<!\w){re.escape(short)}(?!\w)", full, proposed)
    return proposed if proposed != title else None


def collect(policy: dict, **options: object) -> dict:
    """Return account-wide vault/item metadata and deterministic findings.

    ``runner`` may be injected for fixture tests. The configured command is
    set by the policy's ``command``.
    """

    runner = options.get("runner", run_json)
    timeout = int(options.get("timeout", 60))
    command = [str(part) for part in policy["command"]]
    result: dict = {
        "domain": "onepassword",
        "items": [],
        "findings": [],
        "coverage": {"status": "complete", "errors": []},
    }
    errors: list[str] = result["coverage"]["errors"]

    try:
        raw_vaults = _call(
            runner, command + ["vault", "list", "--format", "json"], timeout
        )
        if not isinstance(raw_vaults, list):
            raise TypeError("vault list did not return a JSON array")
    except EXPECTED_ERRORS as error:
        errors.append(f"vault inventory unavailable: {_message(error)}")
        result["coverage"]["status"] = "unavailable"
        return result

    if policy.get("account_scope") != "full":
        errors.append(
            "account-limited credential: vault inventory includes only visible vaults"
        )

    vault_names: dict[str, str] = {}
    vault_ids: set[str] = set()
    item_ids: set[str] = set()
    for raw in raw_vaults:
        if not isinstance(raw, dict):
            continue
        vault_id, name = str(raw.get("id", "")), str(raw.get("name", ""))
        if not vault_id or not name:
            errors.append(
                "vault inventory contained an entry without a stable ID or name"
            )
            continue
        if vault_id in vault_ids:
            result["findings"].append(
                finding(
                    "onepassword.vault_duplicate_id",
                    vault_id,
                    name,
                    "Duplicate vault ID in inventory",
                )
            )
            continue
        vault_ids.add(vault_id)
        folded = name.casefold()
        if folded in vault_names:
            result["findings"].append(
                finding(
                    "onepassword.vault_duplicate_name",
                    vault_id,
                    name,
                    f"Same name as vault {vault_names[folded]}",
                    "Give each vault a unique canonical title",
                )
            )
        else:
            vault_names[folded] = vault_id

        description = ""
        try:
            details = _call(
                runner,
                command + ["vault", "get", vault_id, "--format", "json"],
                timeout,
            )
            if isinstance(details, dict):
                description = str(details.get("description") or "")
        except EXPECTED_ERRORS as error:
            errors.append(f"vault {vault_id} details unavailable: {_message(error)}")
        result["items"].append(
            {"kind": "vault", "id": vault_id, "name": name, "description": description}
        )
        if not description.strip():
            result["findings"].append(
                finding(
                    "onepassword.vault_missing_description",
                    vault_id,
                    name,
                    "Vault has no description",
                    "Add the policy-required one-sentence ownership and reader description",
                )
            )

        try:
            raw_items = _call(
                runner,
                command + ["item", "list", "--vault", vault_id, "--format", "json"],
                timeout,
            )
            if not isinstance(raw_items, list):
                raise TypeError("item list did not return a JSON array")
        except EXPECTED_ERRORS as error:
            errors.append(
                f"vault {vault_id} item inventory unavailable: {_message(error)}"
            )
            continue

        seen_titles: dict[str, str] = {}
        known_duplicates = {str(i) for i in policy.get("known_duplicate_items", [])}
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            item_id = str(raw_item.get("id", ""))
            title = str(raw_item.get("title", ""))
            category = str(raw_item.get("category", ""))
            tags = [
                str(tag) for tag in raw_item.get("tags", []) if isinstance(tag, str)
            ]
            if not item_id or not title:
                errors.append(
                    f"vault {vault_id} contained item metadata without a stable ID or title"
                )
                continue
            if item_id in item_ids:
                result["findings"].append(
                    finding(
                        "onepassword.item_duplicate_id",
                        item_id,
                        title,
                        "Duplicate item ID in vault inventory",
                    )
                )
            item_ids.add(item_id)
            folded_title = title.casefold()
            if folded_title in seen_titles and item_id not in known_duplicates:
                result["findings"].append(
                    finding(
                        "onepassword.item_duplicate_title",
                        item_id,
                        title,
                        f"Same title as item {seen_titles[folded_title]} in vault {vault_id}",
                        "Give each item a unique canonical title",
                    )
                )
            else:
                seen_titles[folded_title] = item_id

            result["items"].append(
                {
                    "kind": "item",
                    "id": item_id,
                    "vault_id": vault_id,
                    "vault_name": name,
                    "title": title,
                    "category": category,
                    "tags": tags,
                }
            )
            if not tags and name not in policy.get("tag_exempt_vaults", []):
                result["findings"].append(
                    finding(
                        "onepassword.item_missing_tags",
                        item_id,
                        title,
                        f"Item in {name} has no tags",
                        "Add the required sensitivity, category, scope, and type tags",
                    )
                )
            proposed = _legacy_title(title, name, policy.get("legacy_titles", []))
            if proposed:
                result["findings"].append(
                    finding(
                        "onepassword.item_legacy_title",
                        item_id,
                        title,
                        "Legacy item-title shape",
                        proposed,
                    )
                )
            expanded = _replace_abbreviation(title, policy.get("abbreviations", {}))
            if expanded:
                result["findings"].append(
                    finding(
                        "onepassword.item_abbreviated_service",
                        item_id,
                        title,
                        "Abbreviated service name",
                        expanded,
                    )
                )
            clean = " ".join(title.split())
            if clean != title:
                result["findings"].append(
                    finding(
                        "onepassword.item_whitespace",
                        item_id,
                        title,
                        "Stray title whitespace",
                        clean,
                    )
                )
            ssh_policy = policy.get("ssh_key", {})
            if (
                category == ssh_policy.get("category")
                and ssh_policy.get("required_word") not in title
            ):
                required = str(ssh_policy["required_word"])
                result["findings"].append(
                    finding(
                        "onepassword.ssh_key_title",
                        item_id,
                        title,
                        f"SSH-key title lacks {required!r}",
                        f"Rename to {title} SSH Key in the 1Password app",
                    )
                )
            exempt = name in policy.get("owner_prefix_exempt_vaults", [])
            if (
                not exempt
                and category not in {"LOGIN", "SECURE_NOTE"}
                and not title.startswith(f"{name} ")
            ):
                result["findings"].append(
                    finding(
                        "onepassword.item_missing_owner_prefix",
                        item_id,
                        title,
                        f"Non-login item does not begin with its vault title, {name}",
                        f"{name} {title}",
                    )
                )
            fixed = policy.get("fixed_titles", {}).get(name)
            if fixed is not None and title not in fixed:
                result["findings"].append(
                    finding(
                        "onepassword.item_unexpected_fixed_vault_title",
                        item_id,
                        title,
                        f"Title is outside the fixed item set for {name}",
                    )
                )

    service_accounts = policy.get("service_accounts", {"mode": "unavailable"})
    if service_accounts.get("mode") == "command":
        try:
            rows = _call(runner, [str(x) for x in service_accounts["command"]], timeout)
            if not isinstance(rows, list):
                raise TypeError("service account inventory did not return a JSON array")
            for row in rows:
                if isinstance(row, dict):
                    result["items"].append(
                        {
                            "kind": "service_account",
                            "id": str(row.get("id", "")),
                            "name": str(row.get("name", "")),
                        }
                    )
        except EXPECTED_ERRORS as error:
            errors.append(f"service account inventory unavailable: {_message(error)}")
    else:
        errors.append(
            "service account inventory unavailable: installed 1Password CLI has no list operation"
        )

    if errors:
        result["coverage"]["status"] = "partial"
    return result
