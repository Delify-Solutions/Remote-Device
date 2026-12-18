## Context

**How a package is bought today.** The shop sends each job item with `ocr_text` (anchor, usually the coin amount, `|` separates spellings), a `price_text` (the per-currency display of the device's wallet, or the default) and `limit_type`. The purchase step `tap_text {{package.ocr_text}}` with `near {{package.price_text}}` and `scroll left` calls `stepexec._find_card`, which calls `pick_card` on every screen:

- `_line_hits` keeps lines whose whole normalised text equals one alternative (`ocr.whole_line`: letters and digits only, so `Starter Set: Luis Suärez` equals `Starter Set: Luis Suárez`, but a fragment such as `Luis Su` never matches).
- A candidate pair is anchor line + price line below it, within 15 % of the width and 35 % of the height, with no line of the anchor's "kind" in between.
- `pick_card` refuses when two different anchor lines qualify **on the same screen**.
- `_find_card` swipes until the first screen with a match and returns it. It never looks further, so a second identical card on another screen is invisible to it.
- `once_left_in_card` and `JobFlow._once_left` re-derive card membership with their own geometry (owner = nearest same-kind line above), which is where both bugs fixed on 2026-12-17 came from.

**Evidence gathered (2026-12-17, iPhone 8 landscape, 1334×750, ¥ store, one game account).** Seven screenshots cover the whole list (kept locally in the git-ignored `shots/efootball-shop-jpy-20261217/` with the prototype scripts `cards_proto.py` and `cards_check.py`):

- 15 cards: 6 once-only in a single row (Sale 190 / 800 / 1,500; Starter Sets Bambang Pamungkas 10, Luis Suárez 50, Iker Casillas 100) and 9 regular cards in a two-row grid.
- Every card has a `Paid: N` and a `Free: N` line; once-only cards add `Remaining: 1`; Starter Sets add a title line about 100 px left of the coin column and player rating numbers (`99`, `100`, `95`) above it.
- OCR always drops the `¥`, so prices are plain numbers.
- Coin amounts collide (`100` regular / Casillas), prices collide (¥120, ¥590, ¥1,160 sale / regular), `Paid: 97` appears on Sale 190 **and** regular 100 (they differ only by `Free: 93` / `Free: 3`). Only the pair anchor + price is unique.
- Prototype results:
  - Grouping lines into cards by the `Paid:` marker (cards = column band × marker row, vertical band −16 % … +22 % of the height around the marker) gives clean cards on all seven screens.
  - Stitching the screens by neighbour order gives exactly 15 distinct cards (the 5,000 / 10,000 / 15,000 cards appear on 2–3 screens each and are counted once).
  - Old matcher + grouped card + word-bounded extra texts: every one of the 15 packages selects exactly one card; the six once-only cards show `Remaining: 1` and no regular card does; `need Free: 3` does not match `Free: 323`; a title-anchored package (`Starter Set: Luis Suárez` + ¥100) matches; a wrong `need` (`Casillas` on coin 100) refuses.
  - The earlier "Starter Sets by name fail" result came from using a **fragment** of the title as the anchor. The full title line works; fragments need the new word-bounded `need`.
- A full list scan took about 95 s (seven screens, 21:54:00 → 21:55:35, including a 2 s settle per screen).

**Constraints.**
- No tapping inside the store unless the item is certain. A refusal after the customer's login has already cost the customer an OTP and possibly one monthly Data Transfer, so the plan must catch problems before dispatch wherever it can.
- The shop, not the tool, picks orders. Anything the tool learns about catalogue problems must reach the shop to change dispatch.
- Tools in the field update late (the installed app is still older code). An old tool must never be handed an order whose safety depends on the new checks.
- This repo is public: fixtures may hold OCR line text and geometry only, with any account identifier removed.

## Goals / Non-Goals

**Goals:**
- One shared definition of "card" for selection, once-only checks and counting.
- Packages that share coin amount and price can be sold safely when an extra text separates them, and are refused (never guessed) when nothing does.
- Packages without a coin number can be identified by title words plus price.
- Identity problems are found before an order is dispatched (catalogue check + shop validation), with in-order refusal as the last line of defence.
- No behaviour change for packages that declare nothing new; rollout in independently shippable phases where the new logic can only refuse more.

**Non-Goals:**
- Image-based card matching (template or visual similarity).
- Selecting cards by position or index.
- Auto-generating package configuration from the scan (the check reports; a human configures).
- Running the purchase step or learning purchase-result texts (still forbidden).
- Other games, stores or screen sizes beyond making the marker and thresholds configurable; they need their own screenshots before being trusted.

## Decisions

### D1. Group lines into cards by a per-pool marker, then decide per card
Cards are built once per screenshot from a marker text present exactly once in every card (`Paid:` for eFootball), configured as a pool rule (`card_marker`). Columns are clustered by the marker's left edge; a card spans from its column's left edge to the next column's, and vertically from 16 % of the height above the marker to 22 % below, each line going to the nearest marker of its column. Lines touching the screen edge make the card partial.
- *Alternative: add a third text to the pairwise `pick_card` logic.* Rejected: every new check would re-derive membership with its own geometry, which is exactly what produced the two once-left defects.
- *Alternative: infer cards from layout without a marker (clustering all lines).* Rejected for now: headers, footers and player ratings sit close to cards; the marker gave clean results on all seven screens with no tuning per screen.
- The band values come from one device size; they are parameters with the measured values as defaults and are re-validated by the catalogue check on any new device.

### D2. Keep the anchor + price pair; add `need`, `deny`, `scan`
A package's card = the grouped card containing a line equal to the anchor (today's whole-line rule) and, below it in the same card, a line equal to the price for the wallet currency, plus all `need` and no `deny` texts. `need` / `deny` match a run of whole words within one line, on normalised text that keeps spaces and joins thousands separators (`1,500` → `1500`).
- *Alternative: make the anchor itself a substring match.* Rejected: `500` would match `1,500` and `Paid: 97` would match `Paid: 977`.
- *Alternative: a free-form "card must contain" list replacing anchor and price.* Rejected: anchor + price gives the tap point and is the pair already proven unique on the real store.

