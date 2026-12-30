#!/usr/bin/env python3

"""
Create placeholder repositories in the bioconductor-source GitHub
organization for every Bioconductor annotation package.

Step 1 -- package list / JSON state file
    Extracted from GrantProjects/AnnotationEval/submit_annotation_packages.py
    (that script is left untouched). The Bioconductor devel annotation VIEWS
    file is downloaded and parsed into a JSON state file
    (annotation_submission_state.json by default). If the state file already
    exists it is reused, so a state file produced by
    submit_annotation_packages.py works here too.

Step 2 -- placeholder repositories
    For each package in the state file:

      * If bioconductor-source/<package> ALREADY EXISTS it is skipped
        completely: no README, no pkg_info.json, no topics, no default-branch
        change, no branch protection. Nothing is touched.

      * Otherwise the repository is created (public) and receives:
          - a single commit on branch "devel" (not "main") containing
              README.md       explanation that the source is not available
              pkg_info.json   this package's entry from the state file
          - default branch "devel"
          - topics: bioc-package, r, bioconductor, bioc-data-annotation
          - branch protection on devel that prevents deletion

Progress is recorded in biocsource_progress.json. A repository that this
script created but could not finish (network error, interruption, ...) is
resumed on the next run; everything else that exists is skipped.

Errors
    Only problems at start-up stop the script: VIEWS cannot be downloaded,
    the state file does not match, no token, or authentication fails.
    Any error while handling a package (API error, network failure,
    unexpected exception) is written to biocsource_failures.txt and the
    script continues with the next package; re-run to retry the failures.

GitHub API limits
    * Primary limit (5,000 requests/hour): the remaining quota is checked from
      the response headers before every request; when it falls below
      --min-remaining the script sleeps until the window resets.
    * Secondary limits: mutating requests (POST/PATCH/PUT) are spaced at least
      --write-interval seconds apart, as GitHub recommends, with an additional
      --repo-interval pause between repositories. 403/429 responses that are
      rate limits are retried using Retry-After / X-RateLimit-Reset or an
      exponential backoff.
    A newly created repository costs roughly 8 API calls (~6 of them writes).

Authentication
    The token is read from the environment. The first of these that is set
    is used:

        1. BIOC_TOKEN      (same name as PackageSettings.py)
        2. GITHUB_TOKEN
        3. GH_TOKEN
        4. otherwise the output of `gh auth token` (current gh login)

    Set it before running:

        export BIOC_TOKEN="github_pat_XXXXXXXXXXXXXXXX"

    At startup the script prints the account and where the token came from,
    e.g. "Authenticated as lshep (token from BIOC_TOKEN)".

    CAUTION: submit_annotation_packages.py uses a GITHUB_TOKEN that only has
    access to lshep/annotation_pkg_evaluation. If that is still exported and
    BIOC_TOKEN is not, it will be picked up here and repository creation
    will fail. Set BIOC_TOKEN or `unset GITHUB_TOKEN` first.

    Token permissions:

      Fine-grained token
        Resource owner:     bioconductor-source (the organization)
        Repository access:  All repositories (the repositories do not exist
                            yet, so "Only select repositories" will not work)
        Repository permissions:
          Administration:   Read and write  (create repo, rename branch,
                                             branch protection, topics)
          Contents:         Read and write  (README.md / pkg_info.json commit)
          Metadata:         Read-only

      Classic token
        Scope "repo", from an account allowed to create repositories in
        bioconductor-source.

Examples
    # Only build/refresh the JSON state file
    ./annotations_to_biocsource.py --state-only

    # Show what would be created / skipped (read-only API calls)
    ./annotations_to_biocsource.py --dry-run

    # Try one or two packages first
    ./annotations_to_biocsource.py --only hgu95a.db
    ./annotations_to_biocsource.py --limit 5

    # Everything (safe to interrupt and re-run)
    ./annotations_to_biocsource.py
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


# ============================================================================
# CONFIGURATION
# ============================================================================

# --- Extracted from submit_annotation_packages.py --------------------------

# Bioconductor VIEWS file to read.
VIEWS_URL = (
    "https://www.bioconductor.org/packages/devel/data/annotation/VIEWS"
)

# Base URL used with the source.ver value from VIEWS, e.g.
#     src/contrib/hgu95a.db_3.13.0.tar.gz
PACKAGE_BASE_URL = (
    "https://bioconductor.org/packages/devel/data/annotation/"
)

# Persistent state file (same name as the original script uses).
STATE_FILE = Path("annotation_submission_state.json")

# --- bioconductor-source settings ------------------------------------------

ORG = "bioconductor-source"
DEFAULT_BRANCH = "devel"
TOPICS = ["bioc-package", "r", "bioconductor", "bioc-data-annotation"]

PROGRESS_FILE = Path("biocsource_progress.json")
FAILURE_LOG = Path("biocsource_failures.txt")

# Branch protection: devel cannot be deleted; normal pushes still allowed.
# Same payload as protect_branch() in
# RUniverseBiocTransitionNotes/DailyBuilder/PackageSettings.py.
PROTECTION = {
    "required_status_checks": None,
    "enforce_admins": True,
    "required_pull_request_reviews": None,
    "restrictions": None,
    "allow_force_pushes": True,
    "allow_deletions": False,
}

# --- API pacing --------------------------------------------------------------

# Sleep until the window resets when fewer requests than this remain.
MIN_REMAINING_API_REQUESTS = 200

# GitHub asks for >= 1 second between POST/PATCH/PUT/DELETE requests.
WRITE_INTERVAL = 1.0

# Extra pause after each newly created repository.
REPO_INTERVAL = 2.0

MAX_API_RETRIES = 8

API_BASE = "https://api.github.com"
API_VERSION = "2022-11-28"
USER_AGENT = "bioconductor-source-annotation-placeholder-script"


# ============================================================================
# STATE FILE  (extracted from submit_annotation_packages.py)
# ============================================================================


def download_views():
    """Download the Bioconductor VIEWS file."""

    request = Request(VIEWS_URL, headers={"User-Agent": USER_AGENT})

    try:
        with urlopen(request, timeout=60) as response:
            return response.read().decode("utf-8")

    except (HTTPError, URLError) as exc:
        raise RuntimeError(
            f"Unable to download VIEWS from {VIEWS_URL}: {exc}"
        )


def dcf_field(record, name):
    """
    Return the value of a field in a DCF record (the VIEWS format), or None.

    A value may continue on following lines that start with whitespace, e.g.

        Maintainer: Bioconductor Package Maintainer
                <maintainer@bioconductor.org>

    Continuation lines are joined and internal whitespace collapsed to
    single spaces.
    """
    match = re.search(
        rf"^{re.escape(name)}:[ \t]*(.*(?:\n[ \t]+.*)*)",
        record,
        re.MULTILINE,
    )
    if not match:
        return None
    value = " ".join(match.group(1).split())
    return value or None


def parse_views(text):
    """
    Parse Package, Version, Maintainer and source.ver entries from VIEWS.

    VIEWS consists of records separated by blank lines.
    """

    packages = []

    for record in re.split(r"\n\s*\n", text):

        package = dcf_field(record, "Package")
        version = dcf_field(record, "Version")
        source_ver = dcf_field(record, "source.ver")
        maintainer = dcf_field(record, "Maintainer")

        if not package:
            continue

        if not version:
            print(f"WARNING: No Version found for {package}")
            continue

        if not source_ver:
            print(f"WARNING: No source.ver found for {package}")
            continue

        if not maintainer:
            # Keep the package; pkg_info.json gets "maintainer": null.
            print(f"WARNING: No Maintainer found for {package}; using null")

        filename = os.path.basename(source_ver)

        if not filename.endswith(".tar.gz"):
            print(
                f"WARNING: Unexpected source.ver for {package}: "
                f"{source_ver}"
            )
            continue

        package_url = PACKAGE_BASE_URL.rstrip("/") + "/" + source_ver

        packages.append(
            {
                "package": package,
                "version": version,
                "maintainer": maintainer,
                "source_ver": source_ver,
                "filename": filename,
                "url": package_url,
            }
        )

    return packages


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic_write_json(path, data):
    """
    Write JSON atomically so an interruption does not leave a half-written
    file.
    """

    temporary = path.with_suffix(path.suffix + ".tmp")

    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")

    temporary.replace(path)


def create_initial_state(packages):
    return {
        "created_at": utc_now(),
        "views_url": VIEWS_URL,
        "package_base_url": PACKAGE_BASE_URL,
        "packages": packages,
        "submissions": {},
    }


def load_or_create_state(state_file):

    if state_file.exists():

        print(f"Loading existing state: {state_file}")

        with state_file.open("r", encoding="utf-8") as handle:
            state = json.load(handle)

        # Protect against accidentally resuming with a different URL source.
        if state.get("views_url") != VIEWS_URL:
            raise RuntimeError(
                "The existing state file was created with a different "
                f"VIEWS_URL:\n"
                f"  state: {state.get('views_url')}\n"
                f"  current: {VIEWS_URL}\n\n"
                "Delete or rename the state file if you intentionally "
                "want to start a new run."
            )

        if state.get("package_base_url") != PACKAGE_BASE_URL:
            raise RuntimeError(
                "The existing state file was created with a different "
                f"PACKAGE_BASE_URL:\n"
                f"  state: {state.get('package_base_url')}\n"
                f"  current: {PACKAGE_BASE_URL}\n\n"
                "Delete or rename the state file if you intentionally "
                "want to start a new run."
            )

        return state

    print(f"No existing state file found: {state_file}")
    print("Downloading and parsing VIEWS...")

    packages = parse_views(download_views())

    if not packages:
        raise RuntimeError("No packages were parsed from VIEWS.")

    state = create_initial_state(packages)
    atomic_write_json(state_file, state)

    print(f"Created state file containing {len(packages)} packages.")

    return state


# ============================================================================
# GITHUB API
# ============================================================================


class GitHubAPIError(Exception):
    """Raised when a GitHub API request fails."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def find_token():
    for name in ("BIOC_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(name):
            return os.environ[name], name
    try:
        token = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        if token:
            return token, "gh auth token"
    except (OSError, subprocess.CalledProcessError):
        pass
    return None, None


class GitHubClient:

    def __init__(self, token, min_remaining, write_interval):
        self.token = token
        self.min_remaining = min_remaining
        self.write_interval = write_interval
        self.remaining = None
        self.reset = None
        self.last_write = 0.0
        self.calls = 0

    # -- pacing -----------------------------------------------------------

    def _record_limits(self, headers):
        remaining = headers.get("X-RateLimit-Remaining")
        reset = headers.get("X-RateLimit-Reset")
        if remaining is not None:
            self.remaining = int(remaining)
        if reset is not None:
            self.reset = int(reset)

    def _sleep_until_reset(self, why):
        wait_seconds = max(5, (self.reset or 0) - int(time.time()) + 10)
        resume = datetime.fromtimestamp(time.time() + wait_seconds)
        print(
            f"\n[rate-limit] {why}. Sleeping {wait_seconds}s "
            f"(until ~{resume.strftime('%H:%M:%S')})."
        )
        time.sleep(wait_seconds)
        self.remaining = None

    def _pace(self, method):
        if (
            self.remaining is not None
            and self.remaining < self.min_remaining
            and self.reset
        ):
            self._sleep_until_reset(f"only {self.remaining} requests left")

        if method != "GET":
            elapsed = time.time() - self.last_write
            if elapsed < self.write_interval:
                time.sleep(self.write_interval - elapsed)
            self.last_write = time.time()

    # -- request ----------------------------------------------------------

    def request(self, method, path, params=None, data=None, idempotent=True):
        """
        Make a GitHub API request with rate-limit and retry handling.
        Returns the decoded JSON body (or None for an empty body).
        Raises GitHubAPIError (with .status) for non-retryable failures.

        Rate-limit responses are always retried (GitHub rejected the request).
        Server errors and network failures are retried only when
        idempotent=True: for a request such as repository creation the
        request may have succeeded even though no response arrived, and
        repeating it would fail with "already exists".
        """

        if params:
            path = path + "?" + urlencode(params)

        url = API_BASE + path

        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": USER_AGENT,
        }

        body = None
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            headers["Content-Type"] = "application/json"

        for attempt in range(1, MAX_API_RETRIES + 1):

            self._pace(method)
            self.calls += 1

            request = Request(url, data=body, headers=headers, method=method)

            try:
                with urlopen(request, timeout=60) as response:
                    self._record_limits(response.headers)
                    response_body = response.read()
                    if not response_body:
                        return None
                    return json.loads(response_body.decode("utf-8"))

            except HTTPError as exc:

                response_body = exc.read().decode("utf-8", errors="replace")
                self._record_limits(exc.headers)
                retry_after = exc.headers.get("Retry-After")

                if exc.code in (403, 429):

                    # Primary rate limit exhausted.
                    if self.remaining == 0 and self.reset:
                        self._sleep_until_reset("primary rate limit exhausted")
                        continue

                    # Secondary rate limit.
                    if (
                        exc.code == 429
                        or retry_after
                        or "rate limit" in response_body.lower()
                    ):
                        if retry_after and retry_after.isdigit():
                            wait_seconds = int(retry_after) + 1
                        else:
                            wait_seconds = min(900, 60 * (2 ** (attempt - 1)))
                        print(
                            f"\n[rate-limit] secondary limit (HTTP "
                            f"{exc.code}). Backing off {wait_seconds}s."
                        )
                        time.sleep(wait_seconds)
                        continue

                    # Otherwise a genuine permission problem: do not retry.

                if exc.code in (500, 502, 503, 504) and idempotent:
                    wait_seconds = min(300, 10 * (2 ** (attempt - 1)))
                    print(
                        f"\nGitHub returned HTTP {exc.code}. "
                        f"Retrying in {wait_seconds}s."
                    )
                    time.sleep(wait_seconds)
                    continue

                raise GitHubAPIError(
                    f"{method} {path} -> HTTP {exc.code}: "
                    f"{response_body[:500]}",
                    status=exc.code,
                )

            except (OSError, HTTPException, ValueError) as exc:
                # URLError, timeouts, connection resets, truncated or
                # undecodable responses. (HTTPError is handled above.)
                if not idempotent:
                    raise GitHubAPIError(
                        f"{method} {path} -> no usable response: {exc!r}",
                        status=None,
                    ) from exc
                wait_seconds = min(300, 10 * (2 ** (attempt - 1)))
                print(f"\nNetwork error: {exc!r}. Retrying in {wait_seconds}s.")
                time.sleep(wait_seconds)

        raise GitHubAPIError(
            f"GitHub API request failed after {MAX_API_RETRIES} attempts: "
            f"{method} {path}"
        )


