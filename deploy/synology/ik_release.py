"""Ship Tier 1 InvestKitchen Core PRs or apply a manually approved release run.

Set IK_RELEASE_REPO and IK_RELEASE_NAS or pass --repo OWNER/REPO and
--nas SSH_ALIAS before the subcommand. The NAS poll is unpinned. If a
concurrent release is selected, report the observed state and stop.
"""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import re
import subprocess
import threading
import time
from urllib.parse import urlencode

from release_common import CLIENTS, INITIAL_TARGETS, RELEASE_TARGETS, SHA, ReleaseError, require
from release_github import BRANCH, WORKFLOW
from release_tier import classify_paths

CI_WORKFLOW = "test.yml"
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
NAS_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,252}")
BUNDLE = re.compile(r"baseline|run-[1-9][0-9]{0,18}")
READ_TIMEOUT = 30
POLL_TIMEOUT = 1800
CI_TIMEOUT = 1800
RELEASE_TIMEOUT = 2700
WAIT_INTERVAL = 5
GH_BYTES = 16 * 1024 * 1024
NAS_BYTES = 16 * 1024
PAGE = 100
PR_FILE_CAP = 3000
COMPARE_FILE_CAP = 300


def run_command(args, *, label, timeout, limit, body=None):
    """Capture bounded stdout on Windows and Unix. Keep raw tool errors private."""
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1",
           "GH_NO_EXTENSION_UPDATE_NOTIFIER": "1", "NO_COLOR": "1"}
    try:
        process = subprocess.Popen(args, stdin=subprocess.PIPE if body is not None else subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        output = []

        def read():
            try:
                with process.stdout:
                    output.append(process.stdout.read(limit + 1))
            except OSError:
                pass

        try:
            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            deadline = time.monotonic() + timeout
            if body is not None:
                try:
                    with process.stdin:
                        process.stdin.write(body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
                except BrokenPipeError:
                    pass
            reader.join(max(0, deadline - time.monotonic()))
            require(not reader.is_alive(), f"{label} timed out")
            require(output and len(output[0]) <= limit, f"{label} output was unreadable or oversized")
            code = process.wait(timeout=max(0, deadline - time.monotonic()))
            require(code == 0, f"{label} failed (exit {code})")
            return output[0]
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=2)
    except (OSError, subprocess.SubprocessError) as error:
        raise ReleaseError(f"{label} failed or timed out") from error


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Metadata contains a duplicate field")
        result[key] = value
    return result


def decode_json(raw, *, allow_empty=False):
    def reject_constant(_):
        raise ReleaseError("Metadata contains an invalid JSON constant")

    if allow_empty and not raw:
        return None
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields,
                            parse_constant=reject_constant)
        require(result is not None, "Unexpected JSON null response")
        return result
    except (ValueError, RecursionError) as error:
        raise ReleaseError("Metadata is malformed") from error


def record(value):
    require(isinstance(value, dict), "Expected a metadata object")
    return value


def items(value, maximum):
    require(isinstance(value, list) and len(value) <= maximum,
            "Metadata listing was malformed or exceeded its limit")
    return value


def number(value, minimum=1, maximum=2**63 - 1):
    require(type(value) is int and minimum <= value <= maximum, "Invalid metadata integer")
    return value


def sha(value):
    require(isinstance(value, str) and SHA.fullmatch(value), "Invalid Git SHA in metadata")
    return value


def timestamp(value):
    require(isinstance(value, str)
            and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|\+00:00)", value),
            "Invalid UTC metadata timestamp")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ReleaseError("Invalid UTC metadata timestamp") from error


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def eventually(check, timeout, description):
    deadline = time.monotonic() + timeout
    while True:
        result = check()
        if result is not None:
            return result
        remaining = deadline - time.monotonic()
        require(remaining > 0, f"Timed out waiting for {description}")
        time.sleep(min(WAIT_INTERVAL, remaining))