### D3. Count distinct cards across screens by neighbour stitching
A sighting is the same card as an earlier one when its text fingerprint is equal and its known left / right neighbours are equal; partial neighbours are unknown. When this cannot be proven, the sightings count as two. During an order, the tool keeps the distinct matching cards it has seen while scrolling; two = refuse. With `scan: all`, the tool scans the whole list first, requires exactly one, scrolls back, and re-checks that the card under the pointer has the same fingerprint and neighbours before tapping.
- *Alternative: scan the whole list for every package.* Rejected as default: about 95 s per item and more swipes on a live customer session. It is opt-in per package, and the catalogue check covers the rest before dispatch.

### D4. Identity travels with the job item
`need`, `deny`, `scan` and the pool's `card_marker` come from the shop (`pools` / job items) and are applied by the tool to the purchase step that taps `{{package.ocr_text}}`. No script field changes, so `groups.json`, the default-groups secret, the script editor and the AI script generator stay as they are.
- *Alternative: new step fields in the script.* Rejected: four places hold scripts, and a script edited without the new fields would silently buy on coin + price alone.

### D5. Capability gate at claim time
The tool sends `caps: ["ident2"]` in `sync` and `claim`. The shop dispatches an order with any identity-v2 item only to claims announcing `ident2`. This mirrors the `web_rev` gate used for web-declared wallets.
- *Alternative: rely on everyone updating.* Rejected: an old tool ignores `need` / `deny` and would buy on anchor + price exactly for the packages that need more.

### D6. Catalogue check is read-only and feeds dispatch
A tool action scans the list on an idle device (never during or holding an order), builds the distinct cards, matches every package for the device's currency, and reports 0 / 1 / 2+ per package plus the unclaimed cards. The result is shown in the app and sent with the next `sync`; the shop keeps the latest result per device and pool, shows it per currency, and does not dispatch a package reported 2+ to devices of that currency. 0 and "not checked" are warnings only (default; see Open Questions).
- *Alternative: run the check automatically before each order.* Rejected: the store differs per customer account (bought once-only cards disappear), and the check needs about 1.5 minutes. The in-order duplicate rule (D3) covers per-account differences.

### D7. Rollout: the new matcher can only refuse more
Phase 1 computes the grouped-card decision next to the existing one; the purchase proceeds only when both select the same line (and, for once-only items, both say "left"). A disagreement (different card, or different "left" answer) stops the item as a tool error — never as "already bought" — and saves the screenshot under `debug/ident/`. After the phase has run on real orders without unexplained disagreements, the old path is removed in a separate change.