# ============================================================================
# REPOSITORY CONTENT
# ============================================================================


def landing_page(package):
    return f"https://bioconductor.org/packages/{package['package']}"


def make_readme(package):
    name = package["package"]
    return f"""# {name}

> **This is a placeholder repository.** It does not contain the source code
> of the *{name}* package.

*{name}* is a legacy Bioconductor annotation package. Rather than being
maintained in a version-controlled source repository, it was contributed to
Bioconductor as a large, pre-built source tarball. The contents of that
tarball have not been extracted into this repository, so the package source
is not available here at this time.

The package itself remains fully available from Bioconductor:

- Package page: <{landing_page(package)}>
- Source tarball (Bioconductor devel, version {package["version"]}):
  <{package["url"]}>

To install it:

```r
if (!requireNamespace("BiocManager", quietly = TRUE))
    install.packages("BiocManager")
BiocManager::install("{name}")
```

## Contents of this repository

- `README.md`: this file.
- `pkg_info.json`: the package name, version, maintainer and tarball
  location, recorded
  from the Bioconductor devel annotation
  [`VIEWS`]({VIEWS_URL}) file when this repository was created.

This repository reserves the name *{name}* in the `{ORG}` organization. Its
contents may be replaced by the package source in the future.
"""


def make_pkg_info(package):
    return json.dumps(package, indent=2, sort_keys=True) + "\n"


