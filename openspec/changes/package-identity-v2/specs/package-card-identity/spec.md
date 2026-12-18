## ADDED Requirements

### Requirement: Lines are grouped into cards once per screenshot
The tool SHALL group the OCR lines of a package-list screenshot into cards in one place, using the pool's card marker (a text that every card contains exactly once, e.g. `Paid:`). Every later decision about "the same card" (extra texts, the remaining-count text, counting matches) MUST use this grouping. A card whose lines touch the screen edge, or whose horizontal extent runs past the screen, MUST be flagged partial and MUST NOT be accepted as a match.

#### Scenario: Real eFootball store, seven screenshots
- **WHEN** the grouping runs on the OCR lines of the seven saved screenshots of the ¥ store (2026-12-17)
- **THEN** it yields the 15 known cards, each holding its own title (if any), coin amount, `Paid:` line, `Free:` line, price and `Remaining: 1` (if any), and no header or footer text

#### Scenario: Card cut by the right edge
- **WHEN** a card is only partly visible at the screen edge
- **THEN** the card is flagged partial and is never returned as the card of a package

#### Scenario: Pool without a card marker
- **WHEN** the pool defines no card marker
- **THEN** grouping is unavailable, packages that declare `need`, `deny` or `scan: all` are reported as not sellable by the tool before any order is taken, and packages without those fields keep today's behaviour

### Requirement: A package is exactly one card
The tool SHALL treat a card as the package's card only when all of these hold: a line equal to the package anchor text; a line equal to the package price for the device's currency below it in the same card with no other line of the anchor's kind in between; every `need` text present in the card; no `deny` text present in the card. The tool MUST tap only when exactly one non-partial card on the screen satisfies this, and MUST NOT guess between several.

#### Scenario: Package without extra texts
- **WHEN** a package declares only anchor and price and exactly one card on screen has both
- **THEN** that card is selected, exactly as before this change

#### Scenario: Two cards share anchor and price, extra text separates them
- **WHEN** two visible cards have the same anchor and price and the package declares a `need` text that only one of them contains
- **THEN** the card containing the text is selected

#### Scenario: Two cards share anchor and price, nothing separates them
- **WHEN** two visible cards satisfy every declared text
- **THEN** no card is selected and the purchase of that item is refused without any tap

#### Scenario: Package keyed by a title instead of a coin amount
- **WHEN** the anchor is a title line (e.g. `Starter Set: Luis Suárez`) and the price is below it in the same card
- **THEN** the card is selected, including when the OCR reads the accents differently

### Requirement: Extra texts match whole words only
`need` and `deny` texts SHALL match a run of whole words inside one line of the card, compared on normalised text that keeps word boundaries; a text MUST NOT match as a substring of a longer word or number. Thousands separators inside a number MUST NOT split it.

#### Scenario: Shorter number inside a longer one
- **WHEN** a package needs `Free: 3` and a card shows `Free: 323`
- **THEN** the card does not satisfy the text

#### Scenario: Word inside a title
- **WHEN** a package needs `Suarez` and the card title reads `Starter Set: Luis Suärez`
- **THEN** the card satisfies the text

### Requirement: Once-only packages are checked on the grouped card
For a package limited to one purchase, the tool SHALL require the pool's remaining-count text (default `Remaining: 1`) inside the same grouped card before buying. During the first rollout phase the previous ownership check and the grouped-card check MUST both say "left" for the purchase to proceed; a disagreement MUST stop the item as a tool error (never reported to the shop as "already bought"), with the screenshot saved for review.

#### Scenario: Six once-only cards of the real store
- **WHEN** the check runs for Sale 190, Sale 800, Sale 1,500 and the three Starter Sets on the saved screenshots
- **THEN** each is reported as still purchasable

#### Scenario: The two checks disagree
- **WHEN** the previous check says "left" and the grouped card has no remaining-count text (or the reverse)
- **THEN** the item stops as a tool error, nothing is tapped, the screenshot is saved, and the order is not marked as already bought

#### Scenario: Regular card next to a once-only card
- **WHEN** the check runs for a regular package whose neighbour card shows `Remaining: 1`
- **THEN** the regular card is not reported as having the remaining-count text

### Requirement: Duplicates seen during an order stop the purchase
The tool SHALL remember the distinct cards that satisfied a package while it scrolled during an order. If two distinct cards satisfied the same package, on one screen or on different screens, the tool MUST refuse that item without tapping and report it as ambiguous.

#### Scenario: Second matching card found on a later screen
- **WHEN** a matching card was seen on one screen and a different matching card appears after a swipe
- **THEN** the item is refused as ambiguous and nothing is tapped

#### Scenario: Same card seen twice while scrolling
- **WHEN** the same card is visible on two consecutive screens
- **THEN** it counts as one card

### Requirement: Whole-list scan for packages that ask for it
For a package with `scan: all`, the tool SHALL scan the entire package list, count the distinct cards satisfying the package, and proceed only when the count is exactly one; it MUST then return to that card and confirm it is the scanned card before tapping.

#### Scenario: Exactly one card in the whole list
- **WHEN** the scan finds one distinct matching card
- **THEN** the tool scrolls back to it, re-checks it, and continues with the purchase steps

#### Scenario: Two cards in the whole list
- **WHEN** the scan finds two distinct matching cards on different screens
- **THEN** the item is refused as ambiguous, nothing is tapped, and the order goes to manual handling

#### Scenario: List ended early
- **WHEN** a swipe fails or the end of the list cannot be established
- **THEN** the scan is inconclusive and the item is refused without tapping

### Requirement: Identity comes from the job item, not from script fields
The tool SHALL apply `need`, `deny` and `scan` from the job item to the purchase step that taps the package text, without requiring any new field in the script steps. Existing scripts, saved groups and default groups MUST keep working unchanged.

#### Scenario: Existing purchase step
- **WHEN** a script written before this change (tap the package text with the price below, swipe left if not visible) runs an order whose item declares `need`
- **THEN** the `need` text is enforced on the tapped card

### Requirement: The tool announces the capability
The tool SHALL send the capability `ident2` in every `sync` and `claim` request once it enforces identity v2.

#### Scenario: Claim from an updated tool
- **WHEN** an updated tool claims an order
- **THEN** the request carries `ident2`