### D8. Fixtures from real screens, scrubbed
Tests use the OCR lines (text + geometry) of the seven screenshots, stored as JSON fixtures in `app/tests/fixtures/`, with any line that could identify an account removed. Screenshots themselves stay out of the public repo.

## Risks / Trade-offs

- [Only one store, one account and one screen size observed] → marker and band are pool / device parameters; the catalogue check is required on each new device and currency before enabling identity-v2 packages there.
- [A card type without the marker (e.g. a future non-coin bundle without `Paid:`)] → such cards are reported as "not grouped" by the catalogue check; packages for them cannot be identity-v2 until the pool marker rule lists an extra marker (the rule accepts alternatives).
- [Refusals after login still cost the customer an OTP / Data Transfer] → validation at save time and the 2+ dispatch gate catch configuration and store problems before dispatch; in-order refusals remain only for per-account differences.
- [Stitching cannot tell two truly identical cards with identical neighbours apart] → it counts uncertain sightings as two, so the error direction is a refusal, never a wrong tap.
- [Whole-list scan doubles the time of an item] → opt-in per package; the shop shows the extra time on the package form.
- [Old shop with new tool] → the tool sees no `need` / `deny` / `scan` and behaves as today; nothing breaks.
- [OCR reading a word differently (e.g. `Suärez`)] → matching is accent-insensitive and the catalogue check shows the exact text read, so the admin can add a spelling with `|`.

## Migration Plan

1. **Phase 1, tool only:** card grouping, word-bounded matching, fixtures, shadow decision (D7). Ships with a tool release; no shop change.
2. **Phase 2, tool only:** catalogue check in the app and the MCP / command line, local report. Useful immediately for configuring the ¥ prices.
3. **Phase 3, shop + tool:** package identity fields, `card_marker` rule, duplicate validation, capability gate, item fields in jobs; tool applies `need` / `deny` / `scan` and the in-order duplicate rule. Shop migration: none for fields (stored in `tool_meta` JSON).
4. **Phase 4, shop + tool:** catalogue results in `sync`, shop table `farm_catalog_results` (migration + `schema.sql` + «Cập nhật DB»), admin display, 2+ dispatch gate.
- **Rollback:** each phase is behind data the admin controls. Clearing `need` / `deny` / `scan` returns a package to today's behaviour; the dispatch gate ignores results once the table is emptied; the shadow phase can be turned back to the old matcher alone by a tool release.

## Decisions from the owner (2026-12-18)