# ============================================================================
# REPOSITORY STEPS
# ============================================================================


def repo_path(name):
    return f"/repos/{ORG}/{quote(name, safe='')}"


def repo_exists(client, name):
    """True if the repository exists (or GitHub redirects the name)."""
    try:
        client.request("GET", repo_path(name))
        return True
    except GitHubAPIError as exc:
        if exc.status == 404:
            return False
        raise


class AlreadyExists(Exception):
    pass


def step_create(client, package):
    data = {
        "name": package["package"],
        "description": (
            f"Placeholder for the legacy Bioconductor annotation package "
            f"{package['package']} (source not included)"
        ),
        "homepage": landing_page(package),
        "visibility": "public",
        # auto_init gives the repository an initial branch that we then
        # rename to devel and replace with our own single commit.
        "auto_init": True,
    }
    try:
        return client.request(
            "POST", f"/orgs/{ORG}/repos", data=data, idempotent=False
        )
    except GitHubAPIError as exc:
        if exc.status == 422 and "already exists" in str(exc):
            raise AlreadyExists() from exc
        if exc.status is None or exc.status >= 500:
            raise GitHubAPIError(
                f"{exc}\n    The repository may or may not have been "
                f"created. Check https://github.com/{ORG}/{package['package']}"
                f": if it exists it will be skipped on the next run, so "
                f"delete it first if it is only an empty stub.",
                status=exc.status,
            ) from exc
        raise


