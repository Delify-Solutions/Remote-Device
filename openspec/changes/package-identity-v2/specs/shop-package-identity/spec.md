## ADDED Requirements

### Requirement: Package identity fields
The shop SHALL let an admin declare, per package linked to the farm tool: up to three `need` texts, up to three `deny` texts, and a `scan` mode (`first` or `all`), in addition to the existing anchor text, per-currency price texts and purchase limit. A package with any `need`, any `deny`, or `scan: all` is an identity-v2 package. Empty fields MUST leave the package behaving exactly as before.

#### Scenario: Saving a package with extra texts
- **WHEN** an admin saves a package with `need` = `Suarez`
- **THEN** the pool view returned to the tool carries that text for the package

#### Scenario: Package saved before this change
- **WHEN** a package has no `need`, `deny` or `scan`
- **THEN** the pool view and every job built from it are unchanged

### Requirement: Card marker is a pool rule
The shop SHALL accept a pool rule that names the card marker text and SHALL send it to the tool with the pool. A game that has identity-v2 packages but no card marker MUST be listed among the game's configuration problems.

#### Scenario: Marker missing
- **WHEN** a game has an identity-v2 package and no card marker rule
- **THEN** the tool admin page lists the problem and names the packages

### Requirement: Identical identities are rejected
The shop SHALL refuse to save a package when another active package of the same game has the same anchor text, the same `need` and `deny` sets, and the same price text in at least one shared currency.

#### Scenario: Same coin amount and price, no extra text
- **WHEN** an admin saves a second package with the same anchor and the same ¥ price text and no extra text
- **THEN** the save is refused with a message naming the other package

#### Scenario: Same coin amount and price, different extra text
- **WHEN** the second package declares a `need` text the first does not
- **THEN** the save succeeds

### Requirement: Identity-v2 packages go only to capable tools
The shop SHALL dispatch an order containing an identity-v2 package only to a claim that announces the capability `ident2`. A claim without it MUST leave the order in the queue for another device or for manual handling, with no job created for that device.

#### Scenario: Old tool claims
- **WHEN** a tool without `ident2` claims and the only waiting order contains an identity-v2 package
- **THEN** no job is returned and the order stays waiting

#### Scenario: Updated tool claims
- **WHEN** a tool with `ident2` claims the same order
- **THEN** the job is dispatched and each item carries its `need`, `deny` and `scan`

### Requirement: Catalogue results are stored and shown
The shop SHALL store the latest catalogue result per device and pool sent by the tool and SHALL show, per pool and currency, each package's latest count with the device and time of the check. A package never checked for a currency MUST be shown as "not checked".

#### Scenario: Result received
- **WHEN** a sync carries a catalogue result
- **THEN** the tool admin page shows the counts for that pool and currency

#### Scenario: Unknown package code in a result
- **WHEN** a result mentions a code the game no longer has
- **THEN** that entry is ignored and the rest is stored

### Requirement: Ambiguous packages are not dispatched
The shop SHALL NOT dispatch a package to a device when the latest catalogue result for that device's currency reports two or more cards for it. A count of zero or "not checked" MUST be shown as a warning and MUST NOT block dispatch.

#### Scenario: Package reported as 2+
- **WHEN** the latest result for the wallet currency reports 2+ for a package in a waiting order
- **THEN** the order is not dispatched to that device and stays waiting for manual handling

#### Scenario: Package reported as 0
- **WHEN** the latest result reports 0 for a package
- **THEN** the admin page shows a warning and dispatch is unchanged

#### Scenario: Newer result clears the block
- **WHEN** a later check for the same currency reports exactly 1
- **THEN** the package is dispatched again