1. A package found **0** times (or never checked) in the latest catalogue check for a currency is **only warned about**, not blocked. Packages found 2+ times are never dispatched (D6).
2. `scan: all` is allowed and is enabled **per package** by the admin (extra ~1.5 minutes per item on the customer's session).
3. Implement **all four phases** now.
4. Who runs the catalogue check and how often: not decided; the admin page shows the age of the latest check per currency so it can be judged.

## Implementation notes (2026-12-18, after the first verification)

- **Cut cards.** A card is cut when a line touches the screen edge, or (right-most column) when the text width of a full card measured on the
  other columns would run past the right edge. When the old matcher points into a cut card, the screen counts as "not yet seen" and the search
  goes on; a search that ends having seen the package only in cut cards is a doubt (tool error), never "not found".
- **Marker not readable.** When the old matcher finds "anchor + price" but no grouped card contains that point (marker text wrong for the store,
  or misread on that card), the result is a doubt — never "not found" and so never "already bought".
- **Swipe failures** during any package search (normal search, full scan, scroll back) are doubts.
- **Two cards while scrolling.** One search keeps a CardBook of every screen it looks at; two matches that the book cannot prove to be the same
  card (different text, or identical text with different neighbours) stop the item. Two identical cards on the same screen are always two.
- **Screens compared by cards.** End-of-list detection compares the grouped cards (fingerprints exclude countdown lines such as
  "27 day(s) 11 hr(s)"), and requires two unchanged swipes in a row.
- **Identity cannot be switched off silently.** Before logging in, an order with an identity-v2 item is refused (tool configuration error) when
  the pool has no `card_marker` rule, when the purchase step does not search by card (no price text and no scroll), or when `scan: all` is set
  and the step does not scroll. `{{ package.ocr_text }}` with spaces is recognised everywhere.
- **Card band and cut rule (second verification).** The band is −0.18 / +0.22 of the screen height (measured on the real store: furthest card
  lines at −119 / +139 px, nearest foreign lines at −153 / +184 px on 750 px), so a line read a few pixels off never moves in or out of a card
  (tested with ±3 px). The right-most column is cut when its slot (column pitch) or the text width of a full card runs past the right edge;
  a marker touching the edge still forms a (cut) card. The real eFootball list snaps to pages (columns at 120 / 708 px), so cards are never cut
  at rest; a stress test over every scroll offset (734 / 450 px swipes, both search modes, once-only check) finds the right card every time.
- **Normal search end of list.** Like the full scan, the normal search needs two unchanged swipes in a row to accept a list end, and a search
  that runs out of swipes before reaching both ends is reported as "not searched completely" (a tool error), not "not found". This applies to
  pools without a marker too (one extra swipe at each end; never a false "already bought").
- **Catalogue results** are acknowledged per entry by the shop (`catalog_ack`); entries the shop failed to store are sent again.
- **Shop gate (second verification).** Besides packages with need / deny / scan, every package that shares anchor + price (a pool currency or
  the default price text) with another active package needs `ident2` and the marker — an old tool would tap the first match, which may be the
  sibling. A held job with such items is not handed back to a claim without `ident2`. A "2+" catalogue result keeps blocking until a newer
  check, even after the package is edited. Results are stored per (device, game, currency); resent / older results never override newer ones.
- **First real run (2026-12-18, laptop iPhone 8, ¥ store).** The list snaps to pages of two columns, but the snap takes longer than the normal
  0.9 s settle: the first run looked while the list was still sliding, every right column was cut, and 3 packages came out as "not found".
  Full-list scans now settle up to 3 s and look again while cut cards keep changing; in the purchase phase (fixed sleep, stillness unknown)
  they need the same cards on two consecutive looks (`stepexec._look_cards`). The normal search looks again before swiping on when the package
  card was seen cut. The same card seen twice with one OCR-misread line («190» read as «0») counted as two cards; fingerprints now count as
  similar when they differ by at most one line and share at least three (`cards.same_fp`). After the fix: 15 cards, every ¥ package exactly
  1, twice in a row; the result reached the shop.
- **Merging sightings needs proof (third and fourth verification).** Similar fingerprints are not enough — two cards of the same package are
  similar too. `cards.same_fp` only accepts the same number of lines with at most ONE misread line (a line added or missing, such as the
  «Remaining: 1» of a once-only sale card, means a different card). `CardBook` links a sighting only to cards of the immediately previous
  recorded screen, and only when, on at least one side (previous / next card on the screen), both sightings know a neighbour, the
  neighbours are similar and no known side contradicts. On a paged list a card seen once at the end of a page and once at the start of
  another has no comparable side, so it counts as two (a false "2+" at worst). The catalogue matches a package against every sighting of a
  card, not only the first.
- **Looking at a list that is still sliding.** After every swipe of a package search, `stable_look` repeats the look until the cards are
  unchanged (or `settle_still` saw the screen stop and no card is cut), at most 4 looks; only the final look is recorded in the card book and
  only its doubt counts. In the purchase phase the settle is a fixed sleep and cannot tell, so two identical looks are required (about 2–2.5×
  more OCR per swipe than before). Without a marker it stays a single look.
- **Known limit (accepted, found by the fourth verification).** Two different cards that look alike (same lines, or one line changed) sitting
  side by side, in the same order, on two consecutive screens can still be merged by text alone: text cannot tell "the list moved one column"
  (the end page really overlaps one column) from "a repeated column". Today's ¥ store does not have such a pair (coin cards differ in two or
  more lines, sale cards carry «Remaining: 1»), and `scan: all` is enabled for no package. Before enabling `scan: all` for a package, or if a
  store ever gets such a repeated column, position evidence must be added (row y and the measured column shift) — the catalogue check is the
  place where it would show first.
- **Known limit (accepted).** With `qty > 1` and `scan: first`, later purchases of the same item search again from the current list position;
  an unconfigured identical card elsewhere in the list is caught by the catalogue check (2+ blocks the package for that currency) and by the
  same-screen / while-scrolling refusals, not by pinning the first card (a "Remaining: N" line changing after each purchase would make pinning
  refuse legitimate repeats).
- **Catalogue check matching** uses "price below the anchor" and the plain package text, like the shop's package fields; a script whose purchase
  step uses another direction is not reflected in the catalogue counts.