def step_default_branch(client, name):
    """Rename the initial branch to devel (renaming keeps it default)."""
    current = client.request("GET", repo_path(name))["default_branch"]
    if current == DEFAULT_BRANCH:
        return
    client.request(
        "POST",
        f"{repo_path(name)}/branches/{quote(current, safe='')}/rename",
        data={"new_name": DEFAULT_BRANCH},
    )
    # Renaming the default branch keeps it the default; confirm anyway.
    if client.request("GET", repo_path(name))["default_branch"] != DEFAULT_BRANCH:
        client.request(
            "PATCH", repo_path(name),
            data={"default_branch": DEFAULT_BRANCH},
        )


def step_files(client, package):
    """
    Replace the auto-generated initial commit on devel with one root commit
    holding README.md and pkg_info.json.
    """
    name = package["package"]
    tree = client.request(
        "POST",
        f"{repo_path(name)}/git/trees",
        data={
            "tree": [
                {
                    "path": "README.md",
                    "mode": "100644",
                    "type": "blob",
                    "content": make_readme(package),
                },
                {
                    "path": "pkg_info.json",
                    "mode": "100644",
                    "type": "blob",
                    "content": make_pkg_info(package),
                },
            ]
        },
    )
    commit = client.request(
        "POST",
        f"{repo_path(name)}/git/commits",
        data={
            "message": (
                f"Placeholder for legacy annotation package {name}\n\n"
                f"Source is distributed by Bioconductor as a pre-built "
                f"tarball:\n{package['url']}"
            ),
            "tree": tree["sha"],
            "parents": [],
        },
    )
    client.request(
        "PATCH",
        f"{repo_path(name)}/git/refs/heads/{DEFAULT_BRANCH}",
        data={"sha": commit["sha"], "force": True},
    )


