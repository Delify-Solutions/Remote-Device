## ADDED Requirements

### Requirement: Read-only scan of the whole package list
The tool SHALL offer a catalogue check that scans the entire package list currently open on a device and builds the list of distinct cards. The check MUST NOT tap any card, MUST NOT enter the purchase flow, and MUST be refused on a device that is running or holding an order.

#### Scenario: Device at the package list
- **WHEN** the operator starts the check on an idle device showing the package list
- **THEN** the tool swipes from one end of the list to the other, taps nothing, and ends with the list of distinct cards

#### Scenario: Device not at a package list
- **WHEN** no card can be grouped on the first screen
- **THEN** the check stops with "not at the package list" and reports nothing to the shop

#### Scenario: Device busy with an order
- **WHEN** the device is running or holding an order
- **THEN** the check is refused

### Requirement: Screens are stitched into distinct cards
The check SHALL count a card once however many screens show it, by comparing each sighting with its left and right neighbours; partial cards act as unknown neighbours. Two sightings that cannot be proven to be the same card MUST be counted as two cards.

#### Scenario: Real store
- **WHEN** the stitching runs on the seven saved screenshots of the ¥ store
- **THEN** it yields exactly 15 distinct cards

#### Scenario: Two identical cards on different screens
- **WHEN** two cards with identical text sit between different neighbours
- **THEN** they are counted as two cards

### Requirement: Per-package match report
For the pool and the device's wallet currency, the check SHALL report for every configured package the number of distinct cards that satisfy it (0, 1, or 2+), and SHALL list the cards that satisfy no package together with their text.

#### Scenario: All packages unique
- **WHEN** every configured package satisfies exactly one card
- **THEN** every package is reported with count 1

#### Scenario: Package configured with a wrong text
- **WHEN** a package satisfies no card
- **THEN** it is reported with count 0 and the unclaimed cards are listed so the operator can see what the store shows

#### Scenario: Two cards for one package
- **WHEN** a package satisfies two distinct cards
- **THEN** it is reported with count 2+

#### Scenario: Device without a wallet currency
- **WHEN** the device has no wallet and therefore no currency
- **THEN** the check asks for the currency to use instead of guessing

### Requirement: Results reach the shop
The tool SHALL send the latest catalogue result per device (pool, currency, time, per-package counts, number of cards) to the shop in its next `sync`, and SHALL keep showing the last result locally.

#### Scenario: Check finished
- **WHEN** a check completes
- **THEN** the next sync carries the result and the shop can show it

#### Scenario: Shop not reachable
- **WHEN** the sync fails
- **THEN** the result is kept and sent with a later sync

### Requirement: Usable by the operator and by the AI bridge
The check SHALL be available from the app and from the command line / MCP bridge, and its result MUST be readable without opening logs.

#### Scenario: Operator runs the check
- **WHEN** the operator presses the catalogue check for a device
- **THEN** a table shows each package with its count and the text of the matched card
