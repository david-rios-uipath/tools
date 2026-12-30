"""A side: the pinned versions one image is built from."""

import hashlib
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

VERSION = re.compile(r"^[\w.-]+$")
GITHUB = "https://npm.pkg.github.com"
# Dev, alpha and beta CLI builds are only on GitHub Packages; releases and previews are on npm.
GITHUB_BUILD = re.compile(r"-(dev|alpha|beta)\.")


def github_build(version):
    return bool(GITHUB_BUILD.search(version))


@dataclass(frozen=True)
class Side:
    cli: str
    skills: str | None  # None: what this CLI installs
    sdk: str
    claude: str


def github_token():
    """The gh CLI's token: GitHub Packages accepts it when it has the read:packages scope."""
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def npm_view(spec, field, registry=None):
    env = None
    if registry == GITHUB:
        token = github_token()
        if not token:
            return None
        # In the environment, not argv, so it stays out of `ps`
        env = os.environ | {"npm_config_//npm.pkg.github.com/:_authToken": token}
    try:
        out = subprocess.run(
            ["npm", "view", spec, field, "--json"] + ([f"--registry={registry}"] if registry else []),
            capture_output=True, text=True, timeout=20, env=env,
        )
    except subprocess.TimeoutExpired:
        return None
    if out.returncode or not out.stdout.strip():
        return None
    return json.loads(out.stdout)


def _version(value, label):
    value = (value or "").strip()
    if not VERSION.match(value):
        raise ValueError(f"{label}: {value!r} is not a valid version")
    return value


def _published(package, version, npm, registry=None):
    """Returns the version npm resolves to, so a tag like `latest` pins the version it means today."""
    found = npm(f"{package}@{version}", "version", registry=registry)
    if found is None:
        raise ValueError(f"{package}@{version} is not published")
    return found if isinstance(found, str) else version


def parse_side(data, npm=npm_view):
    if not (data.get("cli") or "").strip():
        raise ValueError("A CLI version is required")
    cli = _version(data["cli"], "CLI version")
    sdk = _version(data.get("sdk") or "latest", "Builder SDK version")
    claude = _version(data.get("claude") or "latest", "Claude Code version")
    skills = _version(data["skills"], "Skills version") if data.get("skills") else None

    def cli_and_skills():
        try:
            found = _published("@uipath/cli", cli, npm)
        except ValueError:
            found = _published("@uipath/cli", cli, npm, registry=GITHUB)
        # No skills are published for a GitHub build's version, so `uip skills install` would fail.
        wanted = skills or ("preview" if github_build(found) else None)
        return found, _published("@uipath/skills", wanted, npm) if wanted else None

    # Lookups are network-bound and independent apart from CLI then skills.
    with ThreadPoolExecutor() as pool:
        first = pool.submit(cli_and_skills)
        sdk = pool.submit(_published, "@uipath/maestro-builder-sdk", sdk, npm)
        claude = pool.submit(_published, "@anthropic-ai/claude-code", claude, npm)
        return Side(*first.result(), sdk.result(), claude.result())


def image_tag(side):
    key = "\n".join([side.cli, side.skills or "", side.sdk, side.claude])
    return "agent-bench:" + hashlib.sha256(key.encode()).hexdigest()[:12]


def cli_versions(npm=npm_view):
    tags, versions = npm("@uipath/cli", "dist-tags"), npm("@uipath/cli", "versions")
    if not tags or not versions:
        raise RuntimeError("Could not read the published CLI versions from npm.")
    return {"tags": tags, "versions": list(reversed(versions))[:60]}


PACKAGES = {"cli": "@uipath/cli", "skills": "@uipath/skills", "sdk": "@uipath/maestro-builder-sdk",
            "claude": "@anthropic-ai/claude-code"}


def all_versions(npm=npm_view):
    """Tags and every published version, newest first, for each package a side pins."""
    found = {}
    for key, package in PACKAGES.items():
        tags, versions = npm(package, "dist-tags"), npm(package, "versions")
        if not tags or not versions:
            raise RuntimeError(f"Could not read the published {package} versions from npm.")
        found[key] = {"tags": tags, "versions": list(reversed(versions))}
    found["cli"] = _with_github_builds(found["cli"], npm)
    return found


def _with_github_builds(cli, npm):
    """Adds GitHub dev/alpha/beta builds and each version's publish time, newest first. Without GitHub, npm's list stays."""
    public, github = npm("@uipath/cli", "time") or {}, npm("@uipath/cli", "time", registry=GITHUB)
    times = {v: public[v] for v in cli["versions"] if v in public}
    if not public or not github:
        return cli | {"times": times}
    times |= {v: t for v, t in github.items() if github_build(v)}
    tags = cli["tags"] | {
        name: v for name, v in (npm("@uipath/cli", "dist-tags", registry=GITHUB) or {}).items()
        if name not in cli["tags"] and github_build(v)
    }
    return {"tags": tags, "versions": sorted(times, key=lambda v: _instant(times[v]), reverse=True), "times": times}


def _instant(stamp):
    # npm says 2026-12-30T08:28:18.036Z, GitHub 2026-12-30T10:03:38Z
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