def step_topics(client, name):
    client.request("PUT", f"{repo_path(name)}/topics", data={"names": TOPICS})


def step_protection(client, name):
    client.request(
        "PUT",
        f"{repo_path(name)}/branches/{DEFAULT_BRANCH}/protection",
        data=PROTECTION,
    )


STEPS = ["default_branch", "files", "topics", "protection"]


def run_steps(client, package, entry, save):
    name = package["package"]
    actions = {
        "default_branch": lambda: step_default_branch(client, name),
        "files": lambda: step_files(client, package),
        "topics": lambda: step_topics(client, name),
        "protection": lambda: step_protection(client, name),
    }
    for step in STEPS:
        if step in entry["steps_done"]:
            continue
        actions[step]()
        entry["steps_done"].append(step)
        entry["updated_at"] = utc_now()
        save()


# ============================================================================
# MAIN
# ============================================================================


def parse_arguments():

    parser = argparse.ArgumentParser(
        description=(
            "Create placeholder bioconductor-source repositories for "
            "Bioconductor annotation packages."
        )
    )
    parser.add_argument(
        "--state-file", type=Path, default=STATE_FILE,
        help=f"JSON state file to read/create (default: {STATE_FILE}).",
    )
    parser.add_argument(
        "--progress-file", type=Path, default=PROGRESS_FILE,
        help=f"Progress file (default: {PROGRESS_FILE}).",
    )
    parser.add_argument(
        "--state-only", action="store_true",
        help="Only create the JSON state file; no GitHub calls.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help=(
            "Report which repositories would be created or skipped "
            "(read-only API calls)."
        ),
    )
    parser.add_argument(
        "--only", default=None,
        help="Comma-separated package names to process (for testing).",
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Create at most this many new repositories this run.",
    )
    parser.add_argument(
        "--min-remaining", type=int, default=MIN_REMAINING_API_REQUESTS,
        help=(
            "Sleep until the rate-limit window resets when fewer API "
            f"requests remain (default: {MIN_REMAINING_API_REQUESTS})."
        ),
    )
    parser.add_argument(
        "--write-interval", type=float, default=WRITE_INTERVAL,
        help=(
            "Minimum seconds between write requests "
            f"(default: {WRITE_INTERVAL})."
        ),
    )
    parser.add_argument(
        "--repo-interval", type=float, default=REPO_INTERVAL,
        help=(
            "Seconds to pause after each newly created repository "
            f"(default: {REPO_INTERVAL})."
        ),
    )
    return parser.parse_args()