def file_paths(entries):
    paths = []
    names = set()
    statuses = {"added", "removed", "modified", "renamed", "copied", "changed", "unchanged"}
    for entry in entries:
        entry = record(entry)
        path = entry.get("filename")
        change = entry.get("status")
        require(isinstance(path, str) and len(path) <= 4096 and path not in names
                and isinstance(change, str) and change in statuses, "Invalid changed-file metadata")
        names.add(path)
        paths.append(path)
        if "previous_filename" in entry or change in ("renamed", "copied"):
            previous = entry.get("previous_filename")
            require(isinstance(previous, str) and 0 < len(previous) <= 4096 and previous != path,
                    "Changed-file metadata is missing a valid previous filename")
            paths.append(previous)
    return paths


def report_tier(paths):
    result = classify_paths(paths)
    payload = json.dumps({"tier": result.tier, "reasons": result.reasons}, ensure_ascii=True)
    print(payload, flush=True)
    return result.tier


def require_tier_one(paths, description):
    require(report_tier(paths) == 1, f"{description} requires manual Tier 2 review")


class GitHub:
    def __init__(self, repo, command=run_command):
        self.repo = repo
        self.command = command

    def request(self, path, *, method="GET", body=None, allow_empty=False):
        label = f"GitHub {method} {path.partition('?')[0]}"
        args = ["gh", "api", "--hostname", "github.com", "--method", method,
                "-H", "Accept: application/vnd.github+json",
                "-H", "X-GitHub-Api-Version: 2022-11-28"]
        if body is not None:
            args.extend(("--input", "-"))
        raw = self.command([*args, f"repos/{self.repo}/{path}"], label=label, timeout=READ_TIMEOUT,
                           limit=GH_BYTES, body=body)
        return decode_json(raw, allow_empty=allow_empty)

    def same_repo(self, value):
        repository = record(value)
        name = repository.get("full_name")
        require(isinstance(name, str) and name.lower() == self.repo.lower(),
                "Metadata refers to a different repository")
        return number(repository.get("id"))

    def pull(self, pr):
        pull = record(self.request(f"pulls/{pr}"))
        base, head = record(pull.get("base")), record(pull.get("head"))
        require(number(pull.get("number")) == pr and base.get("ref") == BRANCH,
                "Expected a pull request targeting main")
        require(self.same_repo(base.get("repo")) == self.same_repo(head.get("repo")),
                "Expected a same-repository pull request")
        return pull

    @staticmethod
    def pull_snapshot(pull):
        return (sha(pull["base"].get("sha")), sha(pull["head"].get("sha")),
                number(pull.get("changed_files"), 0), pull.get("state"), pull.get("merged"),
                pull.get("commits"), pull["head"].get("ref"))

    def pull_paths(self, pr, pull):
        snapshot = self.pull_snapshot(pull)
        count = snapshot[2]
        require(count < PR_FILE_CAP, "Pull request reaches the GitHub changed-file limit")
        entries = []
        for start in range(0, count, PAGE):
            page = self.request(f"pulls/{pr}/files?per_page={PAGE}&page={start // PAGE + 1}")
            require(len(items(page, PAGE)) == min(PAGE, count - start),
                    "Pull request changed-file listing is incomplete")
            entries.extend(page)
        paths = file_paths(entries)
        require(self.pull_snapshot(self.pull(pr)) == snapshot,
                "Pull request changed while reading its files")
        return paths

    def pull_history_paths(self, pr, pull, head):
        count = number(pull.get("commits"), maximum=PAGE)
        if count == 1:
            return []
        entries = items(self.request(f"pulls/{pr}/commits?per_page={PAGE}&page=1"), PAGE)
        commits = [sha(record(entry).get("sha")) for entry in entries]
        require(len(commits) == count == len(set(commits)) and commits[-1] == head,
                "Pull request commit listing is incomplete")
        return self.commit_paths(commits)

    def commit_paths(self, commits):
        paths = set()
        for commit in commits:
            detail = record(self.request(f"commits/{commit}"))
            require(sha(detail.get("sha")) == commit, "Unexpected commit in changed-file history")
            changed = items(detail.get("files"), COMPARE_FILE_CAP)
            require(len(changed) < COMPARE_FILE_CAP, "A commit in the release history reaches the file limit")
            paths.update(file_paths(changed))
        return sorted(paths)

    def main_head(self):
        branch = record(self.request(f"branches/{BRANCH}"))
        require(branch.get("name") == BRANCH and branch.get("protected") is True,
                "GitHub main must be protected")
        return sha(record(branch.get("commit")).get("sha"))

    def comparison(self, base, head, page_size):
        info = record(self.request(f"compare/{base}...{head}?per_page={page_size}&page=1"))
        require(info.get("status") == "ahead" and number(info.get("behind_by"), 0) == 0
                and sha(record(info.get("merge_base_commit")).get("sha")) == base,
                "Expected the older SHA in the newer SHA's main history")
        return info

    def require_ancestor(self, base, head):
        if base != head:
            number(self.comparison(base, head, 1).get("ahead_by"))

    def range_paths(self, base, head):
        info = self.comparison(base, head, PAGE)
        entries = items(info.get("files"), COMPARE_FILE_CAP)
        require(len(entries) < COMPARE_FILE_CAP, "Deployment range reaches the GitHub compare file limit")
        paths = file_paths(entries)
        count = number(info.get("total_commits"), maximum=PAGE)
        commits = [sha(record(entry).get("sha")) for entry in items(info.get("commits"), PAGE)]
        require(count == number(info.get("ahead_by")) == len(commits) == len(set(commits))
                and commits[-1] == head and base not in commits,
                "Deployment range commit listing is incomplete")
        if count > 1:
            # The net comparison can omit a file changed and then reverted.
            paths.extend(self.commit_paths(commits))
        return list(dict.fromkeys(paths))

    def merge(self, pr, head):
        merged = record(self.request(f"pulls/{pr}/merge", method="PUT",
                                     body={"sha": head, "merge_method": "merge"}))
        require(merged.get("merged") is True, "GitHub did not confirm the head-pinned merge")
        return sha(merged.get("sha"))

    def workflow(self, filename):
        workflow = record(self.request(f"actions/workflows/{filename}"))
        require(workflow.get("path") == f".github/workflows/{filename}" and workflow.get("state") == "active",
                f"Expected active workflow {filename}")
        return number(workflow.get("id"))

    def runs(self, workflow, **filters):
        query = urlencode({"branch": BRANCH, "per_page": PAGE, **filters})
        listing = record(self.request(f"actions/workflows/{workflow}/runs?{query}"))
        count = number(listing.get("total_count"), 0, PAGE)
        runs = [record(run) for run in items(listing.get("workflow_runs"), PAGE)]
        ids = [number(run.get("id")) for run in runs]
        require(count == len(runs) == len(set(ids)), "Workflow run listing is incomplete or duplicated")
        return runs

    def run(self, run_id):
        run = record(self.request(f"actions/runs/{run_id}"))
        require(number(run.get("id")) == run_id, "GitHub returned the wrong workflow run")
        return run

    def identity(self, run, workflow, filename, event, *, branch=BRANCH, pull_ref=None):
        path = f".github/workflows/{filename}"
        run_path = run.get("path")
        require(isinstance(run_path, str), "Invalid workflow path")
        run_path, _, ref = run_path.partition("@")
        refs = {"", branch, f"refs/heads/{branch}"}
        if pull_ref is not None:
            refs.update((BRANCH, f"refs/heads/{BRANCH}", pull_ref))
        require(number(run.get("workflow_id")) == workflow
                and run_path == path and ref in refs
                and run.get("head_branch") == branch and run.get("event") == event
                and self.same_repo(run.get("repository")) == self.same_repo(run.get("head_repository")),
                f"Run does not match the trusted {filename} workflow and expected branch")
        return sha(run.get("head_sha"))

    def pr_rollup_run_ids(self, pr, base, head, branch):
        fields = "number,baseRefName,baseRefOid,headRefName,headRefOid,isCrossRepository,statusCheckRollup"
        raw = self.command(["gh", "pr", "view", str(pr), "--repo", f"github.com/{self.repo}", "--json", fields],
                           label=f"GitHub PR {pr} check rollup", timeout=READ_TIMEOUT, limit=GH_BYTES)
        rollup = record(decode_json(raw))
        require(number(rollup.get("number")) == pr and rollup.get("baseRefName") == BRANCH
                and rollup.get("headRefName") == branch and rollup.get("isCrossRepository") is False
                and sha(rollup.get("baseRefOid")) == base and sha(rollup.get("headRefOid")) == head,
                "PR head or base changed while reading the hosted check rollup")
        require("statusCheckRollup" in rollup, "PR response omitted its check rollup")
        checks = rollup["statusCheckRollup"]
        if checks is None:
            return set()
        link = re.compile(rf"https://github\.com/{re.escape(self.repo)}/actions/runs/([1-9][0-9]{{0,18}})"
                          r"(?:/job/[1-9][0-9]{0,18})?(?:\?pr=([1-9][0-9]{0,18}))?", re.IGNORECASE)
        run_ids = set()
        for check in items(checks, 1000):
            url = record(check).get("detailsUrl")
            match = link.fullmatch(url) if isinstance(url, str) else None
            if match and (match[2] is None or int(match[2]) == pr):
                run_ids.add(number(int(match[1])))
        return run_ids

    def require_pr_ci(self, workflow, pr, pull, *, dry_run):
        base, head, *_ = self.pull_snapshot(pull)
        branch = pull["head"].get("ref")
        require(isinstance(branch, str) and 0 < len(branch) <= 1024 and branch.isprintable(),
                "Pull request head ref is invalid")
        repo_id = self.same_repo(pull["base"].get("repo"))
        pull_ref = f"refs/pull/{pr}/merge"

        def matches(links):
            for linked in links:
                linked = record(linked)
                if number(linked.get("number")) != pr:
                    continue
                target, tip = record(linked.get("base")), record(linked.get("head"))
                if (target.get("ref") == BRANCH and tip.get("ref") == branch
                        and sha(target.get("sha")) == base and sha(tip.get("sha")) == head
                        and number(record(target.get("repo")).get("id")) == repo_id
                        and number(record(tip.get("repo")).get("id")) == repo_id):
                    return True
            return False

        def check():
            runs = self.runs(workflow, branch=branch, event="pull_request", head_sha=head)
            rollup = None
            candidates = []
            for run in runs:
                links = items(run.get("pull_requests"), PAGE)
                run_id = number(run.get("id"))
                if links:
                    if matches(links):
                        candidates.append(run_id)
                else:
                    # GitHub can omit PR links on the run. Corroborate its ID
                    # with a hosted check on the pinned PR before trusting it.
                    if rollup is None:
                        rollup = self.pr_rollup_run_ids(pr, base, head, branch)
                    if run_id in rollup:
                        candidates.append(run_id)
            require(len(candidates) <= 1, "Multiple hosted CI runs matched this PR head and base")
            if not candidates:
                return None
            run_id, = candidates
            run = self.run(run_id)
            links = items(run.get("pull_requests"), PAGE)
            if not links and rollup is None:
                rollup = self.pr_rollup_run_ids(pr, base, head, branch)
            require((matches(links) if links else run_id in rollup)
                    and self.identity(run, workflow, CI_WORKFLOW, "pull_request",
                                      branch=branch, pull_ref=pull_ref) == head,
                    "Hosted CI run does not match the pinned PR head and base")
            return successful(run, "PR CI")

        if dry_run:
            require(check() is not None, "Hosted PR CI has not succeeded for the pinned head and base")
        else:
            eventually(check, CI_TIMEOUT, f"hosted CI for PR {pr} at {head}")

    def wait_ci(self, workflow, source):
        def check():
            runs = self.runs(workflow, event="push", head_sha=source)
            require(len(runs) <= 1, "Multiple CI runs matched the merged SHA")
            if runs:
                run = self.run(number(runs[0].get("id")))
                require(self.identity(run, workflow, CI_WORKFLOW, "push") == source,
                        "CI run does not match the merged SHA")
                return successful(run, "Main CI")
            return None

        eventually(check, CI_TIMEOUT, f"main CI for {source}")

    def dispatch(self, workflow, source, baseline):
        return self.request(f"actions/workflows/{workflow}/dispatches", method="POST", allow_empty=True,
                            body={"ref": BRANCH, "return_run_details": True,
                                  "inputs": {"target": "core", "source_sha": source, "rollback_from": baseline}})

    def release_pair(self, run, workflow, target="core"):
        workflow_sha = self.identity(run, workflow, WORKFLOW, "workflow_dispatch")
        title = run.get("display_title")
        baseline = r"[0-9a-f]{40}|none" if target in INITIAL_TARGETS else r"[0-9a-f]{40}"
        pattern = rf"Synology {target} ([0-9a-f]{{40}}) from ({baseline})"
        match = re.fullmatch(pattern, title) if isinstance(title, str) else None
        require(match and number(run.get("run_attempt")) == 1, f"Expected a first-attempt {target} release run")
        number(record(run.get("actor")).get("id"))
        return match[1], match[2], workflow_sha


