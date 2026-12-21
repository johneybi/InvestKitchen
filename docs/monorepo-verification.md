# InvestKitchen product monorepo verification and recovery

MONO-M0–M6 local verification was completed on 2026-12-21. The verified product code and test candidate is `99632806987df18eef3078fa68544993aa926d95` on `feat/product-monorepo`, descended from product main `b4d643fd99b1d0c4862dc95253302ac3463d8442` through the public boundary commit `56bb4b8`. The subsequent record commit adds documentation and the separately exercised rollback rehearsal tool. The product branch is local pending review and publication approval.

## Milestone evidence

| Stage | Verified revision and evidence |
| --- | --- |
| M0 | Product and source revisions fixed, 1,173 inventory entries with unique source/commit/path keys and 34 exact M1 source blobs. |
| M1 | `f17450a99712fb19990501308fb44937b5ce5c48` – fresh Windows checkout, 23 web tests, 5 local API tests, Edge 9+6 scenarios. |
| M2 | `05dfb3401a4792c8f408b2842d09cb5dd06de2e1` – 90 WEB and 7 MONO tasks, matched status/dependencies/goals, 6 harness tests, 30 Windows contract tests, actual selected web checks, independent path-scoped CI definitions. |
| M3 | `fc3efdf7c5546927d9ab0915dddceb99e90f2335` – shared product screens and restricted native IPC, isolated WebView2 first profile, approved account, signed file, source and two thesis editions, shutdown/restart, read-only refusal. |
| M4 | `95408c30aeb61c9976936a2fbaba08fd62cfeee9` and `0f74b928f94bf89805e2af8d5372a69800352bed` – three source variants compared; independent reference preview passes two entries and four widths. Adding design left all six Web/Desktop build assets byte-identical. Python wheel (200 entries) and client release source archive (319 entries) exclude design. |
| M5 | Product `d537b4cf591d154e133e85d9a5e92f4a8047d5e6` with Analyst `9a42658859dbae35f0f9f26c7f1885032920c1ba` – reviewed v1 canonical schema/fixture identity, three independently generated edition files, malformed version/date refusal at producer and consumer, explicit signed approval/readback, prior scoped roundtrip, three optional synthetic cross-repository tests. The existing Analyst consumer's 6 client tests, type check and build also pass. |
| M6 | Candidate `99632806987df18eef3078fa68544993aa926d95` – independent reinstallation and regression, previous M1 and M3 checkouts rebuilt/replayed as applicable, stopped synthetic profile copied and read through both previous and current code. Original source and backup hashes remained unchanged. |

## Final regression conditions

- Windows fresh single checkout: Python 3.11.9, Node.js 22.21.1, Svelte/Vite client builds, Rust 1.100.1 with the installed Windows GNU linker. Local web dependencies only for product first use. Harness 6, selected API/contract 38, web unit 23, Desktop IPC unit 2, Rust 1. Web and Desktop type checks had zero errors and zero warnings. Browser 9+6 and hidden native 3 scenario groups passed. The isolated UXDD preview passed both entries and 320/375/1024/1440 widths.
- Linux native checkout at the same source SHA: protocol and Synology test suites 1,008 passed, 25 skipped, 17 subtests passed. Static Compose tests use a standalone verified Compose CLI without a Docker daemon. Skips cover Windows-profile-only tests, optional legacy data and cross-repository cases, and the packaged Docker receiver. Windows and the three explicit synthetic M5 cross tests were exercised separately.
- Product `protocol/v1/schemas`, Core test workflow and Synology release approval/package workflow retain their original source content. The runtime changes comprise the new Windows desktop child process entry and shared view/native transport. Source assets in the product web migration match the 33 unchanged blobs and one adapted shared App. Existing WEB task IDs/statuses/dependencies/goals and historical acceptance evidence were preserved.

## Recovery rehearsal

Create a new checkout at a verified revision without changing active worktrees. In this rehearsal the prior web revision `f17450a` completed the two browser headless suites; the prior native revision `fc3efdf` was independently installed, built and exercised through all three native scenario groups. The final candidate and prior native revision also passed a stopped synthetic profile copy/readback rehearsal:

```powershell
python -B tools/verify_profile_rollback.py --current $verifiedCurrentCheckout --previous $verifiedPreviousCheckout
```

Both checkouts must already contain their own Windows Python environment and built web assets. The tool creates a new synthetic profile, approves market and account data, stops the process, makes a separate backup and restored copy, and verifies identical checkpoint and payload identities through the previous and current runtime. The original and backup contents stay unchanged. Use the existing approved backup procedures for personal or production state.

## Ownership and outstanding release gates

Product Web, Desktop and shared client changes are owned here. The design reference has its own preview and CI. The original Analyst and three design revisions remain preserved. Specialist legacy screens and optional personal counter-review, subscription/model, mentor/Whisper and other research integrations remain in their independent consumer pending product feature-level integration. The source Windows native first-use scope is verified; packaged installer, bundled Python release, live user acceptance, remote Actions, protected-main merge, deployment, and operational verification remain pending. No user account, broker, NAS or publishing operation was exercised. Actual obsolete branch/worktree or user-file deletion remains a separate approved activity.
