# External research exchange v1

InvestKitchen owns the protocol schemas and server-side acceptance. External producers can keep reviewed copies of schemas, generate data independently and deliver only versioned files. A product checkout, private analysis scripts, personal research and credentials are never required to build or start the product.

## Contract identities

JSON canonical hashes below use UTF-8/ASCII JSON, sorted property names, compact separators, and ASCII escapes (`json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`). These hashes identify contract contents independently of checkout newline conventions.

| Public contract | SHA-256 canonical JSON |
| --- | --- |
| [Market edition v1](../protocol/v1/schemas/market-edition-ingest.schema.json) | `fbff874a52af73111319b651c3613a713fcd894fea7ebecccc0085514560fb77` |
| [Research thesis v1](../protocol/v1/schemas/research-thesis.schema.json) | `402fc81bc1cddf554f99b1a51b265896ce687b8fdfeeb20fa602e5bf5af574bb` |
| [Thesis cases](../protocol/v1/fixtures/research-thesis.cases.json) | `33492575324612447e8c3b572e12d52c6367db8953d8e408d2b4b6488a729110` |
| [Thesis replay](../protocol/v1/fixtures/research-thesis.replay.json) | `7ee54895003c6f1e11e698c94c5bee9d61878ea2485890fc08fc2cfcd2d019c5` |

The market edition payload carries `schema_version: 1`, a UUID edition ID, dates and source times, and explicit parent/baseline relationships. Files are signed over exact payload bytes and metadata by a trusted publisher. The [local import flow](local-web-windows.ko.md) verifies publisher scope/kind/signature, previews and requires explicit approval before committing. The market edition wire contract is independent of account or execution authority.

## Independent synthetic replay

Publishable test inputs are the three [synthetic edition fixtures](../protocol/v1/tests/fixtures/intraday-edition-ingest). The external producer receives these files and its own reviewed v1 schema. It can export `preopen.json`, `intraday.json`, `intraday-correction.json` and a `manifest.json` with `contract_version: 1`, `schema_id`, `schema_sha256`, and ordered `payloads` entries (`file`, `sha256`). Payload hashes cover the exact bytes. This manifest is a compatibility check, not a publisher authorization or approval receipt.

The product test uses its own fixtures by default. It also accepts the producer output directory explicitly for a cross-repository test, without importing any external code into the product runtime:

```powershell
$env:IK_EXTERNAL_MARKET_DIR = $syntheticExchangeDirectory
.venv/Scripts/python.exe -m pytest -q protocol/v1/tests/test_web_market_import.py -k external_v1_exchange
Remove-Item Env:IK_EXTERNAL_MARKET_DIR
```

The test checks the versioned manifest and signs synthetic files with an ephemeral publisher, rejects unsupported envelope/schema versions and malformed dates, then verifies each approval, immutable original, pinned baseline and corrected latest edition after restart. Keys, generated data and results remain local. Optional legacy cross-repository tests are separately identified in the research service guide. No real file or provider is used.
