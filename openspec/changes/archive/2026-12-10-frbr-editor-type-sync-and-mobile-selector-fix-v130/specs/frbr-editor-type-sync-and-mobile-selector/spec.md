# FRBR Editor Type Sync and Mobile Selector Fix Specification

## Purpose

Ensure the Admin FRBR hierarchy editor preserves and persists accurate `Expression` media categories and `Manifestation` `format_type` values without defaulting to the first list option, leaking stale metadata format fields, or dismissing selectors unpredictably on mobile touch screens.

## ADDED Requirements

### Requirement: Canonical Expression Category and Legacy Value Preservation

`ExpressionEditor` MUST derive its selectable type options from canonical `MEDIA_CATEGORIES` / `MEDIA_HIERARCHY` definitions in `frontend/types/taxonomy.ts` while retaining explicit compatibility options for legacy stored values (`audio`, `video`, `sound`, `image`, `software`, `object`, `other`) so non-book Expressions never render or submit the wrong default option.

#### Scenario: Editing a Music or Movie Expression displays exact persisted type

- **GIVEN** a `Manifestation` belongs to an `Expression` whose `type` in the database is `"music"` or `"movie"`
- **WHEN** an administrator opens `FrbrEditor` and views the `Expression` tab
- **THEN** the `Expression` type selector MUST display `"Music"` or `"Movie"` matching the stored value rather than falling back to `"Text (Book/Comic/Manga/Magazine)"`, and saving unrelated fields MUST preserve `"music"` or `"movie"`

#### Scenario: Editing a legacy Expression type does not overwrite it to Text

- **GIVEN** an older `Expression` record has a legacy `type` such as `"audio"` or `"video"`
- **WHEN** `ExpressionEditor` mounts
- **THEN** a labeled compatibility option for that legacy value MUST be present and selected so accidental truncation to the first `<option>` never occurs

### Requirement: Canonical Manifestation Format Serialization and Metadata Sync

`GET /api/admin/frbr/tree/manifestation/<manif_id>`, FRBR type update endpoints, and `ManifestationEditor` MUST serialize and consume `format_type` as the primary format source while keeping `meta` clean of contradictory `"format"` / `"Format"` keys and resyncing UI state after saves or tree node changes.

#### Scenario: Switching Manifestation format clears stale Format metadata

- **GIVEN** `Manifestation #1946` has `format_type = "cd"` or legacy `meta = {"Format": "cd"}`
- **WHEN** an administrator changes the `Manifestation` format to `"blu_ray"` and saves
- **THEN** the backend response and updated FRBR tree MUST return `format_type: "blu_ray"` with no stale `"format"` or `"Format"` entries left in `meta`, and `ManifestationEditor` Dynamic Metadata MUST NOT render `Format: cd`

#### Scenario: Form state resynchronizes when tree prop updates

- **GIVEN** the administrator saves changes to the `Manifestation` or navigates to a different node in `FrbrEditor`
- **WHEN** the refreshed `tree` payload arrives from `GET /api/admin/frbr/tree/manifestation/<id>`
- **THEN** `ManifestationEditor` and `ExpressionEditor` MUST resynchronize local field state (`format`, `metaFields`, `type`, identifiers) to match the newly loaded server state

### Requirement: Touch-Safe Grouped Format Picker and Coherent Entity Level Navigation

The `Manifestation` format selector and `FrbrEditor` navigation MUST remain scrollable, selectable, and visually coherent on mobile touch viewports without mid-scroll popup dismissal or redundant conflicting selectors.

#### Scenario: Scrolling grouped Manifestation formats on mobile viewport

- **GIVEN** an administrator opens `FrbrEditor` on a mobile touch viewport (`390x844`) and edits the `Manifestation` format
- **WHEN** the user opens and scrolls down through `MEDIA_HIERARCHY` groups (e.g., from `Text` down to `Movie -> Blu-ray`)
- **THEN** the picker uses a touch-reliable grouped native `<select>` (`<optgroup>`) or scroll-safe control that lets the user reach and select `"blu_ray"` without collapsing mid-gesture or snapping back to `"book"`

#### Scenario: Entity switching between FRBR levels without redundant selector jump

- **GIVEN** the user is inside `FrbrEditor` on desktop or mobile
- **WHEN** the user selects `Work`, `Expression`, `Manifestation`, or `Item` via the FRBR tree / editor navigation
- **THEN** active editor pane state MUST stay synchronized with the selected entity level without a duplicate header dropdown closing or contradicting the tree focus