def load_progress(path):
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    return {"org": ORG, "repos": {}}


def describe(exc):
    """Message for the failure log; unexpected errors include their type."""
    if isinstance(exc, GitHubAPIError):
        return str(exc)
    return f"unexpected {type(exc).__name__}: {exc}"


def record_failure(name, message):
    line = f"{utc_now()}  {name}: {message}"
    print(f"  FAILED: {message}")
    with FAILURE_LOG.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def main():

    args = parse_arguments()

    state = load_or_create_state(args.state_file)
    packages = state["packages"]

    if args.state_only:
        print(f"State file: {args.state_file} ({len(packages)} packages)")
        return

    if args.only:
        wanted = {p.strip() for p in args.only.split(",") if p.strip()}
        packages = [p for p in packages if p["package"] in wanted]
        missing = wanted - {p["package"] for p in packages}
        if missing:
            print(f"WARNING: not in state file: {', '.join(sorted(missing))}")

    token, token_source = find_token()
    if not token:
        print(
            "ERROR: no GitHub token. Set one before running, e.g.\n"
            '  export BIOC_TOKEN="github_pat_..."\n'
            "or log in with `gh auth login`. See the script header for "
            "the permissions the token needs.",
            file=sys.stderr,
        )
        sys.exit(1)

    client = GitHubClient(token, args.min_remaining, args.write_interval)
    try:
        user = client.request("GET", "/user")
    except GitHubAPIError as exc:
        print(f"ERROR: GitHub authentication failed: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"Authenticated as {user['login']} (token from {token_source}).")
    print(
        f"Rate limit: {client.remaining} requests remaining in this window."
    )

    progress = load_progress(args.progress_file)
    repos = progress["repos"]

    def save():
        if not args.dry_run:
            atomic_write_json(args.progress_file, progress)

    counts = {"created": 0, "resumed": 0, "skipped": 0, "failed": 0}
    would_create = []

    print()
    print(f"Packages to consider: {len(packages)}")
    print(f"Organization:         {ORG}")
    print(f"Topics:               {', '.join(TOPICS)}")
    print(f"Mode:                 {'DRY RUN' if args.dry_run else 'LIVE'}")
    print()

    try:
        for index, package in enumerate(packages, start=1):

            name = package["package"]
            prefix = f"[{index}/{len(packages)}] {name}"
            entry = repos.get(name)

            # Created by an earlier run of this script and finished.
            if entry and entry.get("status") == "complete":
                print(f"{prefix}: already completed earlier; skipping")
                counts["skipped"] += 1
                continue

            # Created by an earlier run of this script but not finished.
            if entry and entry.get("status") == "incomplete":
                if args.dry_run:
                    print(
                        f"{prefix}: would resume (remaining steps: "
                        f"{[s for s in STEPS if s not in entry['steps_done']]})"
                    )
                    continue
                if args.limit is not None and (
                    counts["created"] + counts["resumed"] >= args.limit
                ):
                    break
                print(f"{prefix}: resuming repository created earlier")
                try:
                    run_steps(client, package, entry, save)
                    entry["status"] = "complete"
                    save()
                    counts["resumed"] += 1
                except Exception as exc:
                    record_failure(name, describe(exc))
                    counts["failed"] += 1
                continue

            # Never created by this script: existing repos are left alone.
            try:
                exists = repo_exists(client, name)
            except Exception as exc:
                record_failure(name, f"existence check failed: {describe(exc)}")
                counts["failed"] += 1
                continue

            if exists:
                print(f"{prefix}: exists in {ORG}; skipping (no changes)")
                counts["skipped"] += 1
                continue

            if args.dry_run:
                print(f"{prefix}: would create")
                would_create.append(name)
                continue

            if args.limit is not None and (
                counts["created"] + counts["resumed"] >= args.limit
            ):
                print(f"\nReached --limit {args.limit}.")
                break

            print(f"{prefix}: creating {ORG}/{name}")
            try:
                created = step_create(client, package)
            except AlreadyExists:
                # Appeared between our check and the create call.
                print(f"  exists after all; skipping (no changes)")
                counts["skipped"] += 1
                continue
            except Exception as exc:
                record_failure(name, f"create failed: {describe(exc)}")
                counts["failed"] += 1
                continue

            entry = {
                "status": "incomplete",
                "html_url": created.get("html_url"),
                "created_at": utc_now(),
                "updated_at": utc_now(),
                "steps_done": [],
            }
            repos[name] = entry
            save()

            # Give GitHub a moment to finish initialising the new repository.
            time.sleep(2)

            try:
                run_steps(client, package, entry, save)
                entry["status"] = "complete"
                save()
                counts["created"] += 1
                print(f"  done: {entry['html_url']}")
            except Exception as exc:
                record_failure(name, describe(exc))
                counts["failed"] += 1

            time.sleep(args.repo_interval)

    except KeyboardInterrupt:
        print("\n\nInterrupted. Progress is saved; run again to resume.")

    print()
    print("=" * 70)
    if args.dry_run:
        print(f"DRY RUN: would create {len(would_create)}, "
              f"skip {counts['skipped']}, errors {counts['failed']}")
    else:
        print(
            f"created {counts['created']}, resumed {counts['resumed']}, "
            f"skipped {counts['skipped']}, failed {counts['failed']}"
        )
        if counts["failed"]:
            print(f"Failures logged in {FAILURE_LOG}; re-run to retry.")
    print(f"API calls this run: {client.calls}; "
          f"remaining in window: {client.remaining}")


if __name__ == "__main__":
    main()
