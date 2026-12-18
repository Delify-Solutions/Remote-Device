## 1. Fixtures and card grouping (tool, phase 1)

- [x] 1.1 Export the OCR lines (text, x, y, w, h) of the seven screenshots in `shots/efootball-shop-jpy-20261217/` to JSON fixtures under `app/tests/fixtures/efootball-shop-jpy/`, removing any line that could identify an account; add a small script to regenerate them
- [x] 1.2 Add `stepexec.group_cards(lines, size, marker_alts, band)` returning cards with lines, bounding box, partial flag and a text fingerprint (normalised words, thousands separators joined)
- [x] 1.3 Add word-bounded matching `card_has(card, text)` (run of whole words inside one line, accent-insensitive, `|` alternatives)
- [x] 1.4 Tests on the fixtures: 15 distinct cards after stitching, no header/footer text in any card, partial cards flagged, `Free: 3` not matching `Free: 323`, `Suarez` matching `Suärez` ← (verify: grouping is the only place card membership is computed; every assertion fails when the band or marker is changed)

## 2. Shadow selection and once-only check (tool, phase 1)

- [x] 2.1 Add `pick_package_card(lines, size, item, marker)` that returns the single grouped card satisfying anchor + price (+ need / deny when present), or none with a reason (0 / 2+ / partial / no marker)
- [x] 2.2 In `_find_card` for package steps, compute both the existing `pick_card` result and `pick_package_card`; tap only when both point at the same line; log disagreements with the screenshot path
- [x] 2.3 Move the once-only check to the grouped card; during phase 1 require both the old `once_left_in_card` and the grouped check to say "left"
- [x] 2.4 Tests: all 15 real packages select exactly one card; the six once-only cards are "left", the nine regular ones are not; title-anchored Starter Set selects; wrong `need` refuses; disagreement path refuses without tapping (fake navigator records no tap) ← (verify: no path taps when old and new disagree; packages without new fields behave exactly as before — run test_wallets, test_api_mode, test_ui_steps)

## 3. Catalogue check (tool, phase 2)

- [x] 3.1 Add `catalog.scan(nav)` that swipes from one end of the list to the other, groups and stitches cards, and stops with "not at the package list" when the first screen has no card; refuse when the device is running or holding a job
- [x] 3.2 Add `catalog.match(cards, pool, currency)` returning per-package counts (0 / 1 / 2+) and unclaimed cards; ask for a currency when the device has no wallet
- [x] 3.3 App action «Kiểm tra danh mục» on the device page with a result table; MCP tool and `farm` command for the same action; keep the last result per device in `app/data/`
- [x] 3.4 Tests: stitching counts repeated sightings once and unprovable duplicates twice; no tap is ever sent during a scan (fake navigator); match report on the fixtures gives 1 for all 15 configured packages and lists nothing unclaimed ← (verify: the scan cannot enter the purchase flow or tap a card; result survives an app restart)

## 4. Shop identity fields and capability gate (shop + tool, phase 3)

- [x] 4.1 Shop: extend `FarmTool::packageMeta` / `packageFromInput` with `need` (≤ 3), `deny` (≤ 3), `scan` (`first` | `all`); package form fields with Vietnamese help; pool view and job items carry them
- [x] 4.2 Shop: pool rule `card_marker`; `problems()` lists identity-v2 packages when the marker is missing
- [x] 4.3 Shop: refuse saving a package whose anchor, need/deny sets and price text in a shared currency equal another active package of the same game
- [x] 4.4 Shop: read `caps` from `sync` / `claim`; never dispatch an order with an identity-v2 item to a claim without `ident2`
- [x] 4.5 Tool: send `caps: ["ident2"]`; apply `need` / `deny` / `scan` and the pool marker from the job item to the package step; keep distinct matching cards seen while scrolling and refuse on two; implement `scan: all` (scan, require one, scroll back, re-check fingerprint and neighbours before tapping)
- [x] 4.6 Tests (shop): field validation, duplicate refusal, old-tool claim gets no job, updated-tool claim gets the item fields; tests (tool): duplicate on a later screen refuses, same card on two screens counts once, `scan: all` with two cards refuses, inconclusive scan refuses ← (verify: an old tool can never receive an identity-v2 item; every refusal path sends no tap; PHP suite, schema check and PHPStan pass)

## 5. Catalogue results in the shop (shop + tool, phase 4)

- [x] 5.1 Shop migration + `schema.sql`: table `farm_catalog_results` (device, pool, currency, checked_at, cards, per-package counts JSON); «Cập nhật DB» note
- [x] 5.2 Shop: accept `catalog` in `sync` (validate, ignore unknown codes), keep the latest per device and pool
- [x] 5.3 Shop: tool admin page shows per pool and currency each package's latest count, device and time; "not checked" shown explicitly
- [x] 5.4 Shop: do not dispatch a package reported 2+ in the latest result for the wallet currency; 0 / not checked only warn (unless the owner decides otherwise in Open Question 1)
- [x] 5.5 Tool: send the latest result with the next `sync`, retry on failure
- [x] 5.6 Tests: result stored and shown; 2+ blocks dispatch for that currency only; newer result with 1 unblocks; unknown codes ignored ← (verify: end-to-end on the dev stack — tool check → sync → admin page → claim blocked for 2+, released after a clean check)

## 6. Documentation and rollout

- [x] 6.1 `docs/FARM-TOOL.md` (shop) and `HANDOFF.md` (tool): identity fields, marker rule, catalogue check, capability gate, operator routine
- [x] 6.2 Configure the eFootball pool: `card_marker = Paid:`; run the catalogue check on the laptop iPhone for ¥; review the report with the owner before enabling any identity-v2 package
- [ ] 6.3 After phase 1 has run on real orders with no unexplained disagreement, open a follow-up change to remove the old selection path ← (verify: disagreement log reviewed and empty or explained before the old path is removed)
