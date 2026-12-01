---
name: investkitchen-release
description: Run the InvestKitchen Core release workflow through the repository CLI. Use for release tier classification, approved Core shipping, release status, and operator-approved application of an existing release.
---

# InvestKitchen Core release

Use the checked-in `deploy/synology/ik_release.py` from a reviewed checkout. Follow
the repository rules in `AGENTS.md` and the NAS setup in
`deploy/synology/README.md`. Run commands under the authenticated GitHub operator
and the provisioned, non-interactive NAS SSH account. Keep credentials,
configuration values, and private state on their designated hosts.

1. Classify the changed paths with `ik_release.py tier`. Use `tier --pr NUMBER`
   after opening the PR so the result includes the complete GitHub change set.
2. Run the relevant local regressions. For release tooling, run
   `python -m pytest deploy/synology/tests -q` and
   `python -m pytest protocol/v1/tests -q` on Linux.
3. For an authorized Tier 1 release, run `ship NUMBER --dry-run` and then
   `ship NUMBER`. The CLI checks CI, pins the PR head for merge, checks the
   merged release range, dispatches the existing workflow, waits for the package,
   invokes the NAS once, and verifies the resulting Core source and run.
4. Route Tier 2 changes to the operator for review, merge, and release approval.
   Once the operator dispatches an approved release and the workflow succeeds,
   use `apply --run-id RUN_ID` only when production application is authorized.
5. Report the PR, workflow run, and observed NAS SHA and outcome. On a pending
   cutover, recorded retry, failed release, or mismatched source or run, use
   `status` to report what happened and leave recovery to the operator. A timeout
   or lost SSH response can occur after a mutation was submitted.

Pass the expected GitHub repository and configured SSH destination on the CLI.
Use the fixed Core commands and the existing artifact workflow for all release
operations. Keep receiver releases and manual NAS recovery on their documented
operator procedures.