def successful(run, description):
    state = run.get("status")
    if state == "completed":
        require(run.get("conclusion") == "success", f"{description} completed without success")
        return run
    require(state in ("requested", "waiting", "pending", "queued", "in_progress")
            and run.get("conclusion") is None, f"{description} has invalid run state")
    return None


def dispatch_release(github, workflow, source, baseline, recheck):
    title = f"Synology core {source} from {baseline}"
    started = utc_now()
    filters = {"event": "workflow_dispatch", "head_sha": source,
               "created": ">=" + (started - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    seen = {number(run.get("id")) for run in github.runs(workflow, **filters)}
    recheck()
    started = utc_now()
    try:
        response = github.dispatch(workflow, source, baseline)
        returned = number(record(response).get("workflow_run_id")) if response is not None else None
    except ReleaseError as error:
        raise ReleaseError(f"Release dispatch is unconfirmed. Check GitHub before retrying. {error}") from error
    require(returned not in seen, "Dispatch returned a previously visible run ID")
    discovered = returned

    def candidates():
        ids = []
        for run in github.runs(workflow, **filters):
            run_id = number(run.get("id"))
            display_title = run.get("display_title")
            require(isinstance(display_title, str), "Invalid display title in release run listing")
            if run_id in seen or display_title != title:
                continue
            require(github.release_pair(run, workflow) == (source, baseline, source),
                    "A competing dispatch did not match the selected release")
            created = timestamp(run.get("created_at"))
            require(started <= created <= utc_now() + timedelta(seconds=5),
                    "A matching dispatch has an ambiguous creation time")
            ids.append(run_id)
        require(len(ids) <= 1, "Multiple new release runs match this dispatch. Review GitHub before applying")
        return ids

    def check():
        nonlocal discovered
        ids = [returned] if returned is not None else candidates()
        if not ids:
            return None
        run_id, = ids
        require(discovered in (None, run_id), "The new release run changed during discovery")
        if discovered is None:
            discovered = run_id
            print(f"Discovered release run {run_id}.", flush=True)
        run = github.run(run_id)
        require(github.release_pair(run, workflow) == (source, baseline, source),
                f"Release run {run_id} does not match the pinned dispatch")
        require(started <= timestamp(run.get("created_at")) <= utc_now() + timedelta(seconds=5),
                f"Release run {run_id} is outside the dispatch time window")
        result = successful(run, f"Release run {run_id}")
        if result and returned is None:
            require(candidates() == ids, "Release run discovery changed. Review GitHub before applying")
        return result

    if returned is not None:
        print(f"Dispatched release run {returned}.", flush=True)
    return eventually(check, RELEASE_TIMEOUT, f"Core release workflow for {source}")


def status_record(value):
    data = record(value)
    result = {}
    for key in ("current", "previous", "pending", "retry"):
        require(key in data, f"NAS status is missing {key}")
        result[key] = None if data[key] is None else sha(data[key])
    if data.get("current_bundle") is not None:
        bundle = data["current_bundle"]
        require(isinstance(bundle, str) and BUNDLE.fullmatch(bundle), "Invalid NAS bundle identifier")
        if bundle.startswith("run-"):
            number(int(bundle[4:]))
        result["current_bundle"] = bundle
    elif "current_bundle" in data:
        result["current_bundle"] = None
    if data.get("last_run_id") is not None:
        run_id = data["last_run_id"]
        if isinstance(run_id, str) and re.fullmatch(r"[1-9][0-9]{0,18}", run_id):
            run_id = int(run_id)
        result["last_run_id"] = number(run_id)
    elif "last_run_id" in data:
        result["last_run_id"] = None
    for key, limit in (("last_action", 32), ("last_outcome", 32), ("last_message", 64)):
        if data.get(key) is not None:
            value = data[key]
            require(isinstance(value, str) and 0 < len(value) <= limit
                    and re.fullmatch(r"[a-z][a-z0-9_-]*", value),
                    f"Invalid NAS {key}")
            result[key] = value
        elif key in data:
            result[key] = None
    if "updated_at" in data:
        updated_at = data["updated_at"]
        if updated_at is not None:
            timestamp(updated_at)
        result["updated_at"] = updated_at
    return result


class Nas:
    def __init__(self, alias, command=run_command, *, target="core"):
        self.alias = alias
        self.command = command
        self.target = target

    def invoke(self, action, timeout, *, body=None):
        args = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ClearAllForwardings=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10", "-o", "ConnectionAttempts=1",
                "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2", "-o", "ControlPath=none",
                self.alias, "sudo", "-n", f"/usr/local/sbin/ik-deploy-{self.target}-{action}"]
        kwargs = {} if body is None else {"body": body}
        label = "Core" if self.target == "core" else self.target
        return self.command(args, label=f"NAS {label} {action}", timeout=timeout, limit=NAS_BYTES, **kwargs)

    def status(self):
        return status_record(decode_json(self.invoke("status", READ_TIMEOUT)))

    def poll(self):
        self.invoke("poll", POLL_TIMEOUT)

    def apply(self, run_id):
        self.invoke("apply", POLL_TIMEOUT, body=f"{run_id}\n".encode("ascii"))


def ready_baseline(status):
    require(status["current"], "NAS has no known Core baseline")
    require(status["pending"] is None, "NAS has a pending Core operation. Review status before releasing")
    require(status["retry"] is None, "NAS has a failed Core release awaiting manual review or retry")
    return status["current"]


def verify_applied_run(status, run_id, action="poll"):
    bundle = status.get("current_bundle")
    last_run = status.get("last_run_id")
    outcome = status.get("last_outcome")
    last_action_succeeded = status.get("last_action") == action and outcome == "success"
    if bundle is None:
        return last_run == run_id and last_action_succeeded
    return (bundle == f"run-{run_id}" and last_run in (None, run_id)
            and status.get("last_action") in (None, action) and outcome in (None, "success"))


def apply_release(github, nas, run_id, workflow, *, expected=None):
    run = github.run(run_id)
    pair = github.release_pair(run, workflow)
    require(expected is None or pair == expected, f"Release run {run_id} changed since dispatch verification")
    source, baseline, workflow_sha = pair
    require(successful(run, f"Release run {run_id}"), "Release run has not completed successfully")
    github.require_ancestor(workflow_sha, github.main_head())
    github.require_ancestor(source, workflow_sha)

    status = nas.status()
    current = ready_baseline(status)
    if current == source:
        print(f"Core already runs {source}. No poll issued.", flush=True)
        require(verify_applied_run(status, run_id),
                f"The running source could not be attributed to release run {run_id}")
        return
    require(source != baseline and current == baseline,
            f"NAS baseline mismatch. Run {run_id} requires {baseline}, current Core is {current}")

    poll_error = None
    try:
        nas.poll()
    except ReleaseError as error:
        poll_error = error
    try:
        observed = nas.status()
    except ReleaseError as error:
        raise ReleaseError(f"NAS poll was issued once for run {run_id}. Outcome unavailable. "
                           "Check status before any further action.") from error
    print(json.dumps(observed), flush=True)
    if poll_error is not None:
        raise ReleaseError(f"NAS poll for run {run_id} returned an error. "
                           "Review the reported status before any further action.") from poll_error
    require(verify_applied_run(observed, run_id) and observed["current"] == source
            and observed["previous"] == baseline and observed["pending"] is None and observed["retry"] is None,
            f"NAS poll did not confirm run {run_id} at {source}. "
            "Another release may have been selected. Review the reported status before any further action.")
    print(f"Verified Core {source} from release run {run_id}.", flush=True)


def apply_exact_release(github, nas, run_id, workflow, *, target):
    action = "apply" if target == CLIENTS else "poll"
    run = github.run(run_id)
    source, baseline, workflow_sha = github.release_pair(run, workflow, target)
    require(successful(run, f"Release run {run_id}"), "Release run has not completed successfully")
    github.require_ancestor(workflow_sha, github.main_head())
    github.require_ancestor(source, workflow_sha)
    before = nas.status()
    if before["current"] != source or not verify_applied_run(before, run_id, action):
        recoverable = before["pending"] is None or before.get("last_run_id") == run_id
        require(recoverable and (before["current"] or "none") == baseline,
                f"NAS {target} baseline does not match the release. Review status before applying")
        try:
            nas.apply(run_id)
        except ReleaseError as error:
            observed = nas.status()
            reverted = observed.get("last_outcome") == "rolled_back" or observed.get("last_message") == "cutover_recovered"
            require(not reverted, f"NAS {target} reverted release run {run_id}. Review status before retrying")
            raise error
    observed = nas.status()
    require(observed["current"] == source and observed["previous"] == (None if baseline == "none" else baseline)
            and observed["pending"] is None and observed["retry"] is None
            and verify_applied_run(observed, run_id, action),
            f"NAS {target} did not confirm release run {run_id}")
    print(f"Verified Synology {target} {source} from release run {run_id}.", flush=True)


def ship(github, nas, pr, dry_run):
    pull = github.pull(pr)
    require(pull.get("state") == "open" and pull.get("draft") is False and pull.get("merged") is False,
            "Ship requires an open, non-draft pull request")
    require_tier_one(github.pull_paths(pr, pull), f"PR {pr}")
    base, head, *_ = github.pull_snapshot(pull)
    history_paths = github.pull_history_paths(pr, pull, head)
    if history_paths:
        require_tier_one(history_paths, f"PR {pr} commit history")
    require(github.main_head() == base, "Main changed during PR preflight. Review and rerun ship")
    baseline = ready_baseline(nas.status())
    if baseline != base:
        require_tier_one(github.range_paths(baseline, base), "Existing main deployment range")
    ci = github.workflow(CI_WORKFLOW)
    release = github.workflow(WORKFLOW)
    github.require_pr_ci(ci, pr, pull, dry_run=dry_run)
    checked = github.pull(pr)
    require(github.pull_snapshot(checked) == github.pull_snapshot(pull)
            and checked.get("draft") is False, "Pull request changed while checking hosted CI")
    require(github.main_head() == base, "Protected main changed while checking hosted PR CI")
    require(checked.get("mergeable_state") == "clean", "GitHub does not report the pull request ready to merge")
    if dry_run:
        print(f"Dry run for PR {pr} at head {head}. Main {base}. Core baseline {baseline}.", flush=True)
        return

    require(ready_baseline(nas.status()) == baseline, "NAS baseline changed during PR preflight")
    try:
        source = github.merge(pr, head)
    except ReleaseError as error:
        raise ReleaseError(f"Merge of PR {pr} is unconfirmed. Check GitHub before retrying. {error}") from error
    print(f"GitHub merged PR {pr} as {source}.", flush=True)
    merged = github.pull(pr)
    require(merged.get("merged") is True and merged.get("state") == "closed"
            and sha(merged["head"].get("sha")) == head and sha(merged.get("merge_commit_sha")) == source,
            "GitHub PR metadata did not confirm the exact merged commit")
    github.require_ancestor(source, github.main_head())
    github.wait_ci(ci, source)
    if baseline == source:
        require(ready_baseline(nas.status()) == source, "NAS baseline changed while waiting for CI")
        print(f"Core already runs {source}.", flush=True)
        return
    require_tier_one(github.range_paths(baseline, source), "Merged Core deployment range")

    def recheck():
        current = ready_baseline(nas.status())
        require(current == baseline, f"NAS baseline changed from {baseline} to {current}. Dispatch stopped")
        require(github.main_head() == source,
                "Protected main moved after the selected merge. Dispatch stopped before running a different revision")

    run = dispatch_release(github, release, source, baseline, recheck)
    apply_release(github, nas, number(run.get("id")), release, expected=(source, baseline, source))


def positive_id(value):
    if re.fullmatch(r"[1-9][0-9]{0,18}", value) and int(value) <= 2**63 - 1:
        return int(value)
    raise argparse.ArgumentTypeError("expected a positive GitHub ID")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=os.environ.get("IK_RELEASE_REPO"), metavar="OWNER/REPO")
    parser.add_argument("--nas", default=os.environ.get("IK_RELEASE_NAS"), metavar="SSH_ALIAS")
    commands = parser.add_subparsers(dest="command", required=True)
    tier = commands.add_parser("tier", help="classify paths or the complete changed-file list of a PR")
    tier.add_argument("paths", nargs="*")
    tier.add_argument("--pr", type=positive_id, metavar="N")
    status = commands.add_parser("status", help="read the deployment status on the NAS")
    status.add_argument("--target", choices=sorted(RELEASE_TARGETS), default="core")
    ship_cmd = commands.add_parser("ship", help="preflight and ship an open Tier 1 PR")
    ship_cmd.add_argument("pr", type=positive_id, metavar="PR")
    ship_cmd.add_argument("--dry-run", action="store_true")
    apply_cmd = commands.add_parser("apply", help="apply an existing successful, approved release run")
    apply_cmd.add_argument("--target", choices=sorted(RELEASE_TARGETS), default="core")
    apply_cmd.add_argument("--run-id", type=positive_id, required=True, metavar="ID")
    args = parser.parse_args(argv)
    if args.command == "tier" and args.pr is not None and args.paths:
        parser.error("tier accepts either paths or --pr")
    if args.command in ("ship", "apply") or (args.command == "tier" and args.pr is not None):
        if not args.repo or not REPOSITORY.fullmatch(args.repo) or args.repo.split("/")[1] in (".", ".."):
            parser.error("provide --repo OWNER/REPO or set IK_RELEASE_REPO")
    if args.command != "tier" and (not args.nas or not NAS_ALIAS.fullmatch(args.nas)):
        parser.error("provide --nas SSH_ALIAS or set IK_RELEASE_NAS")

    try:
        github = GitHub(args.repo)
        target = getattr(args, "target", "core")
        nas = Nas(args.nas) if target == "core" else Nas(args.nas, target=target)
        if args.command == "tier":
            paths = args.paths if args.pr is None else github.pull_paths(args.pr, github.pull(args.pr))
            report_tier(paths)
        elif args.command == "status":
            print(json.dumps(nas.status()))
        elif args.command == "ship":
            ship(github, nas, args.pr, args.dry_run)
        else:
            workflow = github.workflow(WORKFLOW)
            if target == "core":
                apply_release(github, nas, args.run_id, workflow)
            else:
                apply_exact_release(github, nas, args.run_id, workflow, target=target)
    except ReleaseError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
