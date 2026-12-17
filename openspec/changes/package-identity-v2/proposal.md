## Why

The tool picks the in-game package card to buy by one pair of texts: the package text (today the coin amount) and the price printed below it. That pair is unique for the 15 cards of the one store observed so far, but nothing guarantees it: a card with the same coin amount and the same price on another scroll page would be bought by mistake (the tool taps the first match it meets while swiping), and a package without a coin number can only be keyed by a whole title line that the OCR may not read the same way twice. Every refusal that happens after the customer's game login has already cost the customer an OTP (and possibly a monthly Data Transfer), so identity problems must be caught before an order is dispatched, not during the purchase.

This change is a plan for review. Nothing is implemented yet.

## What Changes

- **One definition of "card"** in the tool: OCR lines are grouped into cards once per screenshot (using a marker line that every card of the pool contains, e.g. `Paid:` for eFootball). The "remaining 1" check, the extra-text checks and the counting of matches all use that single grouping instead of re-deriving card membership per pair of lines (the source of both bugs fixed on 2026-12-17).
- **Package identity v2**: besides the anchor text and the per-currency price, a package may declare up to three texts that MUST be on its card (`need`), up to three that MUST NOT (`deny`), and a `scan` mode (`first` = today, `all` = scan the whole list and require exactly one distinct matching card). `need` / `deny` match whole words inside one line, never substrings (`Free: 3` must not match `Free: 323`).
- **Duplicate-safe selection**: when several cards on screen share the anchor + price, the tool keeps all candidates and filters them by `need` / `deny`; it taps only when exactly one card is left. Two distinct matching cards seen at any time during an order = refuse, no tap.
- **Catalogue check** («Kiểm tra danh mục»): a read-only tool action that scans the whole package list on a device, stitches the screens, and reports for every configured package whether it matches 0, exactly 1, or 2+ cards, plus the cards no package claims. Results are sent to the shop.
- **Shop**: package form gains the `need` / `deny` / `scan` fields and a pool rule for the card marker; saving rejects two active packages of one game with an identical identity in a shared currency; the tool page shows the latest catalogue result per currency; a package reported as ambiguous (2+) is not dispatched.
- **Capability gate**: the tool announces `ident2`; the shop never dispatches a v2 package to a tool that does not, so an old tool cannot buy on coin + price alone exactly where that is unsafe. No change to scripts, `groups.json`, or the default-groups secret: identity is applied from the job item, not from step fields.
- **Rollout rule**: in the first phase the new matcher can only refuse more than the old one (old and new must agree before any tap).

Nothing is removed. No **BREAKING** change: packages without `need` / `deny` / `scan` behave exactly as today.

## Capabilities

### New Capabilities

- `package-card-identity`: how the tool groups OCR lines into cards, decides which single card is a package (anchor, price, need, deny, once-left), and refuses when the answer is not exactly one.
- `catalog-check`: the read-only whole-list scan on a device, the stitched card list, the per-package match report, and its delivery to the shop.
- `shop-package-identity`: the shop-side package identity fields, validation, pool card-marker rule, capability gate at claim time, and the display / gating of catalogue results.

### Modified Capabilities

None (no specs exist yet in `openspec/specs/`).

## Impact

- **Tool (this repo)**: `app/stepexec.py` (card grouping, candidate picking, list scan), `app/ocr.py` (word-bounded matching), `app/jobflow.py` (identity from the job item, once-left via cards, refusal verdicts), `app/runner.py` / `app/presence.py` / `app/gateway.py` (capability, catalogue report), GUI + MCP/CLI (catalogue check action), new test fixtures (OCR lines of the 7 real shop screenshots, IDs scrubbed) and tests.
- **Shop (separate private repo)**: `FarmTool` (package meta, pool view, problems, rule list), `FarmJobRepository` (capability gate, ambiguous-package gate), `FarmSyncRepository` (catalogue report), package form partial, tool admin page, tests, `docs/FARM-TOOL.md`. One migration for the catalogue results table.
- **API contract** `/api/tool/farm/`: `pools` gains `need` / `deny` / `scan` per package and the card marker; `sync` and `claim` gain `caps`; `sync` gains `catalog`. All additive.
- **Operations**: after each store rotation (new sale cards) someone runs the catalogue check on one device per store currency. A full scan costs about 1.5 minutes (measured: 7 screens in ~95 s).
- **Not covered by evidence**: only one store (¥), one game account and one device size (iPhone 8 landscape) have been observed; no card without a coin number has been seen; the purchase-result texts are still unknown because the purchase step has never been run.
