"""Collect project catalog, repository, local-source, vault, and provider evidence."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

from .common import finding, run_json

EXPECTED_ERRORS = (OSError, RuntimeError, TypeError, ValueError, KeyError)


def _call(runner: Callable[..., object], argv: list[str], timeout: int) -> object:
    return runner(argv, timeout=timeout)


def _message(error: Exception) -> str:
    return " ".join(str(error).split())[:300]


def _catalog_projects(
    policy: dict, runner: Callable[..., object], timeout: int
) -> list[dict]:
    rows = _call(runner, [str(x) for x in policy["command"]], timeout)
    if not isinstance(rows, list):
        raise TypeError("project catalog did not return a JSON array")
    return [
        {
            "id": str(row.get("id") or ""),
            "url": str(row.get("source_page_url") or ""),
            "title": str(row.get("title") or ""),
            "status": str(row.get("status") or ""),
            "repos": _repo_names(str(row.get("github_repos") or "")),
        }
        for row in rows
        if isinstance(row, dict)
    ]


def _repo_names(text: str) -> list[str]:
    names: list[str] = []
    for token in re.split(r"[\s,]+", text):
        match = re.search(
            r"(?:https?://[^/]+/)?[^/\s]+/([\w.-]+?)(?:\.git)?$", token.strip()
        )
        if match and match.group(1) not in names:
            names.append(match.group(1))
    return names


def _decode_file(payload: object) -> str:
    if not isinstance(payload, dict):
        raise TypeError("GitHub file response was not a JSON object")
    content = str(payload.get("content", ""))
    if payload.get("encoding") == "base64":
        return base64.b64decode(content).decode(errors="replace")
    return content


def _excerpt(text: str, limit: int = 700) -> str:
    excerpt = "\n".join(line.rstrip() for line in text.splitlines()[:16]).strip()
    excerpt = re.sub(r"(?i)\bBearer\s+\S+", "Bearer <redacted>", excerpt)
    excerpt = re.sub(r"op://[^\s)`]+", "op://<redacted>", excerpt)
    excerpt = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "<email>", excerpt)
    return excerpt[:limit]


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except (OSError, UnicodeError):
        return ""


def _matching_files(repo: Path, patterns: list[str], excluded: set[str]) -> list[Path]:
    matches: list[Path] = []
    for directory, children, filenames in os.walk(repo, followlinks=False):
        children[:] = [
            name
            for name in children
            if name not in excluded and not (Path(directory) / name).is_symlink()
        ]
        base = Path(directory)
        for filename in filenames:
            path = base / filename
            relative = path.relative_to(repo)
            if any(relative.match(pattern) for pattern in patterns):
                matches.append(path)
    return sorted(matches)


def _icon_candidate(path: str | Path, policy: dict) -> bool:
    relative = Path(path)
    filename = relative.name.lower()
    if relative.suffix.lower() not in set(policy.get("icon_extensions", [])):
        return False
    if "apple-touch-icon" in filename:
        return False
    if not any(term.lower() in filename for term in policy.get("icon_terms", [])):
        return False
    allowed_parents = {
        str(directory).lower() for directory in policy.get("icon_asset_directories", [])
    }
    return len(relative.parts) <= int(policy.get("icon_max_root_depth", 2)) or bool(
        {part.lower() for part in relative.parts[:-1]} & allowed_parents
    )


def _manifest_icons(text: str) -> list[str]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return []
    return [
        str(icon["src"]).lstrip("/")
        for icon in value.get("icons", [])
        if isinstance(icon, dict) and icon.get("src")
    ]


def _entrypoint_evidence(path: Path) -> str:
    text = _read(path)
    if path.name == "package.json":
        try:
            scripts = sorted(json.loads(text).get("scripts", {}))
        except json.JSONDecodeError:
            scripts = []
        return json.dumps({"file": str(path.name), "scripts": scripts})
    symbols = re.findall(r"(?m)^(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)", text)
    return json.dumps({"file": str(path.name), "symbols": symbols[:20]})


def _source_evidence(repo: Path, policy: dict) -> dict:
    source_files = [str(name) for name in policy.get("source_files", [])]
    excluded = set(policy.get("source_excluded_directories", []))
    evidence: dict = {
        "readme_excerpt": "",
        "entrypoint_excerpt": "",
        "icon_candidates": [],
        "source_identifiers": {"package": [], "deploy": [], "apple": [], "nix": []},
        "bootstrap_vault_refs": [],
        "_readme_text": "",
    }
    readme = repo / "README.md"
    if readme.is_file():
        evidence["_readme_text"] = _read(readme)
        evidence["readme_excerpt"] = _excerpt(evidence["_readme_text"])
    for name in policy.get("entrypoint_files", []):
        path = repo / str(name)
        if not path.is_file():
            continue
        evidence["entrypoint_excerpt"] = _entrypoint_evidence(path)
        break
    icons: set[str] = set()
    all_files = _matching_files(repo, ["*", "**/*"], excluded)
    for path in all_files:
        relative = path.relative_to(repo)
        if _icon_candidate(relative, policy):
            icons.add(str(relative))
        if path.name in policy.get("manifest_names", []):
            for source in _manifest_icons(_read(path)):
                candidate = path.parent / source
                if candidate.is_file() and candidate.is_relative_to(repo):
                    icons.add(str(candidate.relative_to(repo)))
    evidence["icon_candidates"] = sorted(icons)

    for path in _matching_files(repo, source_files, excluded):
        text = _read(path)
        if path.name == "package.json":
            try:
                name = json.loads(text).get("name")
                if name:
                    evidence["source_identifiers"]["package"].append(str(name))
            except json.JSONDecodeError:
                pass
        elif path.name == "pyproject.toml":
            match = re.search(r"(?m)^name\s*=\s*[\"']([^\"']+)", text)
            if match:
                evidence["source_identifiers"]["package"].append(match.group(1))
        if path.name.startswith("wrangler"):
            evidence["source_identifiers"]["deploy"].extend(
                re.findall(
                    r'"(?:name|database_name|bucket_name)"\s*:\s*"([^"]+)"', text
                )
            )
        if path.name == "app.py":
            evidence["source_identifiers"]["deploy"].extend(
                re.findall(r'(?m)^APP_NAME\s*=\s*["\']([^"\']+)', text)
            )
        if path.suffix in {".entitlements", ".pbxproj"}:
            evidence["source_identifiers"]["apple"].extend(
                sorted(set(re.findall(r"\bcom\.[A-Za-z0-9.-]+", text)))
            )
        if path.suffix == ".nix":
            evidence["source_identifiers"]["nix"].extend(
                sorted(
                    set(
                        re.findall(
                            r"\b(?:homeModules|darwinModules|launchd\.agents)\.([a-z0-9-]+)",
                            text,
                        )
                    )
                )
            )
        if path.name == ".env.tpl":
            evidence["bootstrap_vault_refs"].extend(
                sorted(set(re.findall(r"op://([^/\n]+)/", text)))
            )
    for values in evidence["source_identifiers"].values():
        values[:] = sorted(set(values))
    return evidence


def _slug(title: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", title.lower())).strip("-")


def _title_case_ok(title: str, small_words: set[str]) -> bool:
    words = title.split()
    if not words or "-" in title or "_" in title:
        return False
    for index, word in enumerate(words):
        if index and word.lower() in small_words:
            if word != word.lower():
                return False
        elif word[:1].isalpha() and word[:1].islower() and word not in {"iOS", "macOS"}:
            return False
    return True


def _remote_evidence(
    owner: str,
    name: str,
    branch: str,
    runner: Callable[..., object],
    timeout: int,
    policy: dict,
) -> dict:
    try:
        readme = _decode_file(
            _call(
                runner, ["gh", "api", f"repos/{owner}/{name}/readme?ref={branch}"], timeout
            )
        )
    except RuntimeError:
        readme = ""  # No README on the default branch; the tree call still proves access.
    tree = _call(
        runner,
        ["gh", "api", f"repos/{owner}/{name}/git/trees/{branch}?recursive=1"],
        timeout,
    )
    candidates: list[str] = []
    if isinstance(tree, dict):
        patterns = [str(pattern) for pattern in policy.get("icon_patterns", [])]
        for row in tree.get("tree", []):
            path = str(row.get("path", "")) if isinstance(row, dict) else ""
            if path and (
                _icon_candidate(path, policy)
                or any(Path(path).match(pattern) for pattern in patterns)
            ):
                candidates.append(path)
    return {
        "readme_excerpt": _excerpt(readme),
        "entrypoint_excerpt": "",
        "icon_candidates": sorted(set(candidates)),
        "source_identifiers": {"package": [], "deploy": [], "apple": [], "nix": []},
        "bootstrap_vault_refs": [],
        "_readme_text": readme,
    }


def _provider_rows(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in ("result", "resources", "buckets", "apps", "secrets"):
            if isinstance(payload.get(key), list):
                return [row for row in payload[key] if isinstance(row, dict)]
    raise ValueError("provider command did not return a recognized JSON collection")


def _read_secret(argv: list[str], timeout: int) -> str:
    process = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    if process.returncode:
        raise RuntimeError(f"{Path(argv[0]).name} could not supply provider authentication")
    value = process.stdout.strip()
    if not value:
        raise RuntimeError(f"{Path(argv[0]).name} returned empty provider authentication")
    return value


def _http_get(url: str, token: str, timeout: int = 60) -> object:
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _path(payload: object, keys: list[str]) -> object:
    value = payload
    for key in keys:
        if not isinstance(value, dict):
            raise TypeError(f"provider result path stopped before {key}")
        value = value.get(key)
    return value


def _api_rows(
    auth: dict,
    spec: dict,
    token: str,
    http_get: Callable[..., object],
    timeout: int,
) -> list[dict]:
    base = str(auth["base_url"]).rstrip("/")
    account = urllib.parse.quote(str(auth["account_id"]), safe="")
    path = str(spec["api_path"]).lstrip("/")
    pagination = spec.get("pagination", "none")
    params: dict[str, object] = {}
    if pagination in {"cursor", "page"}:
        params["per_page"] = int(spec.get("per_page", 1000))
    if pagination == "page":
        params["page"] = 1
    rows: list[dict] = []
    seen_cursors: set[str] = set()
    while True:
        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        response = http_get(
            f"{base}/accounts/{account}/{path}{query}", token, timeout=timeout
        )
        if not isinstance(response, dict):
            raise TypeError("provider API did not return a JSON object")
        if response.get("success") is False:
            codes = [
                str(error.get("code", "unknown"))
                for error in response.get("errors", [])
                if isinstance(error, dict)
            ]
            raise RuntimeError(f"provider API rejected the request (codes: {', '.join(codes)})")
        page_rows = _path(response, [str(key) for key in spec["result_path"]])
        if not isinstance(page_rows, list):
            raise TypeError("provider API result was not a JSON array")
        rows.extend(row for row in page_rows if isinstance(row, dict))
        info = response.get("result_info") or {}
        if pagination == "cursor":
            cursor = str(info.get("cursor") or "")
            if not cursor:
                break
            if cursor in seen_cursors:
                raise RuntimeError("provider API repeated a pagination cursor")
            seen_cursors.add(cursor)
            params["cursor"] = cursor
        elif pagination == "page":
            page = int(info.get("page") or params["page"])
            total_pages = int(info.get("total_pages") or page)
            if page >= total_pages:
                break
            params["page"] = page + 1
        else:
            break
    return rows


def _first(row: dict, keys: list[str]) -> str:
    for key in keys:
        value = row.get(key)
        if value is not None:
            return str(value)
    return ""


def collect(policy: dict, **options: object) -> dict:
    """Collect joined project evidence; inject ``runner`` for fixture tests."""

    runner = options.get("runner", run_json)
    timeout = int(options.get("timeout", 60))
    result: dict = {
        "domain": "projects",
        "items": [],
        "findings": [],
        "coverage": {"status": "complete", "errors": []},
    }
    errors: list[str] = result["coverage"]["errors"]

    github = policy["github"]
    try:
        owner_response = _call(
            runner, [str(x) for x in github["owner_command"]], timeout
        )
        owner = str(owner_response["login"])
        fields = (
            "id,name,nameWithOwner,description,repositoryTopics,defaultBranchRef,visibility,"
            "isPrivate,isFork,isArchived,url,homepageUrl"
        )
        repos_raw = _call(
            runner,
            [
                "gh",
                "repo",
                "list",
                owner,
                "--limit",
                str(github.get("repo_limit", 1000)),
                "--json",
                fields,
            ],
            timeout,
        )
        if not isinstance(repos_raw, list):
            raise TypeError("GitHub repository inventory did not return a JSON array")
        repos = {
            str(repo["name"]): repo
            for repo in repos_raw
            if isinstance(repo, dict) and repo.get("name")
        }
    except EXPECTED_ERRORS as error:
        errors.append(f"GitHub repository inventory unavailable: {_message(error)}")
        result["coverage"]["status"] = "unavailable"
        return result

    try:
        profile = _decode_file(
            _call(runner, ["gh", "api", f"repos/{owner}/{owner}/readme"], timeout)
        )
    except EXPECTED_ERRORS as error:
        profile = ""
        errors.append(f"profile README unavailable: {_message(error)}")

    try:
        catalog = _catalog_projects(policy["catalog"], runner, timeout)
    except EXPECTED_ERRORS as error:
        catalog = []
        errors.append(f"project catalog unavailable: {_message(error)}")

    vault_command = [
        str(x) for x in policy["vaults"]["command"]
    ]
    vault_scope_full = policy.get("vaults", {}).get("account_scope") == "full"
    try:
        raw_vaults = _call(
            runner, vault_command + ["vault", "list", "--format", "json"], timeout
        )
        if not isinstance(raw_vaults, list):
            raise TypeError("vault inventory did not return a JSON array")
        vaults = {
            str(v.get("name")): str(v.get("id"))
            for v in raw_vaults
            if isinstance(v, dict)
        }
        if not vault_scope_full:
            errors.append(
                "account-limited 1Password credential: project-vault completeness was not checked"
            )
    except EXPECTED_ERRORS as error:
        vaults = {}
        errors.append(f"1Password vault inventory unavailable: {_message(error)}")

    provider_resources: list[dict] = []
    http_get = options.get("http_get", _http_get)
    read_secret = options.get("read_secret", _read_secret)
    provider_tokens: dict[str, str] = {}
    for provider, commands in policy.get("providers", {}).items():
        for spec in commands:
            resource = str(spec["resource"])
            if spec.get("unavailable_reason"):
                errors.append(
                    f"{provider} {resource} inventory unavailable: {spec['unavailable_reason']}"
                )
                continue
            try:
                if spec.get("api_path"):
                    auth = policy["provider_auth"][provider]
                    if provider not in provider_tokens:
                        provider_tokens[provider] = str(
                            os.environ.get(str(auth.get("token_env", "")))
                            or read_secret(
                                [str(x) for x in auth["token_command"]], timeout
                            )
                        )
                    rows = _api_rows(
                        auth,
                        spec,
                        provider_tokens[provider],
                        http_get,
                        timeout,
                    )
                else:
                    rows = _provider_rows(
                        _call(runner, [str(x) for x in spec["command"]], timeout)
                    )
                for row in rows:
                    item = {
                        "kind": "provider_resource",
                        "provider": provider,
                        "resource": resource,
                        "id": _first(row, [str(x) for x in spec.get("id_fields", [])]),
                        "name": _first(
                            row, [str(x) for x in spec.get("name_fields", [])]
                        ),
                    }
                    if not item["id"]:
                        item["id"] = f"{provider}:{resource}:{item['name']}"
                    provider_resources.append(item)
                    result["items"].append(item)
            except EXPECTED_ERRORS as error:
                errors.append(
                    f"{provider} {resource} inventory unavailable: {_message(error)}"
                )

    local: dict[str, Path] = {}
    local_policy = policy.get("local", {})
    ignored = set(local_policy.get("ignored_directories", []))
    for root_value in local_policy.get("roots", []):
        root = Path(str(root_value)).expanduser()
        try:
            for child in root.iterdir():
                if (
                    child.is_dir()
                    and child.name not in ignored
                    and not child.name.startswith(".")
                ):
                    local.setdefault(child.name, child)
        except OSError as error:
            errors.append(f"local project root {root} unavailable: {_message(error)}")

    catalog_by_repo = {repo: item for item in catalog for repo in item["repos"]}
    catalog_by_title = {item["title"]: item for item in catalog}
    exemptions = set(policy.get("naming", {}).get("durability_exempt", []))
    approved = set(github.get("approved_profile_omissions", []))
    legacy_names = policy.get("naming", {}).get("legacy_names", {})
    inspect_repos = {str(name) for name in options.get("inspect_repos", [])}

    for name, repo in repos.items():
        title = str(
            catalog_by_repo.get(name, {}).get("title") or name.replace("-", " ").title()
        )
        path = local.get(name)
        evidence = (
            _source_evidence(path, local_policy)
            if path
            else {
                "readme_excerpt": "",
                "entrypoint_excerpt": "",
                "icon_candidates": [],
                "source_identifiers": {
                    "package": [],
                    "deploy": [],
                    "apple": [],
                    "nix": [],
                },
                "bootstrap_vault_refs": [],
                "_readme_text": "",
            }
        )
        public = not (repo.get("isPrivate") or repo.get("isFork") or repo.get("isArchived"))
        inspected = bool(path)
        if not path and (public or name in inspect_repos):
            try:
                evidence = _remote_evidence(
                    owner,
                    name,
                    str((repo.get("defaultBranchRef") or {}).get("name", "main")),
                    runner,
                    timeout,
                    local_policy,
                )
                inspected = True
            except EXPECTED_ERRORS as error:
                errors.append(
                    f"remote evidence for {name} unavailable: {_message(error)}"
                )
        readme_text = evidence.pop("_readme_text")
        project = {
            "kind": "project",
            "title": title,
            "repo_id": str(repo.get("id", "")),
            "repo": name,
            "repo_url": str(repo.get("url", "")),
            "default_branch": str((repo.get("defaultBranchRef") or {}).get("name", "")),
            "visibility": str(repo.get("visibility", "")),
            "notion_page_id": str(catalog_by_repo.get(name, {}).get("id", "")),
            "notion_url": str(catalog_by_repo.get(name, {}).get("url", "")),
            "local_path": str(path) if path else "",
            "vault_id": vaults.get(title, ""),
            **evidence,
        }
        result["items"].append(project)
        repo_id = project["repo_id"] or name
        if not str(repo.get("description") or "").strip():
            result["findings"].append(
                finding(
                    "projects.repo_missing_description",
                    repo_id,
                    name,
                    "Repository has no description",
                    "Add one brief sentence without a trailing period",
                )
            )
        if not repo.get("repositoryTopics"):
            result["findings"].append(
                finding(
                    "projects.repo_missing_topics",
                    repo_id,
                    name,
                    "Repository has no topics",
                    "Add lowercase purpose, language, and API topics",
                )
            )
        public_project = (
            not repo.get("isPrivate")
            and not repo.get("isFork")
            and not repo.get("isArchived")
            and name != owner
        )
        profile_line = next(
            (
                line
                for line in profile.splitlines()
                if re.search(rf"/{re.escape(name)}(?:\)|[\"/])", line)
            ),
            "",
        )
        if public_project and not profile_line and name not in approved:
            result["findings"].append(
                finding(
                    "projects.profile_missing",
                    repo_id,
                    name,
                    "Public repository is absent from the profile README and omission ledger",
                    f"Add {name} to the profile README or record an approved omission",
                )
            )
        if profile_line and project["icon_candidates"] and "<img " not in profile_line:
            candidate = project["icon_candidates"][0]
            branch = project["default_branch"] or "main"
            result["findings"].append(
                finding(
                    "projects.profile_emoji_fallback",
                    repo_id,
                    name,
                    "Profile uses a text or emoji bullet despite a committed icon candidate",
                    f"Use https://raw.githubusercontent.com/{owner}/{name}/{branch}/{candidate}",
                )
            )
        branch = project["default_branch"]
        stale_branch = re.search(
            rf"raw\.githubusercontent\.com/{re.escape(owner)}/{re.escape(name)}/([^/]+)/",
            profile,
        )
        if stale_branch and branch and stale_branch.group(1) != branch:
            result["findings"].append(
                finding(
                    "projects.profile_stale_default_branch",
                    repo_id,
                    name,
                    f"Profile asset uses branch {stale_branch.group(1)} but default branch is {branch}",
                    f"Update the asset URL to branch {branch}",
                )
            )
        for identifier in project["source_identifiers"]["package"]:
            derived = identifier in {name, name.replace("-", "_")} or identifier.startswith(
                (f"{name}-", f"{name.replace('-', '_')}_")
            )
            if name not in exemptions and not derived:
                result["findings"].append(
                    finding(
                        "projects.source_name_drift",
                        repo_id,
                        name,
                        f"Package identifier is {identifier}",
                        name,
                    )
                )
        for old, new in legacy_names.items():
            if name == new and re.search(
                rf"(?i)(?<![\w-]){re.escape(old)}(?![\w-])", readme_text
            ):
                result["findings"].append(
                    finding(
                        "projects.readme_contradiction",
                        repo_id,
                        name,
                        f"README still refers to legacy project name {old}",
                        f"Replace the stale reference with {new}",
                    )
                )
        if inspected and not project["readme_excerpt"]:
            result["findings"].append(
                finding(
                    "projects.readme_missing",
                    repo_id,
                    name,
                    "Project has no README on its default branch",
                    "Add a current README with purpose, setup, operation, and entrypoint evidence",
                )
            )
        for ref in project["bootstrap_vault_refs"]:
            if "CHANGEME" in ref:
                continue  # Template placeholder, filled in by op-project-bootstrap.
            if re.fullmatch(r"[a-z0-9]{26}", ref):
                result["findings"].append(
                    finding(
                        "projects.bootstrap_vault_id",
                        repo_id,
                        name,
                        f"Bootstrap manifest uses vault ID {ref}",
                        "Use the project vault Title in bootstrap manifests",
                    )
                )
            elif vault_scope_full and vaults and ref not in vaults:
                result["findings"].append(
                    finding(
                        "projects.bootstrap_vault_missing",
                        repo_id,
                        name,
                        f"Bootstrap manifest references unavailable vault {ref}",
                    )
                )

    repo_names = set(repos)
    naming = policy.get("naming", {})
    small_words = set(naming.get("small_words", []))
    banned_tokens = set(naming.get("banned_tokens", []))
    for catalog_item in catalog:
        if catalog_item["status"] in policy["catalog"].get("historic_statuses", []):
            continue
        title = catalog_item["title"]
        slug = _slug(title)
        if not _title_case_ok(title, small_words):
            result["findings"].append(
                finding(
                    "projects.catalog_title_form",
                    catalog_item["id"],
                    title,
                    "Project title is outside the canonical Title form",
                )
            )
        banned = sorted(set(re.findall(r"[a-z]+", title.lower())) & banned_tokens)
        if banned and slug not in exemptions:
            result["findings"].append(
                finding(
                    "projects.catalog_banned_token",
                    catalog_item["id"],
                    title,
                    f"Project title contains banned tokens: {', '.join(banned)}",
                )
            )
    for catalog_item in catalog:
        if catalog_item["status"] in policy["catalog"].get("historic_statuses", []):
            continue
        for repo_name in catalog_item["repos"]:
            if repo_name not in repo_names:
                result["findings"].append(
                    finding(
                        "projects.catalog_repo_missing",
                        catalog_item["id"],
                        catalog_item["title"],
                        f"Catalog points to repository {repo_name}, which was not inventoried",
                    )
                )

    known_slugs = set(repos) | set(local)
    non_project_vaults = set(policy.get("naming", {}).get("non_project_vaults", []))
    for vault_name, vault_id in vaults.items():
        slug = re.sub(r"[^a-z0-9]+", "-", vault_name.lower()).strip("-")
        if (
            vault_name not in non_project_vaults
            and slug not in known_slugs
            and vault_name not in catalog_by_title
        ):
            result["findings"].append(
                finding(
                    "projects.vault_unjoined",
                    vault_id,
                    vault_name,
                    "Vault matches no catalog project, repository, or local checkout",
                )
            )

    if errors:
        result["coverage"]["status"] = "partial"
    return result
