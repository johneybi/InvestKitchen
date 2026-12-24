# InvestKitchen UXDD reference preview

This is a synthetic design preview for reviewing information architecture, navigation, empty states and market-first workflows. All example prices, holdings, valuations, statements and research are synthetic. The preview provides no live API, account, broker, model or product approval connection. Only the privacy display preference persists locally.

## Source comparison (MONO-M4)

| Variant | Original revision | Observed difference |
| --- | --- | --- |
| Initial UXDD | `778d94888f1455318a48bda1cf31b1a6d1a4befa` | Market-first home, separate knowledge/library experiment and day-flow routes. |
| UXDD v2 | `c67a6521a1426b356f3966453f9ac894eac0082e` | Changes in 14 files versus initial, including navigation, discussion, condition cards and account sections. |
| UXDD home | `75cc9a3af60f9e683a7ae92954e51fedc5dd9ea1` | Changes in 11 files versus v2 (17 versus initial), consolidating news and account context, full-width sector map and market ranking. |

The home variant is carried as the reference preview because it incorporates the market-first home and later discussion/navigation changes in one synthetic flow. The earlier alternatives, design review notes and unresolved layout alternatives remain in the original design history. The selection is for independent preview and comparison, with product implementation and user acceptance tracked separately.

## Preview

From the product root:

```powershell
Set-Location design/uxdd
npm ci
npm run check
npm run build
npm run preview -- --host 127.0.0.1 --port 4189
```

- `/flow.html#today` – market-first home and contextual account changes; full-width sector map and stock ranking.
- `/flow.html?start=empty#today` – empty first-use state.
- `/flow.html#brief-open` – pinned preopen edition scenario.
- `/flow.html#samsung` – company view, and `/flow.html#compare` – synthetic cross-person comparison.
- `/` – separate knowledge-home experiment.

The two preview entries build only in this directory. They are excluded from product Web, Tauri, Python and runtime delivery. The product repository tracks this reference source independently from the original design worktrees and QUILT.

Headless preview regression from the product root: `node design/uxdd/tests/preview.mjs dist/windows-web-browser/node_modules/playwright-core/index.mjs` (install Playwright Core as described in the Windows web guide).
