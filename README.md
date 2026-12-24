# InvestKitchen

**A local-first workspace for evidence-backed investment decisions**

InvestKitchen connects market context, source-backed knowledge, portfolio state and user policy with AI-assisted research. A self-hosted runtime maintains the evidence, permissions and review history behind user decisions.

[Product monorepo review · PR #97](https://github.com/johneybi/InvestKitchen/pull/97) · [Architecture](docs/architecture.md) · [Local web guide](docs/local-web-windows.ko.md)

## The product experience

![InvestKitchen UXDD design reference. Market breadth and index trends, related news, a synthetic account panel and conditions to review](docs/images/uxdd-reference.png)

*Design reference from the public monorepo review branch. All market figures, holdings, accounts and news in this preview are synthetic. The UXDD reference is an independent design artifact.*

The design organizes market context, relevant research and account changes so that a user can investigate a decision with its evidence nearby. The current product review implements a shared Web and Tauri Desktop client with separate reviewable runtime operations.

<details>
<summary>View the verified working product example</summary>

![InvestKitchen product Web example mode. A stored preopen market edition, source information and the chat entry](docs/images/web-example.png)

*Actual built Web client from PR #97 in synthetic example mode. The product UI and the UXDD design reference represent different workstreams.*

[Product source](https://github.com/johneybi/InvestKitchen/tree/de0735048d8f06ea074f966eb3180468e213db55/apps/web) · [Local verification record](https://github.com/johneybi/InvestKitchen/blob/de0735048d8f06ea074f966eb3180468e213db55/docs/monorepo-verification.md)

</details>

## Design and engineering decisions

My work spans the product’s information architecture, review flows, shared UI and runtime contracts.

- Preserve the source and revision of information so the user can revisit the evidence behind an analysis.
- Keep portfolio authority, external opinion, user policy, advice, decisions and transactions as distinct runtime records.
- Route bounded writes through a visible review and explicit approval, followed by a stored read-back.

The Web/Desktop monorepo is available as an open review PR with Web, Desktop, core and design checks passed. The product main and operational deployment follow their own release process.

## What it provides

- **Portfolio authority** — accounts, positions, cash observations, checkpoints, reconciliation, replay verification
- **Knowledge authority** — evidence, claims, provenance, freshness, supersession, bounded search
- **Policy and opinion weighting** — versioned advisory policy plus horizon-aware speaker weighting and reserve handling
- **Decision context** — safe composition of portfolio, policy, knowledge, history, and market capability results
- **History** — durable Decision and Transaction read models
- **Approval boundary** — preview → explicit approval → apply → read-back for bounded mutations
- **Read-only market/account adapters** — provider-neutral runtime contracts with credentials kept outside Git
- **Toss holding values** — average purchase price, purchase amount, market value and profit/loss; see [field meanings and rollout](docs/toss-holding-values.md).
- **Current account reads and optional automatic refresh** — approval-free broker reads plus a consented latest observation and current Portfolio view; see [configuration and boundaries](docs/account-observations.md).
- **MCP transport** — ChatGPT/Codex-compatible stdio gateway and Secure MCP Tunnel deployment wiring
- **Self-hosted deployment** — Synology-oriented Docker deployment templates

- **Advisory Plan lifecycle** — native create/replace/close preview/apply with trusted approvals, preserved history and stored read-back; see [configuration and rollout](docs/native-plan-lifecycle.md).

## Product boundary

```text
AI client
  intent · research · reasoning · explanation

InvestKitchen runtime
  state · evidence · calculation · policy · authorization · persistence
```

Core invariants:

- Chat memory is never authoritative portfolio state.
- Advice != Decision != Transaction.
- A provider observation does not automatically authorize a canonical write.
- External opinions remain attributed opinions; they do not become user policy automatically.
- Missing/conflicting identity fails closed instead of being guessed.
- Write operations are scoped, previewed, approval-bound, replay-protected, and read back after apply.
- Real brokerage credentials, holdings, cash balances, personal policy values, journals, and backups stay outside the repository.

## Repository layout

```text
protocol/v1/
  adapters/       capability adapters and context composition
  runtime/        portfolio, knowledge, policy, history and write services
  providers/      read-only provider adapters/workers
  security/       trusted approval and gateway authorization
  transport/      MCP/stdio tool surface
  schemas/        protocol contracts
  tests/          synthetic product tests

deploy/synology/  self-hosted Docker deployment templates
docs/             product and architecture documentation
```

## Quick start

Python 3.11+ is required.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
python3 -m pytest protocol/v1/tests -q
```

All tests and examples are designed to run without real brokerage accounts or personal portfolio data.

## MCP surfaces

Representative read capabilities:

- `portfolio.state`
- `account.state` (when a linked broker reader is configured)
- `knowledge.current`
- `knowledge.search`
- `policy.current`
- `opinion.weighting.current`
- `opinion.consensus`
- `decision.context`
- `decision.history`
- `transaction.history`
- `market.quote`
- `market.ohlcv`

Bounded write tools are exposed only when the server-owned grant permits them. Examples include Knowledge, Portfolio observation, account synchronization, Policy, and Opinion Weighting preview/apply flows.

Client capability differs by platform. A runtime may therefore expose read-only tools to one client and approved write tools to another while both use the same authoritative state.

## Opinion weighting

InvestKitchen can preserve a versioned weighting policy for attributed source views. The model supports:

- short / medium / long-term anchor weights
- a supplemental speaker pool
- reserve weight that is **not automatically redistributed** when evidence is missing
- per-speaker multipliers
- per-speaker, per-approach multipliers and decision roles

This produces an informational consensus view; it does not authorize an investment action or an order.

## Self-hosting

Synology deployment templates are under [`deploy/synology/`](deploy/synology/README.md). Runtime state, secrets, backups, account bindings, and personal data are mounted from paths outside this repository.

Never commit a real credential or generated personal-data bundle. See [`SECURITY.md`](SECURITY.md) and [`docs/public-data-boundary.md`](docs/public-data-boundary.md).

## Documentation

See [CONTRIBUTING.md](CONTRIBUTING.md) for the product repository, private Synology workspace, GitHub workflow, and deployment status rules.

- [`docs/product-plan.md`](docs/product-plan.md) — product definition and decision loops
- [`docs/architecture.md`](docs/architecture.md) — runtime/client authority boundaries
- [`docs/native-knowledge-write.md`](docs/native-knowledge-write.md) — native Knowledge write model
- [`docs/personal-advisory-write-path.md`](docs/personal-advisory-write-path.md) — bounded advisory write architecture
- [`docs/codex-client-usage.md`](docs/codex-client-usage.md) — write-capable MCP client model
- [`docs/manual-account-updates.md`](docs/manual-account-updates.md) — screen and statement updates for accounts without broker APIs
- [`docs/gemini-client-usage.md`](docs/gemini-client-usage.md) · [한국어](docs/gemini-client-usage.ko.md) — Read-only Gemini MCP and manual skill registration; synthetic Gemini reads verified, production rollout pending
- [`docs/chatgpt-app-product-opportunity.md`](docs/chatgpt-app-product-opportunity.md) — possible public ChatGPT app direction
- [`protocol/v1/README.md`](protocol/v1/README.md) — protocol reference

## Scope

InvestKitchen intentionally does **not** provide automatic real-money order execution. The reference implementation focuses on information, state, analysis context, explicit user policy, and controlled data mutation.

## License

No open-source license has been selected yet. Until a license is added, normal copyright rules apply.
