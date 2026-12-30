# Changelog

All notable changes to the Melitta Barista Smart & Nivona HA Integration.

## [0.102.3b1] — 2026-12-30

- First beta with the `save_recipe` action for shared Melitta standard recipes (#106). Check the model, current BLE session and readiness before sending a single write. Verify the complete recipe and return the previous values for undo.
- Apply the measured 25 ml minimum to active ingredients on a confirmed Barista TS Smart (#107). Keep smaller stored amounts when editing other fields and preserve 5 ml action inputs for existing automations.
- Thanks to @PPP01 for both contributions and the Barista TS Smart measurements.

## [0.102.2] — 2026-12-30

- Require a matching machine type for model-specific portion limits and standard recipe writes. Wait for a fresh status after a machine action and stop recipe read retries on a connection change.
- Report an unverified write when the connection drops before readback.

## [0.102.1] — 2026-12-30

- Show the measured 25 ml minimum per active component for Barista TS Smart. Preserve smaller stored amounts when editing other fields and keep existing service calls compatible. Thanks to @PPP01 for the measurements and #107.

## [0.102.0] — 2026-12-30

- Add `save_recipe` to edit standard recipes on compatible Melitta machines. The action changes only the requested fields, checks readiness before sending, compares the full result and returns the previous values for undo. Thanks to @PPP01 for #106.

## [0.101.0] — 2026-12-30

- Keep MyCoffee slot buttons and custom names across startup and reload. Remove only retired per-recipe buttons for the current machine.
- Recognize an ESPHome node address and its Bluetooth radio when Home Assistant explicitly links the two. Keep the existing bond until a successful connection confirms the radio.
- Surface bean prompts in Action Required and the panel. Report an empty hopper before a Flying Picture transfer and log explicit start refusals separately from timeouts. Numbered hopper notices do not disable hot water.
- Restore manual Easy Clean prompts after a failed or interrupted confirmation or when the acknowledgement window expires, even without another status frame.
- Report `auto_confirming` on the state sensor while Home Assistant answers an Easy Clean prompt itself, so clients need not ask the user to confirm it.

## [0.100.1] — 2026-12-28

- Register the sidebar panel once when multiple coffee machines start together. Keep the static route across entry reloads and retries, and open a single shared Sommelier database connection.

## [0.100.0] — 2026-12-28

- Share up to eight favorites per machine through Home Assistant. Melitta supports factory and DirectKey drinks. Nivona supports catalog drinks and enabled MyCoffee slots. Validate the current model, recipe identity and slot state before a start. Catalog favorites use the same local overrides as the brew button.
- Supply stable keys for individual counters, care readings and MyCoffee slots, including renamed entities. Distinguish a coffee-only total from the total number of beverages.
- Draw milk drinks, Americanos and chilled drinks using their own visual defaults. These defaults never change a drink.
- Include the Bluetooth recovery, single-attempt starts, model-specific status fixes and experimental Nivona display uploads described in the beta entries below.

## [0.100.0b2] — 2026-12-28

### Added

- Favorites: each Melitta machine keeps one ordered list of up to 8 favorite drinks (DirectKey recipe of any profile or a machine recipe), shared by every dashboard user and stored with a snapshot of the recipe values. New websocket commands `melitta_barista/favorites/subscribe`, `list`, `add`, `remove`, `reorder` and `refresh_snapshot` manage the list; subscribers receive the current list and every change. The UI contract reports the new capability `supports_favorites` (`true` for a recognized Barista T or TS, `false` otherwise); without it every favorites command answers `unsupported`, or the temporary `client_not_ready` until the machine has reported its model after a restart. Reading the list needs read access to the machine's entities, editing and brewing need control access; administrator rights are not required. See the Favorites section of `docs/UI_CONTRACT.md`.
- Websocket command `melitta_barista/favorites/brew` brews a favorite from its stored source. `brew_directkey` takes an optional `profile` so a favorite can brew another profile's DirectKey recipe without switching the active profile. Each favorite reports `available`; one whose source no longer exists on the machine is not brewed (`source_unavailable`). Open subscriptions learn about a changed machine model without a list edit.
- Websocket command `melitta_barista/favorites/label` sets a custom name and second line (caption) per favorite. Both are optional keys that exist only while set; an empty caption hides the second line. Texts are trimmed and limited to 40 characters (`invalid_label`). An edit based on an outdated list is rejected (`stale_revision`).
- Profile select attribute `directkey_blends`: the bean selection per profile slot and DirectKey category, so that a card can notice a hopper-only change. `directkey_recipes` is unchanged.

### Fixed

- Publish the latest recipe read during brew preparation to the same cache used by the card and favorites. Factory recipe entries include the slot ID for matching across display names.
- Wait for in-flight favorites writes before removing an entry. Report an unconfirmed start without suggesting that a missing acknowledgement rules out brewing.

## [0.100.0b1] — 2026-12-28

- Add experimental Flying Picture uploads for selected Nivona displays. Administrators can crop and send a picture from the panel or select a local media file in a Home Assistant automation. Track progress, cancel between blocks and distinguish delivery from display activation (#99).
- Release the previous Bluetooth client after a link loss and recover fragmented reads from duplicated notifications on reconnect (#101).
- Send each HE machine action only once. If the acknowledgement is lost, the integration no longer repeats a drink, maintenance start or administrative command (#95).
- Ignore a saved Bluetooth adapter ID that matches the machine itself. Resolve ambiguous cached devices by scanner identity and protect the bond owner against advertisements received during connection (#96).
- Show NICR 660 and 960 brew unit cleaning and NICR 795 filter rinse without claiming successful completion. Keep the 795 filter flag neutral and preserve existing entity IDs and readings (#59, #97).
- Decode NICR 960 startup, rinsing, shutdown and cancellation of a drink. Preserve the existing timer codes (#72).
- Disable cancellation on observation-only Nivona models and during passive maintenance. Distinguish the brew unit rinse from a milk system rinse in all 29 panel languages (#90).

## [0.99.0] — 2026-12-24

- Recognize Melitta Easy Clean confirmations and expose them through the prompt sensor, events and announcements. Localize the prompt and the milk system rinse description in all 29 languages (#98).
- Add a separate, default-off Melitta option to confirm up to two Easy Clean prompts after a Home Assistant start. Check the current prompt, permission, deadline and connection immediately before transmission. Stop on cancellation, a different prompt, a lost acknowledgement or a connection change.
- Show retained readings, timestamps and maintenance reminders for supported machines (#89). Improve NIVO 8xxx status decoding (#90) and reduce startup delays on NICR 795 firmware 0253C021B15 (#59).
- Include the BLE frame monitor, validated command editor and YAML status profiles from the 0.99 betas. See the [debugging guide](docs/DEBUGGING.md) before enabling write access.

## [0.99.0b5] — 2026-12-17 (beta)

- Add a [debugging guide](https://github.com/dzerik/melitta-barista-ha/blob/v0.99.0b5/docs/DEBUGGING.md) for Nivona and Melitta testers covering passive captures, status comparisons and sharing a small, reviewed report.
- Hide observed commands or individual replies while keeping their counts in the BLE monitor and recent frame journal. Group verified Melitta recipe fragments and display the stored drink and portions.
- Share a validated YAML catalog across the BLE protocol, machine settings, statistics and debugger. Resolve Melitta Auto Off codes with the active firmware and honor Nivona register exclusions in the trace.
- Edit HR and HW requests as form fields or application-layer hex in the BLE debugger. Inspect the byte ranges, load a captured request and verify the server preview before a confirmed write.
- Add a Debug tools tab with schema-based YAML completion, a separate BLE debugger and a live, filterable frame journal. Expand an HX code sequence to inspect each position for Melitta or Nivona.
- Let Melitta administrators try the YAML editor with a recorded NIVO 8112 cycle in Debug tools. The demo runs without saving edits or contacting the machine.
- Show decoded status, known register values and acknowledgements next to raw BLE notifications in Debug tools for Melitta and Nivona.
- Move Nivona model bindings and incoming status maps into a bundled YAML catalog. Administrators can validate a local display profile, compare it against recent or imported HX frames, export a report and restore defaults. Local edits leave BLE commands and automatic confirmations unchanged.

## [0.99.0b3] — 2026-12-17 (beta)

- Show brewing, grinding, extraction, brewing unit rinsing and busy states on NIVO 8101, 8103, 8107, 8111, 8112, 8113, 8115, 8117 and 8141. Status-only models receive no command capabilities. Decode the abort message according to the machine's board (#90).

## [0.99.0b2] — 2026-12-16 (beta)

- Recognize the observed idle status on NIVO 8112 as Ready. Other status codes remain available as raw diagnostic values (#90).

## [0.99.0b1] — 2026-12-16 (beta)

- Group confirmed readings by statistics, maintenance, MyCoffee, settings and device information in the Status panel. Each reading shows its observation time.

- System → Maintenance lists supported care actions for the selected machine and asks for confirmation before starting them. The Status and Maintenance views show care reminders reported by the machine.

- The System → Status panel displays confirmed readings for the selected machine, including at startup without BLE. Compatible Lovelace cards can display the same values (#89).

- Preserve last known cup counters, care readings and warnings, machine settings, device identity and MyCoffee slot data across disconnects and Home Assistant restarts. Entities report observation times. Supported setting changes still require a connected machine. Live process and prompt entities follow connection availability (#89).

## [0.98.1b2] — 2026-12-16 (beta)

- On NICR 795 firmware `0253C021B15`, skip six rejected setting reads. This removes seven five-second waits during reconnect when both Home Assistant clock readers are active (#59).

## [0.98.1b1] — 2026-12-15 (beta)

- On NICR 795 firmware `0253C021B15`, skip two rejected startup reads (HI and HR 6) and filter-rinse counter 218. BLE debug logs now identify outgoing reads and distinguish submission timeouts from response timeouts (#59).

## [0.98.0] — 2026-12-14

- On the identified NICR 795, the state and activity sensors now distinguish brewing unit cleaning, frother cleaning and descaling started on the machine. A complete observed two-phase cycle followed by Ready produces one maintenance-finished event. Intermediate pauses do not finish the cycle. No new remote maintenance commands are enabled (#59).
- On the NICR 795 with firmware `0253C021B15`, skip the rejected frother rinse counter (217) during statistics reads, so other counters can refresh without that timeout.
- On identified NICR 960 and 970 machines, read owner-programmed MyCoffee names when available and show them on the native slot buttons. Preserve slot identities and fall back to the slot number when a name cannot be read. The 960 also recognizes the owner-programmed flag reported by users (#70, #72).
- This stable release includes the opt-in BLE debugger and the separate NICR 778 frother rinse and filter diagnostics from the preceding betas (#80). The debugger is disabled by default; an administrator can enable it for an individual machine.

## [0.98.0b1] — 2026-12-05 (beta)

- Added an optional BLE debugger to the Diagnostics tab for Melitta and Nivona machines. An administrator enables it per machine under the integration’s options. The panel displays a persistent live-command warning.
- Inspect classified application traffic and decoded fields, build model-supported requests, and compare before/after snapshots with per-reading timestamps and source information. An unresolved NICR 778 care flag remains labelled as such.
- Live setting writes require a time-limited, single-use confirmation. The panel distinguishes an acknowledgement, verified read-back and an uncertain outcome. Imported traces and pasted hex are processed offline.


## [0.97.1b1] — 2026-12-05 (beta)

- On an identified NICR 778, expose the frother rinse request separately from cleaning and include the raw care flag at register 642 for comparison with the existing filter warning. Downloadable diagnostics include the published care sensor values and their HA state-change times (#80).

## [0.97.0] — 2026-12-05

### Melitta power timers (#79)

- Auto Off After and Energy Saving now offer the delays supported by Barista T Smart and TS Smart machines. Reading preset 4 for Auto Off After shows 8 hours. Choosing 1 hour writes preset 2. Energy Saving offers 3 min, 30 min, 1 h, 2 h and 4 h.
- On firmware builds from 21008, the last Auto Off After option is 16 h. Earlier builds offer Off. When the firmware version is unknown, the five unambiguous delays remain available.
- **Upgrade:** Update dashboards, scripts and automations that use `number.<machine>_auto_off_after` or `switch.<machine>_energy_saving` to the corresponding `select` entity. Use `select.select_option` with the exact option label, for example `1 h`. The migration carries over user-assigned names, labels and areas. The timers programmed on the machine are preserved.

### Other changes since 0.96.0

- Added Bluetooth diagnostics and quieter automatic reconnection after power-off, and Freestyle cup sizing for supported machines (#75, #60).
- Included the Nivona status, statistics, recipe and brew-profile fixes from the beta releases below, along with configured Melitta DirectKey drink names in brew events (#58, #59, #70, #72).

## [0.97.0b3] — 2026-12-02 (beta)

### Fixed

- A previously paired machine that stays visible but repeatedly times out before a BLE connection opens now uses slow background probes. Home Assistant keeps the bond and avoids automatic pairing repairs in this case. Recovery-limit messages identify local reconnects and ESPHome entry reloads (#75).

## [0.97.0b2] — 2026-12-01 (beta)

### Added

- Bluetooth diagnostics now show the last observed advertisement and scanner, the active connection and adapter, the bound adapter, and the time of the last complete HX machine status. The panel and downloadable diagnostics use existing observations without extra BLE requests (#70, #75).
- Open Freestyle in the panel's Recipes tab on supported machines. Start with a new composition or a DirectKey recipe, enter a cup size, and review the actual amounts before brewing. Active ingredients scale together up to the machine limits and round to their supported steps. The saved recipe, milk mode and hopper selection are preserved (#60).

### Fixed

- Show both ingredient layers in panel drink previews.

## [0.96.1b3] — 2026-11-30 (beta)

### Fixed

- Wait for a previously paired coffee machine to reappear when its proxy is quiet. Reading a cached BLE device no longer counts as a fresh advertisement. Initial pairing and recovery after authentication failures retain their recovery paths (#75).
- Show **Empty Trays** for message 3 on the NICR 660 (#58).
- Recognize the five individually programmed MyCoffee slots reported with flag 2 on the NICR 970 (#70).
- Recognize a completed NICR 795 frother rinse when observed progress crosses 921 per mille and the machine returns to READY, including READY with an empty-trays prompt. Display **Frother Rinse** and read the rinse counters first at the next clear READY (#59).
- Include the configured drink name in Melitta DirectKey brew events when the machine supplies a recognized recipe type (dzerik/melitta-barista-card#12).

## [0.96.1b2] — 2026-11-20 (beta)

### Added
- Expose a native Brew Aroma Profile select for NICR 960 coffee recipes, with independent Dynamic, Constant and Intense choices and local override reset (#72).

### Fixed
- Restore the confirmed tray-missing and fill-water prompts on the NICR 660 without expanding incomplete status maps for other families (#58).
- Recognize the Ef698 Americano bypass-water phase while preserving whole-drink progress (#72).
- Recognize locally started NICR 795 frother rinses, normalize their progress, retain raw diagnostic values, and report completion only after an observed uninterrupted rinse reaches its maximum and returns to clear READY (#59).
- Retain model-specific capabilities when an exact structured device model is available without a serial number (#70, #72).
- Seed the saved NICR 960 coffee profile when other temporary overrides are used without an explicit profile; abort preparation if that value cannot be read or validated.
- Explain an unconfirmed Nivona start in the logs without inventing a specific cause or resending the command (#59).

### Changed
- Refresh the integration brand icons and logos for light and dark themes, including high-resolution variants.

### Beta testing and limitations
- Nivona behavior remains model-dependent and needs hardware confirmation. Please report the model, firmware, integration version and relevant diagnostics/debug logs for regressions.
- The new NICR 960 aroma-profile control is a native HA entity; the existing card and PWA parameter catalogs are unchanged.
- Passive rinse detection does not enable any new maintenance start or power command. Unverified commands remain unavailable.

## [0.96.0] — 2026-11-16

### Added
- Choose warm milk or milk froth independently for either Melitta milk component in Freestyle, native controls and recipe editors (#60).
- Show configured DirectKey drink names while preserving the saved slot and profile used by brew and edit commands (#61).
- Expose Nivona Brew Two Cups and Reset Brew Overrides where the model supports them (#57).
- Give NIVO 9101 its own experimental model contract with separate recipes, settings, statistics and 16 MyCoffee slots.

### Fixed
- Preserve saved Melitta bean-hopper settings and retain cached profile recipes after failed reads; add recipe refresh and recovery without restarting HA (#54, #55).
- Identify Nivona models from their serial, register model-specific entities after an offline HA startup, and avoid duplicates on reconnect.
- Restore Nivona statistics reads and refresh them after preparation and while idle; decode packed 79x counters and apply units only to fluid amounts (#58, #59).
- Use model-specific saved-recipe addresses, quantity conversion, settings and parameter limits; reject unsupported or partially written recipes before starting preparation.
- Confirm an unacknowledged Nivona start only after fresh PRODUCT status on the same connection, without resending the start command; retain HA attribution in brew events.
- Keep open recipe editors bound to their original profile and render foam according to preparation mode rather than temperature.

### Upgrade notes and limitations
- This stable package includes the fixes tested in 0.96.0b1–b11. Nivona support remains experimental and model-dependent; community reports confirm statistics/events on NICR 660 and identification, entity registration, counters and start confirmation on NICR 795.
- Unverified Nivona power-off and maintenance starts are intentionally unavailable, including through native buttons and direct backend calls (#68). No new maintenance command codes are enabled.
- NICR 795 MyCoffee display/counter attribution, some maintenance states, Activity reporting and unsupported reads remain under investigation (#59). This release does not claim to resolve those observations.
- Existing entity identities and recorder history are preserved. Previously overwritten hopper choices or incorrect recorded values are not reconstructed automatically.

## [0.96.0b11] — 2026-11-06 (beta)

### Fixed
- Restore capability-driven Nivona statistics and care counters through a dedicated read path, without relaxing setting access restrictions.
- Add model-specific settings and brew inputs after an offline Home Assistant startup; avoid duplicate entities on reconnect and load current setting values when entities are added to a connected machine.
- Keep MyCoffee flags and levels unscaled and unitless; apply mL conversion only to fluid amounts.
- Send Nivona brew starts once and confirm an unacknowledged start only when fresh PRODUCT status is observed on the same connection. Preserve HA attribution when PRODUCT arrives before the acknowledgment.
- Abort Nivona brewing if any required temporary-recipe write fails.

## [0.96.0b10] — 2026-11-05 (beta)

### Added
- Give NIVO 9101 an independent experimental family with its own recipes, settings, statistics and 16 MyCoffee slots.

### Fixed
- Resolve 9101 recipe storage separately from brew selectors and use its independent temporary register layout.
- Require a successful model-specific preparation acknowledgment before dependent recipe or setting writes; abort partial temporary recipes instead of starting them.
- Enforce the saved Americano water limit and retire unsupported generic controls without losing registry customizations.
- Seed complete 9101 temporary recipes from current saved fields and verified defaults, with distinct chilled behavior.
- Keep automatic switch-on labels consistent across the panel and native entities while retaining existing entity identities.

This beta also includes the recipe-address, machine-setting, quantity, status and recipe-editor fixes recorded in the development checkpoints below. Maintenance commands remain unavailable for unverified Nivona process codes. Nivona hardware validation is still required.

## [0.96.0b8] — 2026-11-05 (development checkpoint)

### Fixed
- Bind Nivona machine settings to the physical model, including tank-light colors and auto-off durations.
- Reject unsupported or ambiguous setting values before transmission and preserve customized registry entries when retiring unsupported controls.
- Correct the automatic switch-on label while preserving existing entity identities.

## [0.96.0b7] — 2026-11-05 (development checkpoint)

### Fixed

- Resolve persistent Nivona recipe addresses by family instead of equating
  storage slots with brew selectors. Correct 600-family storage and the
  1040 milk-froth slot while preserving existing brew-selector identities.
  Reject unresolved pure-milk storage and unknown standard recipes before HW.

## [0.96.0b6] — 2026-11-05 (development checkpoint)

### Fixed

- Use the correct quantity units for Nivona 960/965/970 across temporary,
  standard and MyCoffee recipe writes. Display verified MyCoffee amounts
  in mL while retaining raw register values for diagnostics.
- Validate explicit recipe parameters before writing, using separate numeric
  domains for temporary, standard and MyCoffee registers. Native brew inputs
  honor model limits, map human strength levels to zero-based wire choices,
  refine after model identification and discard invalid restored overrides.
- Decode Nivona status messages and preparation phases by model family.
  Errors, waiting states and unknown messages block brewing instead of
  becoming generic cup/flush prompts. Preserve raw status codes in diagnostics.
  Limit HY to recognized confirmable Nivona prompts, rechecking eligibility
  after queueing and before retries; discard stale automatic confirmations.
- Enforce maintenance verification in native HA buttons and the client command
  methods (#68). Unverified Nivona power-off and maintenance operations no
  longer bypass the action catalog's availability restrictions. Verified
  Melitta commands retain their existing payloads.
- Use model-specific Nivona MyCoffee selector bases and recipe-specific
  temperature registers. Reject unsupported temperature choices before
  sending commands instead of silently dropping them.
- Apply Nivona temporary milk recipes without misclassifying them as Chilled.
  Preserve required Chilled presets, and restrict the saved-recipe firmware
  workaround to its mapped model and firmware. Explicit overrides that the
  workaround cannot apply now return an error before brewing.
- Render milk-recipe icons using the actual warm-milk or milk-froth mode,
  independently of temperature. Preserve the visual fallback for descriptions
  without a known preparation mode.

## [0.96.0b5] — 2026-11-04 (beta)

### Added

- **Milk preparation in Freestyle and recipe editors (#60):** choose warm milk
  or milk froth independently for each milk component. New optional action
  fields and native HA controls preserve coffee shots and existing action
  payloads. The panel, card and PWA serialize the choice through the existing
  milk component fields, including on older integrations.
- **Nivona two cups (#57):** expose a native `Brew Two Cups` 0/1 control where
  the existing family layout maps its temporary-recipe flag, and include it
  in the native Brew button's override set. Untouched defaults keep saved
  recipes; explicit choices and their override markers are restored.

### Fixed

- **Nivona override reset:** use bounded internal event names for fields whose
  previous names exceeded Home Assistant's event-type length limit. Existing
  valid event names remain unchanged, and Reset Brew Overrides can clear all
  fields, including the two-cup flag.

### Documentation

- Record the community-reported ATOM Lite BLE proxy setup with a NIVO 9101
  in the hardware compatibility list (#56). Detailed functional and stability
  validation is pending.

Companion beta clients: card 2.12.1-beta.2 and PWA 3.1.5-beta.2. The milk/froth
command distinction was confirmed on the maintainer's machine; the new native
Nivona two-cup control still needs field confirmation. Maintenance commands
remain a separate stage and are not included.

## [0.96.0b3] — 2026-11-04 (beta)

### Added

- **Configured DirectKey drink names (#61):** expose a separate localized
  drink identity from the cached recipe type. The panel can show Lungo in an
  Espresso slot while preserving the slot/category used by commands. Older
  clients retain their frozen labels; unknown/custom types keep category
  fallback. A separate recorder-excluded attribute supplies entity-driven
  clients without extra BLE reads.

Companion beta clients: card 2.12.1-beta.1 and PWA 3.1.5-beta.1.
Existing clients remain compatible. Maintenance commands remain a separate
stage and are not included in this release. Hardware testing is pending.

## [0.96.0b2] — 2026-11-04 (beta)

### Fixed

- **Nivona identification (#59):** use the HL serial when DIS reports a generic
  module, trim serial padding, and retain per-model capabilities in early
  scanner lookups. A matching family override still permits model refinement;
  a conflicting override remains authoritative.
- **Late MyCoffee discovery (#59):** register missing brew buttons and amount
  sensors when capabilities resolve or gain a fifth slot after connection.
  Repeated connections do not duplicate entities.
- **Register reply correlation:** ignore HR/HA replies for other register IDs,
  including delayed replies arriving after a previous read timed out.
- **79x statistics (#59):** decode the low 16 bits of packed registers
  209/210/214/215/219/220, remove incorrect percentage units from maintenance
  usage gauges, and correct the Americano/Cappuccino and coffee-total labels.
  Existing entity IDs are preserved; previously recorded values are not repaired.
- **Statistics refresh (#59):** share one sequential read queue on connection,
  after busy-to-ready transitions, and every five minutes while idle. Preserve
  cached values on failed reads, accept successful zeros/resets, defer reads
  while busy, and cancel outstanding reads on disconnect or unload.

Maintenance command mappings and unknown Nivona process states remain outside
this change and require further hardware evidence.

Validation: 3155 tests passed, including 35 new regression cases; Ruff and
Bandit `-ll` passed. The changes have not yet been tested on physical NICR 795
hardware. Existing recorder history is preserved, including any old bad values.

## [0.96.0b1] — 2026-11-04 (beta)

Recipe preservation and recovery for the reports in #54 and #55. Existing
panel, card and app clients remain compatible; no client update is required.

### Fixed

- **Saved bean-hopper selection (#55):** saving a DirectKey recipe preserves
  the hopper and reserved settings of both components. If the existing recipe
  cannot be read, saving fails instead of overwriting unknown settings with
  defaults. Previously overwritten settings must be restored on the machine.
- **Profile recipe cache (#54):** unsuccessful reads retain previously loaded
  slots. Successful reads update the cache generation; load logs report actual
  successful recipe counts instead of counting empty profiles as loaded.
- **Late recipe replies:** an HC response for a different recipe ID is ignored
  while the requested recipe is still awaited, preventing stale replies from
  supplying the wrong drink settings or entering the wrong cache slot.

### Added

- **`melitta_barista.refresh_recipes`:** reread base and DirectKey recipes from
  a connected, idle Melitta machine without restarting Home Assistant. Concurrent
  calls share one refresh, failed reads keep cached data, and an optional response
  reports fresh versus expected counts. A one-minute budget limits the operation;
  brew commands are blocked until it finishes. Nivona does not support HC reads.
- **Recipe diagnostics:** cached recipe counts, refresh-in-progress status and
  the last explicit refresh result help distinguish cached data from fresh reads.
- **Localized refresh errors** in all 29 supported languages.

### Validation and beta testing

- 3120 tests passed, including 16 new regression cases; Ruff and Bandit `-ll` passed.
- Not yet verified on physical hardware. In particular, the #54 report that only
  a full Core restart restores recipes still needs confirmation during a failure.
  Capture diagnostics and debug logs before restarting, then test `refresh_recipes`.

## [0.95.4] — 2026-10-02

Restores local brew choices and sidebar panel preferences reported in #51 and #52.
Home Assistant supplies the `cryptography` dependency used by the integration.

### Fixed

- **HA brew controls (#51):** restore the selected Melitta recipe, active profile,
  Freestyle options, portions and name after an HA restart or integration reload,
  including shutdowns while the machine is offline. Invalid saved choices fall
  back safely, and restoration does not send brewing or recipe-write commands.
- **Sidebar panel preferences (#52):** remember machine/tab selection, DirectKey
  editor profile and Sommelier form inputs in browser storage, scoped by HA user
  and machine. Preserve deliberate empty ingredient selections, tolerate broken
  storage and ignore stale responses after switching machines or users.

## [0.95.3] — 2026-09-25

First Dependabot round. No change to the integration itself.

### Security

- **Docs site:** `mkdocs-material` 9.7.6 → 9.7.7 fixes a DOM XSS in search suggestions (the site only; the integration never shipped it). `mkdocs-include-markdown-plugin` updated alongside.

### Changed

- **CI actions** moved to their Node 24 majors: `actions/checkout` v7, `actions/setup-python` v7, `actions/upload-artifact` v7, `softprops/action-gh-release` v3.

## [0.95.2] — 2026-09-25

Repository hygiene: dependency and code scanning, no change to the integration itself.

### Changed

- **Dependabot** now watches GitHub Actions and the docs toolchain weekly (minor/patch updates grouped into one PR); security alerts and security update PRs are enabled for all dependencies, including the runtime requirements in `manifest.json`.
- **CodeQL** default setup scans Python, JavaScript and the workflows themselves.
- **Private vulnerability reporting** is enabled, so the advisory link in `SECURITY.md` now works.
- **CI:** HACS and hassfest validation run once per change instead of twice (the duplicate job in `tests.yml` is gone, and `validate.yml` no longer fires on pushes to every branch); `tests.yml` declares read-only token permissions.

## [0.95.1] — 2026-09-14

Setup explains why a machine seen through a Shelly cannot be paired (#44).

### Fixed

- **A machine visible only through advertisement-only Bluetooth scanners is now reported as such.** Shelly Gen2+ gateways and SMLIGHT SLZB-U devices forward advertisements but cannot open connections, while the machine is controlled over an active, bonded one. Home Assistant's lookups default to connectable scanners only, so such a machine never appeared in the setup picker and a manual add ended in a generic pairing failure. Discovery now lists it, and the pair step names the scanners and says a connectable transport — an ESPHome Bluetooth proxy or a local adapter — is needed, without starting a pairing attempt that cannot succeed. A Shelly next to a connectable scanner does not block anything. Translated into all 29 languages.

### Added

- **Diagnostics** gained a `bluetooth_reach` block: every scanner currently seeing the machine with its type, connectability and RSSI (MAC sources redacted, names omitted because remote-scanner names embed a MAC), plus an `advertisement_only` flag.
- **README** gained a *Supported Bluetooth transports* table and a troubleshooting entry; **HCL** lists advertisement-only scanners as a transport that cannot control the machine.

## [0.95.0] — 2026-09-11

The machine tells you what it just did, in your language — and the sommelier's configuration can finally leave the house.

Consolidates the `0.95.0b1`–`0.95.0b3` betas. No contract change: every shipped client keeps working unchanged, and none needs an update.

### Added

- **Machine lifecycle events.** A new `event` entity turns the stream of BLE status frames into six discrete events — `brew_started`, `brew_finished`, `brew_cancelled`, `prompt_raised`, `prompt_cleared` and `maintenance_finished` — each carrying a structured payload: what was brewed, from which recipe and profile, its components and volumes, how it ended. The detector is a dependency-free module with its own unit tests, so its behaviour is pinned without a machine in the loop.
- **Device triggers.** The same six events are pickable in the automation editor under the coffee machine's device. They are routed through the Home Assistant bus rather than through entity state, so two identical brews in a row both fire, and a restored last event is never replayed after a restart or a reload.
- **A finished sentence for every event.** Each event carries `description`: one localized sentence, rendered on the server in Home Assistant's language, ready to hand to `tts.speak` — «Сварено: капучино — 40 мл кофе, 160 мл горячего молока, высокой интенсивности, профиль Anna.» It is assembled from whole-sentence templates per language rather than by joining words, so case, agreement and word order stay the translator's decision. All 29 languages are complete. In the six written in a non-Latin script, drink names carry a spoken form of their own — Russian says «капучино» while every picker button keeps the Latin `Cappuccino`, because a Cyrillic or Greek voice should not be handed a Latin token to spell out.
- **The shape of a hand-started brew.** A brew begun on the machine's front panel carries no recipe identity — the status frame reports what the machine is doing, never which drink it was asked for. The detector now classifies the preparation legs it observed into a `shape` token (`coffee`, `coffee_with_milk`, `milk`, `water`), so that brew narrates as «Кофе с молоком готов.» instead of «Напиток готов.» The token rides on every classifiable `brew_finished` payload, including brews Home Assistant started itself, because an automation may want to branch on it; it is only *spoken* when the drink's name is unknown.
- **Voice-assistant recipes in the README** for a generic `tts` entity, for Sber / Salut speakers via `sberhome.tts_send` (and `sberhome.ttc_send` when the speaker should act rather than announce), and for Yandex Station — plus automation examples for the new events and for branching on `shape` and `source`.
- **Sommelier configuration export and import.** Six WebSocket commands and a Backup & restore section in the panel's System tab. Export writes a single JSON file — beans, hoppers, milk, extras, preferences, profiles, favourites, ratings and presets — with generation history included only on request. Import replaces the configuration wholesale after snapshotting what was there; snapshots can be listed, downloaded, restored and deleted. Both directions run in one explicit transaction on the connection the integration already holds.
- **Translations that were quietly English are now translated.** An audit across every string family found 4182 values sitting on the English source and 3909 keys missing outright. In Russian the sensors read "Total beverages", "Hot water" and "Rinse cycles"; in Dutch the entire BLE repair and re-pair flow — the instructions a user follows precisely when their machine has stopped working — was English. 28 languages were brought up across the integration's entity strings, the served strings and the panel bundles, and a cross-family seam was closed: several languages translated "open the System tab" but left the tab's name in English, pointing the reader at a tab that does not exist in their language. Placeholder, newline and markup structure was verified byte-for-byte against English across all 41948 localized strings. New tests fail the build when a locale value is byte-identical to English outside an explicit, justified allowlist — the pin that would have caught this years ago.
- **Diagnostics** gained a `narration` block: resolved language, string-cache size, detector latch state and a name-redacted summary of the staged brew, degrading to nulls rather than raising on a cold install.

### Changed

- Sommelier API version is now `1.1`; `docs/SOMMELIER_API.md` documents the new endpoints.
- The README's automation examples were rewritten onto the new events — the previous ones triggered on sensor states that no longer exist — and a *Before you copy anything* section explains where the YAML goes, how to find the machine's device id, how to trigger without one, and how to fire a test event by hand.
- The documented Home Assistant floor is corrected to **2024.7**. The integration has required `ConfigEntry.runtime_data` and the async static-path API since well before this release, while the README still claimed 2024.1; nothing in this release raises the requirement.

### Notes

- **No contract change.** The narration strings are deliberately not served over `i18n/get`, are absent from `strings_version` and do not enter `contract_fingerprint` — a served string family cannot be withdrawn for the life of `contract_version: 1`, and these are rendered on the server.
- `shape` works on Nivona as well as Melitta: that family's process table maps only two codes, but its sub-process byte is parsed on every family, so the shape is the one brew fact that does not depend on the process table. `maintenance_finished` and a cancel attributed to a power-off remain structurally impossible there.
- An import fires `melitta_barista_sommelier_imported` on the bus. No client consumes it yet; the panel reloads the page.
- Entity *names* stay English on purpose: Home Assistant derives `entity_id` from them and the UI Contract publishes the suffix, so translating them would hand every language a different `entity_id` and break dashboards and automations on language change. They are the largest block on the allowlist and are marked as such.
- Matching clients: Lovelace card `2.11.1`, app `3.1.4` — both carry the same translation pass and their own regression pins.

## [0.95.0b3] — 2026-09-11 (beta)

A brew started on the machine itself now says something useful.

### Added

- **The shape of a hand-started brew.** A brew begun on the machine's own front panel carries no recipe identity — the status frame reports what the machine is doing, never which drink it was asked for — so `brew_finished` could only say "Your drink is ready." The detector now accumulates the sub-processes it observes while brewing (grinding, coffee, steam, water) and classifies them into a `shape` token: `coffee`, `coffee_with_milk`, `milk` or `water`. The narrated sentence becomes «Кофе с молоком готов.» instead of «Напиток готов.», in all 29 languages. The token is attached to every `brew_finished` payload that can be classified, including brews Home Assistant started itself, because it is machine-readable information an automation may want; it is only *spoken* when the drink's name is unknown, so a named brew never narrates a redundant description of itself.

### Notes

- `shape` works on Nivona as well as Melitta. That family's process table maps only two codes, but its sub-process byte is parsed on every family, so the shape is the one brew fact that does not depend on the process table.
- The four classifications were exercised through the real detector with synthetic status frames, not yet against a hand-started brew on a physical machine.

## [0.95.0b2] — 2026-09-11 (beta)

Documentation only; no code change.

### Fixed

- **The automation examples now say how to use them.** They are written in `configuration.yaml` form, so they open with `automation:` and a list item — which the automation editor's YAML mode rejects outright, because it wants one automation's body. A new *Before you copy anything* section says so, and explains the three things the examples previously assumed: where to find the machine's device id, how to trigger without one at all (every lifecycle event also lands on the bus as `melitta_barista_event`, and `event_data` matches on a subset), and how to fire a test event by hand so the notification path can be checked before a cup is brewed. Pinned by tests so the examples cannot drift away from their own instructions again.

## [0.95.0b1] — 2026-09-10 (beta)

The machine now says what it just did, in your language, and the sommelier's configuration can leave the house.

### Added

- **Machine lifecycle events.** A new `event` entity turns the stream of BLE status frames into six discrete events — `brew_started`, `brew_finished`, `brew_cancelled`, `prompt_raised`, `prompt_cleared` and `maintenance_finished` — each carrying a structured payload: what was brewed, from which recipe and profile, its components and volumes, how it ended. The detector lives in its own dependency-free module and is covered by unit tests that do not need a machine.
- **Device triggers.** The same six events appear in the automation editor under the coffee machine's device, so an automation can be built without writing a template. Triggers are routed through the Home Assistant bus rather than through entity state, so two identical brews in a row both fire, and a restored last event is never replayed after a restart or a reload.
- **A finished sentence for every event.** Each event carries `description`: one localized sentence, rendered on the server in Home Assistant's language, ready to hand to `tts.speak` — «Сварено: капучино — 40 мл кофе, 160 мл горячего молока, высокой интенсивности, профиль Anna.» It is assembled from whole-sentence templates per language rather than by joining words, so cases, agreement and word order are the translator's to decide. All 29 languages are complete. Where a language is written in a non-Latin script, drink names get a spoken form of their own — Russian says «капучино» while every picker button in the UI keeps the Latin `Cappuccino`, because a Cyrillic or Greek voice should never be handed a Latin token to spell out.
- **Voice-assistant recipes in the README** for a generic `tts` entity, for Sber / Salut speakers via `sberhome.tts_send` (and `sberhome.ttc_send` when the speaker should act rather than announce), and for Yandex Station.
- **Sommelier configuration export and import.** Six WebSocket commands and a Backup & restore section in the panel's System tab. Export writes a single JSON file — beans, hoppers, milk, extras, preferences, profiles, favourites, ratings and presets — with generation history included only if asked. Import replaces the configuration wholesale, after taking an automatic snapshot of what was there; snapshots can be listed, downloaded, restored and deleted. Both the export read and the import write run in one explicit transaction on the connection the integration already holds.
- **Diagnostics** gained a `narration` block: the resolved language, the string-cache size, the detector's latch state and a name-redacted summary of the staged brew, degrading to nulls rather than raising on a cold install.

### Changed

- Sommelier API version is now `1.1`; `docs/SOMMELIER_API.md` documents the new endpoints.
- The README's automation examples were rewritten onto the new events — the previous ones triggered on sensor states that no longer exist.
- The documented Home Assistant floor is corrected to **2024.7**. The integration has required `ConfigEntry.runtime_data` and the async static-path API since well before this release, while the README still claimed 2024.1; nothing in this release raises the requirement.

### Notes

- **No contract change.** The narration strings are deliberately not served over `i18n/get`, are absent from `strings_version` and do not enter `contract_fingerprint` — a served string family cannot be withdrawn for the life of `contract_version: 1`, and these are rendered on the server. Clients are unchanged: Lovelace card `2.11.0`, app `3.1.3`, neither needs an update.
- On Nivona, `maintenance_finished` and a cancel attributed to a power-off cannot occur: that family's status table reports only ready and product.
- An import fires `melitta_barista_sommelier_imported` on the bus. No client consumes it yet; the panel reloads the page.

## [0.94.0] — 2026-09-05

Machine wording now comes from one place, and the cup counters stop disappearing.

Consolidates the `0.94.0b1`–`0.94.0b4` betas. Additive within `contract_version: 1`: every shipped client keeps working unchanged.

### Added

- **Machine-domain strings are served, not copied.** The panel, the Lovelace card and the app each carried their own translation of wording that describes the machine rather than the client — brew-guide vocabulary, machine-state descriptions, service-cycle sublabels, sommelier error hints and labels for well-known milk kinds, syrups, toppings, liqueurs and flavour notes. Those 84 keys now live in the integration and reach every client over `i18n/get`: `wizard.*` (29, in a new `wizard` domain), `status.process.<TOKEN>.description` (12), `status.sub_process.<TOKEN>.description` (4), `sommelier.error.<code>` (5) and `sommelier.{milk,syrup,topping,liqueur,note}.<token>` (34). Clients that omit the `domains` filter — all of them — receive the new domain automatically.
- **All 29 locales are complete over the served keyspace** (296 keys each; English carried 212 and the rest 185–191). Strings the server genuinely serves, `settings.*.description` among them, no longer arrive in English for anyone. Placeholders are carried verbatim in every locale and pinned by tests.

### Changed

- The Home Assistant panel reads the served families first and keeps its own bundles as the offline / pre-0.94 fallback. Visible English wording shifts where the served vocabulary replaces the panel's own — that is the point of the round, not a regression.
- Liqueur names use their Latin trademark form in all 29 locales; `marshmallow` uses each locale's own word for the confection. In `ru`/`uk` the brewing-temperature setting no longer collides with the machine temperature setting.

### Fixed

- **Cup counters appear even when the machine was off at startup.** They are registered only once the machine's family is known, and that happens on the first BLE connect — the scanner cache cannot help when the device name is localized or the advertisement arrives through a proxy without a `local_name`. A restart with the machine asleep therefore skipped them for good: the entities stayed `unavailable` until the entry was reloaded by hand, and clients reading them had nothing to show. The platform now adds them when the connect that resolves the family arrives. The same deferral covers the Nivona per-family stat sensors and MyCoffee slot amounts.
- **Nivona 700/79x: the 209–221 cumulative counters are back** (#43). They were dropped because neighbouring registers returned each other's readings; on a NICR 779 they read distinct, self-consistent values that grow with use, and the scrambling was a session leak — several clients sharing one notification channel, responses paired with the wrong requests — fixed in 0.93.0. Total beverages, single and double cup brews, steam and powder drinks and the maintenance counters return for both families. A machine that genuinely lacks a register leaves that one sensor unavailable.
- **Favourites keep the sommelier's justification.** `reasoning` reached generated recipes in 0.91, but favouriting dropped it — the row kept forever lost the sentence saying why the drink was suggested. Schema v12 adds the column and backfills it from the source recipe where that row still exists.

### Notes

- Free-form fields stay free-form (§9.2.4): the new labels are display sugar, are not served by `vocab/get`, and text a user typed renders verbatim.
- No new fingerprint inputs. The version bump moves `strings_version`, which arms exactly one client refetch of the enlarged bundle.
- Matching clients: Lovelace card `2.9.1`, app `2.4.1`.

## [0.94.0b4] — 2026-09-05 (beta)

### Fixed

- **Cup counters appear even when the machine was off at startup.** The counter sensors are registered only once the machine's family is known, and that only happens after a BLE connect (or from the scanner cache, which cannot help when the device name is localized or the advertisement arrives through a proxy without a `local_name`). Home Assistant restarted with the machine asleep therefore skipped them for good — the entities stayed `unavailable` until someone reloaded the entry by hand, and any client reading them, the app included, had nothing to show. The platform now waits for the connect that resolves the family and adds the sensors then. The same deferral covers the Nivona per-family stat sensors and MyCoffee slot amounts.
- **Nivona 700/79x: the 209–221 cumulative counters are back** (#43). They were dropped because their values came back scrambled — neighbouring registers returning each other's readings. On a NICR 779 they read distinct, self-consistent values that grow with use, and the scrambling turned out to be a session leak in which several clients shared one notification channel and responses were paired with the wrong requests; that was fixed in 0.93.0. Total beverages, single/double cup brews, steam and powder drinks and the maintenance counters return for both families. A machine that genuinely lacks a register leaves that one sensor unavailable, which is the honest outcome.

## [0.94.0b3] — 2026-09-04 (beta)

### Fixed

- Favourites keep the sommelier's justification. `reasoning` reached generated recipes in 0.91, but favouriting a recipe dropped it — the row a user keeps forever lost the one sentence saying why the drink was suggested. Schema v12 adds the column and backfills it from the source recipe where that row still exists.

## [0.94.0b2] — 2026-09-04 (beta)

Ships the panel half of the 0.94 wave. `0.94.0b1` contained only the server side: the integration served the new machine-domain families while the panel bundled inside it still read its own copies, so the wave's whole point — one machine voice across clients — was invisible on that artifact. Nothing was broken there (the panel fell back to its bundles, which are unchanged and stay in place), but the served strings never reached the screen. Install `0.94.0b2` rather than `0.94.0b1`.

### Changed

- The Home Assistant panel now reads the §6.3.7 families over `i18n/get`, with its own bundles kept as the tier-2 offline / pre-0.94-server fallback:
  - brew guide — every `wizard.*` string resolves server-first, including the placeholder-bearing ones;
  - status — `status.process.<TOKEN>.description` and `status.sub_process.<TOKEN>.description` render as a second line under the token label, and the sub-process token is now shown at all; a token with no served description shows the label alone, exactly as before;
  - sommelier — LLM pre-flight and generation failures use the served `sommelier.error.<code>` hint for any code the server has a string for, not just the three the panel used to know;
  - suggestion values — milk kinds, syrups, toppings, liqueurs and flavour notes render their served label in beans, add-ins and the wizard's cup line.
- The panel's `i18n/get` request keeps omitting `domains`, so it received the new `wizard` domain without asking for it — and will receive whatever domain comes next.

### Notes

- The free-form caveat (§9.2.4) is honoured throughout: a served label applies only to a value that happens to be a well-known token. Anything the user typed renders verbatim, the raw value is what gets stored, toggled and sent back, and the untranslated original stays available as the element's `title`.
- Visible English wording shifts where the guide's vocabulary replaces the panel's own — this is the intended effect of the round, not a regression.

## [0.94.0b1] — 2026-09-04 (beta)

Machine-domain strings wave (UI Contract §6.3.7, additive within `contract_version: 1` — shipped clients keep working byte-identically).

The panel, the Lovelace card and the PWA each carried their own copy of wording that describes the machine rather than the client: brew-guide vocabulary, machine-state descriptions, service-cycle sublabels, sommelier LLM error hints and labels for the well-known free-form suggestion values. Three copies meant three translation bills and three chances to word the same thing differently. Those families now live in the integration and are served to every client over the existing `i18n/get` endpoint.

### Added

- 84 new English keys in `ui_strings/`: `wizard.*` (29 brew-guide keys, in a new `wizard` i18n domain), `status.process.<TOKEN>.description` (12) and `status.sub_process.<TOKEN>.description` (4), `sommelier.error.<code>` (5 LLM pre-flight hints), and `sommelier.{milk,syrup,topping,liqueur,note}.<token>` (34 labels for well-known suggestion values).
- `wizard` joins the served i18n domains. Clients that omit the `domains` filter — all shipped clients — receive it automatically; a client sending an explicit list must add `"wizard"`.

### Changed

- **All 29 locales are now complete over the served keyspace** (296 keys each, was 212 in English against 185–191 elsewhere). Strings the server genuinely serves — `settings.*.description` among them — no longer reach non-English users in English. Placeholders (`{n}`, `{m}`, `{cup}`, `{ml}`, `{sec}`, `{prompt}`) are carried verbatim in every locale and pinned by tests.
- Liqueur names use their Latin trademark form in all 29 locales (`ru`/`uk` join the other 27); `marshmallow` uses each locale's own word for the confection in that locale's script (`el` is now Greek).
- `ru`/`uk`: the brewing-temperature setting is labelled "Температура заваривания" / "Температура заварювання" so it no longer collides with the machine temperature setting.

### Notes

- The free-form suggestion fields stay free-form (§9.2.4): the new labels are display sugar, are **not** served by `vocab/get`, and unknown user text still renders verbatim.
- Client bundles keep these keys as an offline / pre-0.94-server fallback; nothing is deleted this round.
- No new fingerprint inputs. The version bump moves `strings_version` off 0.93.0, which is what arms exactly one client refetch of the enlarged bundle.

## [0.93.0] — 2026-09-04

Consolidates the 0.92/0.93 beta line into a stable release: the UI Contract is now complete through v3, and all three clients (Home Assistant panel, Lovelace card, PWA) render machine truth served by the integration instead of their own hardcoded tables.

### What this means in practice

- **Machine knowledge lives on the server.** Available parameters and their ranges, brew/maintenance actions with their availability rules, the settings surface, the DirectKey category and profile model (including which categories a given machine has a physical button for) and every machine-domain display string are served as data. Clients that consume them work on machine families they have never heard of, and new brand support no longer needs a client release.
- **Everything is additive.** The contract version stays 1: cards and apps built for the earlier contract keep working byte-identically, and any client can adopt features one at a time — each falls back to its previous behaviour independently.
- **29 languages for machine terms.** Status, values, actions, recipes, settings and sommelier vocabulary are translated once in the integration and served to every client, with per-key English fallback.

### Added

- Parameter catalogs, action catalog and machine-domain i18n over WebSocket (contract v2, §6 of the specification).
- Settings descriptors, the sommelier vocabulary endpoint and the DirectKey/profile model (contract v3, §9), plus `category` tokens on DirectKey recipe rows and `save_directkey` in the action catalog.
- Panel: drink icons in sommelier surfaces, localized vocabulary labels, and settings rendered from the served descriptors.

### Compatibility

- No breaking changes. The frozen v1 surfaces (freestyle vocabularies, portion limits, the `directkey_recipes` attribute, legacy recipe labels) are unchanged and mirrored by their v2/v3 successors.
- Companion releases: Lovelace card 2.8.0, PWA 2.0.0. Older client versions are unaffected.

The complete, normative specification lives in [docs/UI_CONTRACT.md](docs/UI_CONTRACT.md).

## [0.93.0b1] — 2026-09-03 (beta)

UI Contract v3 (additive within contract_version 1 — shipped clients are unaffected):

### Added

- **Settings descriptors** (`settings` contract block): the resolved per-machine settings surface as data — switches, level numbers and Nivona selects with semantic level/option tokens, groups, icons and entity bindings, gated by the same tables and predicates the entities register with (single source in `const.py`, equality pinned by tests). New `settings.*` i18n domain in all 29 languages with a shared `settings._levels.*` tier.
- **Sommelier vocabulary endpoint** (`melitta_barista/vocab/get`): the enforced sommelier enums (roast, bean type, origin, mood, occasion, cup size with volume hints, temperature, caffeine, dietary, mode, extras kind) served machine-independently and non-admin, cached on `strings_version`; free-form families (milk types, flavor notes, extras items) are deliberately not served. New `sommelier.*` i18n domain; the panel now renders localized roast/bean-type/origin labels. Legacy `espresso` cup-size tokens are normalized to `espresso_cup` (one-time DB migration plus write-path aliasing).
- **DirectKey/profile model** (`directkey` contract block, Melitta/HC only): all 7 categories with wire ids, icons and per-machine physical-button truth (`machine_button` — the Barista TS "no milk button" fact becomes server data), plus the profile slot model (fixed slot 0, name/activity entity bindings) and the profile-select anchor. `save_directkey` joins the action catalog as its 17th entry with schema-introspected params.
- `recipes/list` DirectKey rows carry an additive `category` token, so clients stop duplicating the slot-id math and Title-case reverse maps (legacy `name` labels and the `directkey_recipes` attribute are frozen unchanged).

See docs/UI_CONTRACT.md §9 for the full normative specification.

## [0.92.0b1] — 2026-09-03 (beta)

UI Contract v2 (additive within contract_version 1 — shipped clients are unaffected):

### Added

- **Parameter catalogs**: machine parameters as self-describing enum/range descriptors with scopes and per-process applicability; the v1 freestyle vocabularies are frozen and mirrored (invariant pinned by tests).
- **Action catalog**: brew and maintenance operations as data (invocation shape, availability conditions, confirm/destructive flags) — derived from the live service schemas; unverified per-family maintenance operations (Nivona 700) are served as unavailable until the process-code matrix lands.
- **Machine-domain i18n over WS** (`melitta_barista/i18n/get`): status/value/action/recipe display strings served from new `ui_strings/` assets in all 29 languages with per-key English fallback; the panel renders server strings first.
- Recipe entries carry a stable `name_key`; the contract fingerprint now includes the integration version.

See docs/UI_CONTRACT.md §6 for the full normative specification.

## [0.91.0] — 2026-09-03

First stable release since 0.87.2, consolidating the 0.88-0.91 beta train. Highlights for stable-channel users:

### Reliability (0.88, 0.90)

- **Bond state machine**: destructive bond recovery now requires repeated auth-class evidence; a machine-side bond mismatch raises a repair card instead of silent loops. Field-proven over weeks of beta dogfooding.
- **Bonded BLE source affinity** (contributed by @Chreece, #39): connections are pinned to the Bluetooth central that owns the machine bond — multi-proxy installs no longer need the `active: false` workaround (see HCL.md; the manual rule still applies to older versions).
- No more false `pairing_wedged` repair card when the machine is simply powered off.
- The Switch Off button stays available whenever a live BLE connection exists (#42).

### AI Sommelier (0.89, 0.91)

- Honest brew results, correct hopper/blend translation at the BLE boundary, per-phase brewing with a step-by-step wizard, recipe reasoning end-to-end (now also on history cards), star-to-favorite from history, anti-repeat generation context, LLM agent pre-flight with actionable errors, configurable LLM timeout and a compact prompt mode for local models.

### UI Contract v1 (0.91)

- A versioned, machine-agnostic contract between the integration and its clients (docs/UI_CONTRACT.md): capabilities, status tokens, procedural drink-icon specs, brand theme. The Lovelace card v2.4+ consumes it with full legacy fallback.

### Panel

- Per-profile machine recipe editor, drink icons everywhere, brand badge, and full localization in all 29 languages.

See the beta entries below for the complete change list.

## [0.91.0b7] — 2026-09-03 (beta)

### Fixed

- No more false `pairing_wedged` repair card on a plain machine power-off: when every failure in the reconnect episode is timeout/link class AND the machine has left the air, the card and the proxy reload are suppressed (any auth/handshake evidence, or a starved scanner, still fires the full repair path).
- Sommelier brew commands (`brew`, `favorites/brew`, `brew_phase`) accept an optional `entry_id` — multi-machine installs no longer always brew on the first entry. The panel wizard passes the active entry automatically.

### Added

- Compact prompt mode for local LLMs (Settings toggle): roughly half the prompt tokens while preserving beans, machine constraints and the anti-repeat recipe list; the prompt preview honours the setting.
- "Why this recipe?" expander on history cards; recipe reasoning is now persisted (DB schema v10 migration, pre-existing rows show no reasoning).
- The three new settings strings are translated in all 29 locales; full locale parity enforcement is restored.

## [0.91.0b6] — 2026-09-03 (beta)

### Added

- The panel is now fully localized: 27 new locale bundles join en/ru, covering all 29 languages the integration ships for Home Assistant surfaces. Terminology mirrors the existing HA translation files per language, and missing keys still fall back to English transparently.

## [0.91.0b5] — 2026-09-03 (beta)

### Added

- **Star-to-favorite from history.** Each recipe card in the Generation history modal now carries a favorite star: ☆ adds the recipe to favorites via the existing `sommelier/favorites/add` command (busy state while in flight, success toast, error banner on failure), and already-favorited entries render a filled ★ and stay disabled. To support this, `sommelier/history/list` recipe rows gained an additive `favorite_id` field (id of the earliest favorite created from that recipe, or `null`), and `sommelier/favorites/add` is now idempotent: adding a recipe that is already favorited returns the existing favorite with an additive `duplicate: true` flag instead of inserting a second row.
- **Anti-repeat context in the sommelier prompt.** The generation prompt now includes an "Existing Recipes" section summarizing the user's favorites plus the most recent history entries for the active machine-profile scope — one terse line per recipe (name, milk/no milk, extras, hopper, strength, recency), capped at 12 entries to keep local-LLM prefill cheap — with an explicit instruction to not repeat them and propose something meaningfully different. Field report: without this the LLM kept suggesting recipes the user already had. The prompt preview (`prompts/preview`, slot `sommelier_intro`) shows the same section.

## [0.91.0b4] — 2026-09-03 (beta)

### Added

- **DirectKey recipe editor in the panel.** New top-level "Recipes" tab (between Sommelier and Beans): pick a machine profile (real profile names, "Profile N" fallback), see its seven DirectKey drink slots as cards with procedural drink icons, and edit any of them in a modal form — component 1 and component 2 (process, intensity, aroma, temperature, shots, portion) with option lists and portion clamps sourced from the UI Contract document (`vocabularies.freestyle` / `limits.portion_ml`, with hardcoded fallbacks matching the service schema). Saving goes through the existing `melitta_barista.save_directkey` service and re-reads the machine cache; each recipe also gets a confirmed reset-to-factory-defaults action via `melitta_barista.reset_recipe`. The tab is hidden entirely for brands without recipe writes (`capabilities.supports_recipe_writes`) and editing is disabled gracefully while the machine is disconnected. The same editor replaces the read-only viewer under System → Machine recipes.

### Changed

- `reset_recipe` now accepts per-profile DirectKey slot ids (302–388) in addition to the base range (200–223), and a post-reset re-read of a DirectKey slot updates the per-profile recipe cache (and its entity subscribers) immediately instead of waiting for the next reconnect preload.

## [0.91.0b3] — 2026-09-03 (beta)

### Added

- **`brand_theme` contract block (UI Contract §3.10, additive within `contract_version: 1`).** The `ui_contract/get` document now carries a top-level brand badge block — brand slug, wordmark display string (rendered as text), and accent colors (`accent`/`accent_soft`) — so clients can show branded chrome without hardcoding brand knowledge. Data only: the integration never ships or distributes brand logos. `logo_url` is filled solely when the user placed their own file at `<config>/www/melitta_barista/<brand>.png` (served as `/local/melitta_barista/<brand>.png`); the file's existence is checked once at entry setup with executor I/O, cached for the sync contract builder, and participates in `contract_fingerprint`, so adding or removing the file takes effect on the next entry reload.
- **Panel renders contract icon specs.** The integration panel (sommelier, favorites, history) now draws the procedural drink icons (IconSpec) that recipe payloads have carried since 0.91.0b1, plus the new brand badge; recipes without an icon and servers without `brand_theme` fall back to the previous neutral rendering.

## [0.91.0b2] — 2026-09-02 (beta)

### Fixed

- Melitta capability resolution now falls back to the HR machine-type reading when BLE-name family detection fails (localized device names, proxy advertisements without a local_name). Without capabilities the UI Contract stayed `contract_not_ready` forever and the `contract_fingerprint` bridge attribute never appeared. Found during live 0.91.0b1 verification. Nivona is deliberately excluded from the fallback.

## [0.91.0b1] — 2026-09-02 (beta)

UI Contract v1 — the server-driven contract between the integration and its thin clients (Lovelace card, future PWA), specified in `docs/UI_CONTRACT.md`. The server now describes what a machine can do, what its status means and what a drink is made of as *data* (stable tokens, numeric ranges, procedural icon descriptions), so clients can render machine families they have never heard of. Everything in this release is additive and backwards-compatible: existing sensor display strings and availability gates are frozen, old cards keep working unchanged, and the new surfaces are invisible to them.

### Added

- **`melitta_barista/ui_contract/get` WebSocket command.** Serves the full per-machine contract document: brand/model/family identity, derived capabilities (hopper count, milk system, freestyle support, MyCoffee slots, strength levels, tolerated brew manipulations), token vocabularies (status and machine-filtered freestyle subsets), portion limits, and the machine-appropriate recipe catalog with per-recipe icon specs. Scoped by required `entry_id`; read-only (not admin-gated); errors `entry_not_found` / `client_not_ready` / `contract_not_ready` are all client-retriable.
- **Bridge attributes on the connection sensor** (always available): `entry_id`, `contract_version`, `contract_fingerprint` and boolean `connected` — clients detect token mode, scope WS calls and refetch the contract on fingerprint change without any configuration.
- **Live status tokens on the state sensor** (additive attributes): `process_token`, `sub_process_token`, `manipulation_token`, `is_brewing`, `awaiting_confirmation`. Clients branch on frozen enum-name tokens instead of string-matching English display text; the existing `info_messages` attribute is promoted to a frozen token list.
- **Procedural drink icons (IconSpec).** A deterministic pure builder derives each drink's icon as data — glass shape, fill level, stacked layers with coffee darkness from intensity/shots, milk foam split, water, crema and steam — from recipe composition (or category defaults for machines that do not expose composition). Attached to the recipe select's `recipes` attribute, the contract's recipe catalog, every panel `recipes/list` entry (base and DirectKey), and all Sommelier recipe payloads (generate results, history listings, favorites), where recipe add-ins (syrup/topping/liqueur) become labelled additive layers with optional color hints from the pantry catalogue.
- **Client-side base-recipe cache.** Raw Melitta recipe compositions are now cached on the BLE client (keyed by recipe id, with a generation counter feeding `contract_fingerprint`), so the contract builder, panel `recipes/list` and entity attributes all read one canonical source instead of entity-private state.

### Changed

- `contract_fingerprint` tracks handshake completion, family/model re-detection, post-handshake machine-type refinement and recipe-preload completion, letting clients cache the contract per machine and refetch exactly when its content changes.
- Panel `recipes/list` now fills `base_recipes` from the client cache (previously always empty).
- `docs/UI_CONTRACT.md` amended during implementation (Appendix A.1 amendment log): the intensity level-2 token is `medium` (anchored to the const-map key per §3.1; the draft said `normal`), WS `recipes/list` is confirmed as an icon delivery surface, §5.2.6 fingerprint propagation is relaxed to "within one status-poll cycle", and §2.3.5 gains a client-side transient-classification clarification for malformed-but-version-supported payloads.

## [0.90.0b1] — 2026-09-01 (beta)

First release with external contributions — both features in this beta were contributed by @Chreece (#39, #42). Thank you!

### Added

- Bond-aware Bluetooth source affinity for Home Assistant installations with multiple local adapters and ESPHome Bluetooth proxies. After a successful encrypted connection, the integration remembers the exact Bluetooth scanner source that owns the machine bond.
- Bluetooth adapter selection for automatic affinity, local adapters and individual ESPHome Bluetooth proxies.
- Controlled Bluetooth source migration. A newly selected source is only persisted after it successfully completes the real encrypted machine handshake.
- Source-affinity diagnostics showing the remembered and active Bluetooth source.

### Fixed

- Prevent bonded Melitta/Nivona connections from silently roaming to another Home Assistant Bluetooth central merely because another adapter or proxy has a stronger signal.
- Pin the actual Home Assistant Bluetooth backend used by the connection. Supplying a source-specific BLEDevice alone was insufficient because HaBleakClientWrapper normally re-selects the best scanner during connect.
- Allow authenticated pair=True reconnects on the already proven bond-owning source after a normal machine power cycle. This permits the existing encrypted relationship to be reused without allowing pairing to jump to another Bluetooth central.
- Do not escalate ordinary timeout or link failures on the remembered Bluetooth source into destructive bond recovery.
- Distinguish three proxy unpair outcomes (confirmed / attempted-unconfirmed / not-sent). The known ESPHome timeout-after-dispatch is recorded as attempted bond destruction — it engages the audit trail and pairing-required handling, never re-arms a second destructive request, and recovery still proceeds to the final non-destructive pairing step.
- Keep the Switch Off button available whenever a live BLE connection exists. Unlike cleaning, descaling and filter operations, powering off does not require the machine ready state (#42).
- Keep the complete connect, authentication and encrypted handshake cycle on the same Bluetooth source.
- Avoid clearing a valid bond simply because the coffee machine is powered off or temporarily unreachable.

### Changed

- Existing local BlueZ bonds can bootstrap Bluetooth source affinity from the adapter identity.
- Other ESPHome Bluetooth proxies may remain active. Source affinity affects only this bonded coffee-machine connection and does not disable normal Home Assistant Bluetooth routing for other devices.

## [0.89.0b3] — 2026-08-29 (beta)

### Added

- **Configurable LLM timeout** (#38, local-model case). A local LLM can answer short prompts in seconds yet spend minutes *prefilling* the Sommelier's large prompt — the fixed 60 s ceiling made generation impossible on such setups while bean autofill (short prompt) worked fine. New panel setting **Settings → LLM timeout (seconds)** (10–600, default 60) applies to all Sommelier LLM calls; the timeout error message reports the actual configured value.

## [0.89.0b2] — 2026-08-29 (beta)

### Added

- **Explicit LLM-agent pre-flight for the Sommelier** (#38). Recipe generation now checks the AI agent BEFORE calling anything and answers with a precise, actionable error instead of an opaque failure: no conversation/LLM integration installed at all ("install one, then select it in Settings"), agents exist but none selected (names the available ones), or the previously selected agent no longer exists. Previously a missing agent silently fell through to the built-in Assist agent, whose reply failed parsing — the field report saw `error [object Object]`. The panel maps the new error codes to localized messages (en/ru) pointing at the Settings tab.

## [0.89.0b1] — 2026-08-29 (beta)

The AI Sommelier release: a 29-agent audit (24 confirmed findings) followed by the fixes and the new brewing wizard. Beta for field testing.

### Fixed

- **Brew results are honest now.** A busy/disconnected/refusing machine no longer yields a "success" reply: `sommelier/brew`, `favorites/brew` (and the new `brew_phase`) propagate the machine's refusal as a `brew_failed` error with a human message, and brewed counters/marks only advance on a real start.
- **Hopper selection actually works.** The recipe's blend value was written raw into the BLE blend byte whose encoding differs — hopper 2 was unreachable (a "decaf evening" recipe ground caffeinated beans from hopper 1) and the second phase was hard-inverted. Blend is now translated once at the BLE boundary, both phases use the same hopper, and favorites record the correct source bean.
- **Brew-time re-validation.** Stored/legacy recipe rows are re-validated before touching BLE: portions clamped to 0–250 ml on the 5 ml grid (round-half, not floor), unknown process/intensity/temperature/shots/aroma values raise a descriptive error instead of silently brewing something else.
- **"Why this recipe?" finally works** — the sommelier now produces a one-sentence rationale linking the pick to your mood/occasion/weather/beans (localized), it survives storage, and the existing UI expander lights up.
- **Data-layer fixes**: deleting a bean/profile referenced by history no longer fails with a database error (references are detached first); `profiles/update` no longer silently discards preference fields; failed migrations are logged and retried instead of being silently stamped as complete; rating rows are cleaned up with their favorites/history.
- Nivona machines no longer see an enabled Brew button they can't use (`supports_recipe_writes` is now exposed to the panel); the live LLM call gained a real timeout.

### Added

- **Step-by-step brewing wizard.** The 3-screen shell is now a linear step machine built from the recipe: "Place a 300 ml mug" → confirm → your pre-steps one at a time (explicit Done tap each) → machine phase with **real progress** (the wizard now polls actual machine state — completion detection used to be dead code) → between-phase instructions ("pour the cold milk now") that were previously stored but never shown → machine prompts surfaced inline with a Confirm button → post-steps. Numbered "step N of M", closing mid-brew warns and reopening restores your position. Two-phase drinks brew per-phase via a new `brew_phase` command with a pause for manual actions between phases.

### Known remaining (targeted for 0.89.0 final)

- Brew commands target the first config entry (multi-machine setups); panel UI languages still en+ru of the integration's 29; `reasoning` is not yet persisted into history cards (live generation path only).

## [0.88.0b2] — 2026-08-20 (beta)

### Fixed

- **Reconnect after machine power-on could be delayed by up to 5 minutes** (own dogfood catch). The 0.87.2 anti-hammer rule ignores advertisement wake-ups while the failure counter is non-zero — but the counter survives the night (evening power-off leaves 1–2 timeout cycles), so the morning "machine just reappeared" advertisement was ignored too, and the loop waited out its full backoff. The presence gate now marks absence, and the first wake-up after an absence period is honored regardless of the stale counter. Anti-hammer behavior for a present-but-rejecting machine is unchanged.

## [0.88.0b1] — 2026-08-17 (beta)

Structural tier of the recovery-layer refactoring — the surgical 0.87.2 fixes formalized into an explicit, persistent state machine. Beta release for field testing.

### Added

- **Bond-health state machine** (`bond_state.py`): `UNKNOWN → TRUSTED → SUSPECT → MISMATCH → PAIRING_REQUIRED`, persisted across HA restarts. Transitions are driven ONLY by classified SMP/auth rejections; timeouts, link drops and handshake failures never degrade a TRUSTED bond. Destroying a bond now requires **two distinct auth-fail cycles** (0.87.2 required one) and lands in `PAIRING_REQUIRED`, where further destruction is blocked and reconnect attempts slow to the maximum backoff.
- **"Re-pairing required" repair issue + HA event.** When the bond reaches `MISMATCH`/`PAIRING_REQUIRED`, an ERROR-severity repair issue appears with the exact machine-side recovery steps (the only real fix), and a `melitta_barista_bond_destroyed` event fires for automations. The issue clears itself on the first successful connection. Translated into all 29 languages.
- **Diagnostics `recovery` block**: bond state, classified failure info, and a bounded `bond_ops` audit trail of every transition and destructive operation — the trail whose absence made the earlier bond-wipe regressions take days to reconstruct.

### Changed

- **Auto proxy-reload circuit breaker**: at most 3 automatic reloads per hour, and reloads are skipped entirely when the failure is auth-class (a proxy reload cannot fix a machine-side bond and drops every other BLE device on that proxy).

### Deferred

- Unification of the two connect loops is postponed to the final 0.88.0 — the 0.87.2 dedup flag already removed the concrete harm.

## [0.87.2] — 2026-08-17

### Fixed

Recovery-layer hardening after a 30-agent audit of the connect/bond layer (field case: a freshly created bond kept getting destroyed — issue #10):

- **The destructive unpair rung now requires real auth-class evidence.** The machine's SMP rejection (`auth fail reason=82`) is forwarded by the proxy and is string-distinguishable on the HA side (`Pairing failed due to error: …`); the connect ladder now classifies every failure (`auth / timeout / link / handshake`) by walking the exception chain, and clears bonds **only** on a classified SMP rejection. The previous "a link opened this cycle" gate wiped valid bonds on transient failures — and simultaneously missed genuine stale-bond cases where no link ever opened. Both directions fixed.
- **Unpair is latched to once per disconnected episode** (reset on a successful handshake): repeating a wipe can never help and used to destroy bonds created by a parallel re-pair.
- **A proxy UNPAIR timeout is now treated as "bond removed".** The proxy firmware processes the request but replies with the wrong message type, so the response *always* times out; treating that as failure hid destructive wipes and triggered a pointless connect-then-unpair fallback on top.
- **Exponential backoff survives advertisement wake-ups during a failure episode.** A machine that advertises every ~1–2 s used to reset the backoff on every advertisement, collapsing it into a constant ~5 s hammer (each attempt also stops the proxy's scanner); wake-ups are now honored only when the failure counter is zero (i.e. the device genuinely just reappeared).
- **No more dual connect loops.** An advertisement arriving while the initial-connect loop was running used to spawn the reconnect loop alongside it: doubled failure counting (repair fired at ~half the intended threshold), up to two ladders and two destructive rungs per wake-up. The initial loop now announces itself and advertisements only wake it.

## [0.87.1] — 2026-08-16

### Fixed

- **CI lint job red since v0.86.0.** The workflow installs the latest `ruff`, and ruff 0.16 expanded its default rule set (import sorting, unused-`noqa` detection, …) — 159 findings appeared without a single code change, and the lint job failed on every push since 2026-07-25 (Bandit never ran as a result). The enforced rule set is now frozen in `pyproject.toml` (`[tool.ruff.lint] select`), matching what the codebase is green against; future rule expansions become a deliberate choice instead of an upstream surprise. No integration code changes.

## [0.87.0] — 2026-08-10

### Added

- **Brand picker in the config flow** (#10). When the machine's brand cannot be inferred from the Bluetooth advertisement (no recognizable device name — e.g. an adapter stuck in passive scan), the flow now asks Melitta or Nivona instead of silently defaulting to Melitta. A Nivona created with the Melitta protocol could never connect and looked like a pairing failure. The step auto-skips whenever detection succeeds, so known-brand devices see no change; the manual-add path now always confirms the brand. Translated into all 29 languages.
- **Diagnostics: entry identity + duplicate visibility.** Diagnostics now export `entry_id`, a partially-masked `unique_id`, and a `domain_entries` section listing every config entry of the integration — a duplicate-entry situation (two entries fighting over one machine, as seen in the field) is now visible in a single diagnostics download.

### Fixed

- **Duplicate config entries for the same machine** (#10). Uniqueness was only checked when a flow step was entered, but the pairing form can sit open indefinitely — an entry created in the meantime did not block a second one. Uniqueness is now re-verified at entry-creation time.
- **Doubled brand in entry titles** ("Nivona Nivona NICR 79x"): family model names already carry the brand prefix; title composition no longer prepends it twice. Melitta titles are unchanged.
- **Dead Language entity on Nivona** (#10). No Nivona family implements the generic language register over BLE (verified on a live NICR 790: reads never answer, writes are ignored). The Language number entity is no longer created for Nivona machines, and a stale registry entry is cleaned up on setup; Melitta machines keep it. Introduced via a new per-family `unsupported_generic_setting_ids` capability.

## [0.86.3] — 2026-07-28

### Fixed

- **CRITICAL: the unpair gate could still wipe the proxy bond in the ~3 minutes after the machine powers off** (0.86.1 gate was incomplete; second bond-wipe regression). The gate accepted "device is advertising" (presence) as bond-wedge evidence, but habluetooth keeps `async_address_present` True for ~195 s after the last advertisement — and the first reconnect cycle after power-off (2–2.5 min of pair timeouts) always lands inside that stale window. Presence is no longer consulted: the unpair rung now requires the ONE reliable signal — a BLE link that actually opened during the current connect cycle. Also corrected the proxy-unpair timeout log: the proxy never answers UNPAIR for a non-connected peer (confirmed on ESPHome 2026.5.3 and 2026.7.2), but it does process the request — the log no longer suggests the bond survived.

## [0.86.2] — 2026-07-27

### Fixed

- **XIAO S3 proxy config: removed `flash_size: 8MB` — it made OTA updates unsafe for already-deployed units.** All existing XIAO S3 proxies were flashed with the default 4MB partition table; declaring 8MB changes the partition layout, and flashing a different layout over OTA is unsafe. The config now builds with the default 4MB layout (OTA-compatible with every deployed unit); `flash_size: 8MB` remains as a commented-out option for fresh boards flashed over USB.

## [0.86.1] — 2026-07-27

### Fixed

- **CRITICAL: connection-less unpair could wipe the proxy-side bond while the machine was powered off** (0.86.0 regression). The connect ladder escalates to the unpair rung on *any* double failure — including plain unreachability (machine in nightly power-off). In 0.86.0 that rung became connection-less, so it silently cleared the ESP's bond table while the machine slept and kept its LTK; by morning every pairing attempt was rejected with SMP `auth fail reason=82`, and the integration could not recover without a manual Bluetooth reset on the machine. The unpair rung (both paths) is now gated on **bond-class evidence**: a BLE link actually opened during the current connect cycle, or the device is advertising right now. On pure unreachability the ladder stops after pair=True and waits for advertisements. Additionally, a proxy UNPAIR request that times out is now logged as a warning noting the bond may still have been cleared (older firmwares process the request without responding), and the request timeout is capped at 10 s.

## [0.86.0] — 2026-07-25

### Fixed

- **Recovery machinery was unreachable in the proxy-wedge state** (#35). A wedged ESP32-C6 proxy (stale pending create-connection in the BLE controller: `status=133` + HCI 0x2043 `Cmd Disallowed` loop) starves all advertisements, and every recovery path required exactly what the wedge removes — a cached BLEDevice or a live scanner sighting. Four structural fixes:
  - `_try_unpair` now clears the bond **connection-less** through the proxy API (`bluetooth_device_unpair`, handled firmware-side without an open link) and only falls back to connect-then-unpair.
  - The initial-connect loop (`_async_connect_and_poll`) now counts failed attempts and escalates to the pairing-wedged repair — previously only the post-disconnect reconnect loop did, so a machine that never connected after setup silently retried forever.
  - The proxy-entry lookup falls back to the only Bluetooth-proxy ESPHome entry when no scanner has seen the peer, so repair / force-repair / unpair keep working during the wedge (with multiple proxies it still refuses to guess).
  - The presence gate (issue #12) no longer wipes the accrued failure counter while the device looks absent, and a **starved-scanner override** (no detections from any device for 3+ minutes on a connectable scanner) lets the loops keep attempting — absence can't be trusted when the scanner itself has gone silent.
- **Connect ladder short-circuits without a BLEDevice.** One typed `NoBleDeviceError` aborts the pair=False → pair=True → unpair → pair=True chain (one quiet log line instead of four identical tracebacks per cycle) and, once an advertisement arrives, up to 12 proxy CONNECT requests per cycle no longer hammer a wedged controller.
- **Force re-pair now restarts the proxy's BLE stack.** When the proxy YAML ships the new `restart_ble` action (see below), the hard-repair flow calls it between bond wiping and the entry reload — the only remedy short of a reboot for the C6 controller wedge; bonds survive, only live links drop.

### Added

- **ESPHome config for generic ESP32-C6 devkits** (`esphome/ble-proxy-c6-devkit.yaml`): Espressif ESP32-C6-DevKitC-1 and clones (WROOM-1-N4 module). Correct `flash_size: 4MB` (the board definition wrongly claims 8MB), no XIAO RF-switch stanzas, optional WS2812 status LED, and a recovery cheat-sheet for the C6 `status=133` loop in the header.
- **Proxy YAML modernization** (XIAO C6, XIAO S3, devkit): `min_version: 2026.7.0` (slot-leak fix PR #16588, stale-subscriber takeover PR #17423), new `restart_ble` api.action (BLE stack restart without reboot, bonds preserved), Melitta-specific `ble_rssi` + `ble_presence` diagnostics, `internal_temperature`, `debug` heap/loop-time/reset-reason sensors, API-disconnect counter, bond-change event entity, `improv_serial`, `safe_mode: storage: rtc`. XIAO C6: fixed inverted FM8625H RF-switch enable polarity (external-antenna switch was inert). XIAO S3: `flash_size: 8MB` (half the flash was unused), `esp32_ble: use_psram` (~40 KB internal RAM freed), built-in `web_server` v3 with digest auth.

## [0.85.1] — 2026-07-19

### Fixed

- **"Detected blocking call to import_module inside the event loop" warning on setup** (#34). `async_setup_entry` lazily imported the Sommelier/panel modules, whose pydantic dependency loads its submodules on first use — inside the event loop, tripping HA's blocking-call detector. The modules are now imported at the top of the integration package, which Home Assistant loads in the import executor, so the pydantic chain is pulled in off the event loop. No functional change.

## [0.85.0] — 2026-07-08

### Fixed

- **Proxy-mode pairing failed when the host also has a local BlueZ adapter** (community forum post #4). With an ESPHome BLE proxy, the machine may be visible only through the proxy while an (unused) local adapter still exists on the host; the config flow then attempted D-Bus pairing against `hci0`, introspecting a device object the local adapter had never seen, and died with `InterfaceNotFoundError: org.bluez.Device1`. The config flow now asks the HA Bluetooth registry which scanner actually sees the device and skips D-Bus pairing when it is a remote (proxy) scanner — bonding is left to the proxy, exactly as in the no-adapter path.

## [0.84.0] — 2026-07-08

### Added

- **NIVO 9101 (2025 "9000 series") — alpha support**, requested on the HA community forum. The `9101` serial prefix is now recognized and mapped onto the NIVO 8000 family baseline (brew opcode `0x04`, 9 MyCoffee slots, 5 strength levels). Previously the machine was discovered over BLE (the permissive advertisement regex matched its serial) but fell through to "unknown family", so it never connected. Untested on real hardware — if you own a NIVO 9101, please report handshake / status / brew results in a [GitHub issue](https://github.com/dzerik/melitta-barista-ha/issues/new).

## [0.83.0] — 2026-06-22

Nivona brew-override improvements, ported from community testing on real NICR hardware.

### Added

- **Brew Water Amount override** for Nivona. A new `water_amount` slider (0–240 mL, default 100) joins the existing strength / coffee-amount / temperature / milk-amount overrides. The field was already supported by the temp-recipe write path; it is now exposed as an entity.
- **Reset Brew Overrides button** for Nivona. Clears the `user_set` flag on every override slider and restores defaults, so the next brew uses the machine's own saved recipe instead of a temp-recipe override.

### Fixed

- **Partial temp-recipe writes brewed wrong amounts on Nivona**. When any override slider was set, only the changed fields were written, and the firmware filled the omitted fields with hardware defaults (not the saved-recipe values) — silently brewing wrong amounts for the untouched fields. Brew overrides are now all-or-nothing: setting any slider sends the complete set of current slider values; setting none leaves the saved recipe untouched.

## [0.82.0] — 2026-06-22

### Added

- **Bean hopper selection in Freestyle (dual-hopper Barista TS)** (#31). Each freestyle component can now choose its bean hopper. Two new selects — *Freestyle Bean Hopper 1* and *Freestyle Bean Hopper 2* (`hopper_1` / `hopper_2`) — plus matching `blend1` / `blend2` parameters on the `brew_freestyle` service. This makes it possible to brew, e.g., decaf from hopper 2. The selects are shown on a Barista TS (and when the machine type is not yet known) and hidden on a single-hopper Barista T. Previously the hopper byte was hardcoded to hopper 1, so the second hopper was unreachable over BLE.

### Fixed

- **`brew_freestyle` service raised HTTP 500 on every call**. The service handler passed `two_cups` as a keyword, but `MelittaBleClient.brew_freestyle` had no such parameter, raising `TypeError`. The flag is now a keyword-only argument forwarded to the HE double-brew flag in `start_process`. The freestyle button (single-cup) is unaffected.

## [0.81.1] — 2026-06-10

### Fixed

- **Green CI lint**. Cleaned up import leftovers from the Phase 2a domain relocation that tripped Ruff: removed four dead status-enum imports in `protocol.py` (they moved to `coffee_platform.domain`), marked the three intentional re-export shims in `const.py` as explicit re-exports, and moved the `coffee_platform/domain.py` module docstring above `from __future__ import annotations` (E402). No behavior change; 1000 tests still pass.

## [0.81.0] — 2026-06-04

### Refactored

- **Platform owns the domain vocabulary (Phase 2a)**. The shared brand-agnostic types — status enums (`MachineProcess`, `SubProcess`, `InfoMessage`, `Manipulation`), `MachineStatus`, capability descriptors, `MachineCapabilities`, `BrandProfile`, `FeatureNotSupported` — moved into `coffee_platform/domain.py`. The old locations (`brands/base.py`, `protocol.py`, `const.py`) are now thin re-export shims, so all existing imports keep working unchanged. The `CoffeeMachineClient` contract drops its `Any` placeholders and references the real types. `coffee_platform/` is now fully self-contained (stdlib-only, no imports back into the integration) — ready for extraction to a standalone package. No user-facing behavior change.

### Tests

- New `tests/coffee_platform/test_domain.py`: enforces `coffee_platform/` self-containment (no `melitta_barista` imports, AST-checked) and shim re-export identity. Full suite: 1000 passed (was 998).

## [0.80.1] — 2026-06-04

### Refactored

- **Platform contract migration completed (Phase 1b)**. All remaining consumer files migrated from the concrete `MelittaBleClient` type hint to the `CoffeeMachineClient` contract: `button.py`, `select.py`, `number.py`, `switch.py`, `text.py`, `time.py`, `binary_sensor.py`, `entity.py` (the `MelittaDeviceMixin` base), `diagnostics.py`. `__init__.py` intentionally retains `MelittaBleClient` — it is the Eugster provider's composition root (constructs the concrete client) and stays with the provider in a future package split. Type-hint-only change; no runtime behavior change. 998 tests pass.

## [0.80.0] — 2026-06-04

### Refactored

- **Platform contract foundation (Phase 1a)**. New in-repo `coffee_platform/` subpackage defines a transport-agnostic `CoffeeMachineClient` Protocol and a `MachineRegistry`. `MelittaBleClient` is verified to satisfy the contract via a compliance test. Consumers begin depending on the contract instead of the concrete client — `sensor.py` migrated as the pilot. The Sommelier path no longer reaches into the client's private `_capabilities` attribute (routed through the public `capabilities` property). No user-facing behavior change; this is groundwork for extracting a standalone platform package.

### Tests

- New `tests/coffee_platform/` suite: contract compliance, private-leak guard, registry behavior. Full suite: 998 passed (was 992).

## [0.79.1] — 2026-05-28

### Added

- **README troubleshooting section for Docker HA Container users**. Three host-side prerequisites that are commonly missed and surface as misleading `HU handshake timeout` / `Authentication failed` errors (per issue #14): host `bluez` package install, `/run/dbus:/run/dbus:ro` socket mount, `--privileged` + `--net=host` container flags. Includes BlueZ cache-reset recipe.
- **`HCL.md` row for Apple Broadcom BCM2046B1 / BCM20702A0** (USB ID `05ac:828d`) graduated to ✅ verified, with full diagnostic context: Ubuntu 24.04 + HA Container + BlueZ 5.72, NICR 779 (Nivona 7xx) end-to-end.

### Fixed

- **Misleading `ble_agent` log when D-Bus is unreachable.** Previously a Docker user without `/run/dbus` mounted would see "Assuming ESPHome BLE proxy" — incorrect and misleading. The log now explicitly names both valid scenarios (ESPHome proxy → expected; Docker without D-Bus mount → broken setup) and points to the README troubleshooting section.

## [0.79.0] — 2026-05-28

### Refactored

- **BrandProfile contract extended, brand_slug checks removed from shared layers.** A multi-stage cleanup so HA entity factories and BLE mixins no longer test `client.brand.brand_slug == "X"` or import directly from `brands.<vendor>`. The integration is now a platform layer where adding a new coffee-machine brand means implementing the `BrandProfile` Protocol and per-family `MachineCapabilities` flags — no edits to shared code.
- **New BrandProfile Protocol methods**: `temp_recipe_type_register` (class attr), `temp_recipe_register`, `fluid_write_scale`, `mycoffee_layout`, `mycoffee_register`, `is_chilled_selector`. NivonaProfile already implemented these (lifted from module-level @staticmethods); MelittaProfile gets stub implementations returning `None` / `1` / `False`. `_ble_commands.py`, `_ble_recipes.py`, `sensor.py` dropped their `from .brands.nivona import …` calls in favour of `client.brand.<method>(…)`.
- **New MachineCapabilities feature flags**: `supports_factory_reset`, `supports_brew_overrides`, `uses_legacy_total_cups_sensor`. Set per-family in `_family_*.py` and per-model in MelittaProfile. Entity factories in `button.py`, `number.py`, `sensor.py` use these flags instead of `brand_slug == "X"` gates. Hardcoded `_FACTORY_RESET_FAMILIES = {"600", "700", …}` set deleted — the gating is now `caps.supports_factory_reset`.
- **Redundant brand_slug gates dropped**: `button.py` / `select.py` HE-selector brew entities now key off `"HC" not in supported_extensions` alone (the brand_slug half was redundant); `number.py` / `select.py` settings-entity gates rely on `caps.settings` being empty for Melitta (which it is).

### Added

- **`docs/BRAND_PROFILE_SPEC.md`** — contract specification documenting the required `BrandProfile` Protocol surface, the `MachineCapabilities` field set, how to add a new brand step-by-step, and explicitly-forbidden anti-patterns (`brand_slug ==` checks in shared layers, direct `brands.<vendor>` imports, etc.).

### Tests

- Test fixtures across `tests/test_button.py`, `tests/test_init.py`, `tests/test_sensor.py` switched from `client.brand = MagicMock()` to real `MelittaProfile()` / `NivonaProfile()` instances + `capabilities_for(family_key)`. Real BrandProfile/Capabilities give the capability-driven gating actual values to compare against, avoiding MagicMock-truthy false positives. Tests that mutated `caps.my_coffee_slots` directly now use `dataclasses.replace()` (MachineCapabilities is frozen).
- Full suite: 992 passed (unchanged from v0.78.1 — no behavior change, only refactor).

## [0.78.1] — 2026-05-28

### Refactored

- **`brands/nivona.py` split into a package**: 1277-line monolith decomposed into per-family modules. The single file becomes `brands/nivona/` with five brand-level primitives (`_crypto.py`, `_options.py`, `_registers.py`, `_stats_helpers.py`, `_prefixes.py`) plus one module per family (`_family_600.py`, `_family_700.py` for 700+79x, `_family_900.py` for 900+900-light, `_family_1030.py` for 1030+1040, `_family_8000.py`). The public `NivonaProfile` class and every external import path through `brands.nivona` (`NivonaProfile`, `mycoffee_layout`, `mycoffee_register`, `MY_COFFEE_BASE_REGISTER`, `MY_COFFEE_SLOT_STRIDE`, `TEMP_RECIPE_TYPE_REGISTER`) stay unchanged. `__init__.py` shrinks to ~280 lines: dispatch tables of family-module attributes + the `NivonaProfile` class only.

### Fixed

- **`NivonaProfile.parse_status` broken since v0.78.0 rename**: the lazy `from ..const import …` / `from ..protocol import MachineStatus` references inside `parse_status` did not get re-rooted when the file moved one level deeper into the new package, so any HX status frame would crash with `ModuleNotFoundError`. Re-pointed at `...const` / `...protocol` and added regression tests covering the 8000 and 700 process-code dispatch.

### Tests

- 2 new regression tests pinning `parse_status` against future package moves (`tests/test_brands.py::test_nivona_parse_status_8000_ready` + `test_nivona_parse_status_700_product`).
- Full suite: 992 passed (was 990 on v0.78.0).

## [0.78.0] — 2026-05-28

### Added

- **Factory reset buttons for Nivona** (`brand_slug == "nivona"`). Two new button entities, `entity_category=config`, `device_class=restart` (so HA dashboards surface a confirm dialog before press):
  - "Factory Reset Settings" — sends `HE_CMD_FACTORY_RESET_SETTINGS = 50`, wipes machine-wide settings.
  - "Factory Reset Recipes" — sends `HE_CMD_FACTORY_RESET_RECIPES = 51`, wipes per-recipe customizations.

  Both available on families 600 / 700 / 79x / 900 / 900-light / 1030 / 1040. Hidden (entity stays unavailable) on NIVO 8000 — the vendor app doesn't expose factory-reset there either. Melitta brand is unaffected — these buttons don't register for `brand_slug == "melitta"`.
- **Generic `execute_command(command_id)`** path on `EugsterProtocol` and `BleCommandsMixin` (as `execute_he_command`). Builds an 18-byte HE payload with `command_id` BE in `[0:2]`, sent under the existing `HE` opcode; the firmware distinguishes brew from "execute command" by payload shape.
- **MyCoffee slot bulk read (Nivona)**. On every connect, after capability resolution, the client now reads each MyCoffee slot's params and caches them on `MelittaBleClient.my_coffee_slots`. Per-(slot, param) `MyCoffee slot N <param>` diagnostic sensors expose the cached values; sensors stay `unavailable` until the first bulk read completes.

  Params read per slot, gated on whether the family's MyCoffee layout defines the corresponding offset:
  - `coffee_amount`, `water_amount`, `milk_amount`, `milk_foam_amount` — the four fluid amounts. 600 family has only three (no `milk_amount_offset`); 700 / 79x / 8000 / 900 / 900-light / 1030 / 1040 have all four.
  - `enabled` (0/1 flag) — whether the slot is "armed". Present on every family.
  - `strength` (code 1..N) — bean-strength selector for the slot. Present on every family.
  - `temperature` (code 0..3) — brew-temperature selector. Present only on single-byte-temperature families (600 / 700 / 79x / 8000); the 900 / 1030 / 1040 layouts use per-fluid temperature offsets and skip this param.

  Sensor counts per family: NIVO 8000 → 9 slots × 7 params = 63 sensors; NICR 1040 → 18 × 6 = 108; NICR 600 → up to 5 × 6 = 30. All under `EntityCategory.DIAGNOSTIC` — they sit in HA's diagnostic group, not the main entity list.

  Foundation for the broader MyCoffee CRUD work — write support and code-style params (profile, two_cups, per-fluid temperatures) will follow in later releases.

- **Per-slot "Brew MyCoffee slot N" buttons** for Nivona. One button per slot (1..my_coffee_slots) — sends HE with the saved recipe (no temp-recipe write). Press is gated at runtime on the slot's cached `enabled` flag — slots that aren't "armed" stay unavailable so users don't accidentally fire an empty recipe. Button display number is 1-indexed (display "Brew MyCoffee slot 1" → cache slot 0 → HE `payload[3] = 20`).

### Tests
- 8 new tests for the factory-reset path (`tests/test_protocol.py::TestExecuteCommand` + `tests/test_button.py`).
- 6 new tests for MyCoffee bulk read (`tests/test_ble_client.py::TestReadMyCoffeeSlots`) + 4 sensor-registration tests (`tests/test_sensor.py`).
- 5 new tests for the brew-by-slot path (`tests/test_ble_client.py::TestBrewMyCoffeeSlot`) + 3 button tests (registration count, availability gating, press wiring).
- Full suite: 990 passed (was 964 on v0.77.1).

## [0.77.1] — 2026-05-28

### Added
- **`MachineCapabilities.first_mycoffee_selector`** — new constant (default `20`) carrying the MyCoffee brew-selector base. Per observed vendor-app behavior, every Nivona model uses `first_mycoffee_selector = 20`, so to brew MyCoffee slot N the HE command needs `payload[3] = 20 + N`. Without this constant exposed in capabilities, callers had to hardcode the magic number. This release is purely additive — no behavior change yet; consumers will be wired up in a follow-up release.

### Tests
- `tests/test_brands.py::test_nivona_first_mycoffee_selector_is_20` locks the default at 20 for all eight Nivona families.
- Full suite: 964 passed (was 963 on v0.77.0).

## [0.77.0] — 2026-05-28

### Fixed
- **`Total Cups` sensor no longer registers on Nivona** (reported in #15). The legacy `MelittaTotalCupsSensor` reads HR id 150 (`TOTAL_CUPS_ID`), which is a Melitta-specific register that does not exist on Nivona machines — so the sensor stayed `unknown` forever on every Nivona install. The equivalent "total brews" counter on Nivona is already exposed via the capability-driven `BrandStatSensor` (`total_beverages`, id 213 on the 8000 family, id 215 on the 1030 family). For Melitta the sensor still registers unchanged.

### Changed
- **Stat slugs renamed to align with vendor terminology** (`brands/nivona.py`):
  - 8000 family, id 206: `warm_milk` → `hot_milk` (the vendor labels this counter "Heisse Milch" / hot milk).
  - 1030/1040 family, id 201: `lungo` → `coffee` (the vendor labels this counter "Coffee", not Lungo).
  Existing entity registry entries are migrated automatically via `async_migrate_entry` v2 → v3 — HA's long-term statistics history follows the rename.
- **`_STATS_1030` id 224** (`beverages_via_kanne`) title updated to `"Beverages via Kanne (experimental)"` to mark it as unverified — this register hasn't been observed in any vendor reference data we trust. Keep watching field reports; remove the entry in a future release if no real machine ever reports a non-zero value.

### Added (new diagnostic sensors for NIVO 8000-family)
All four are read-only `HR` register polls; the values are present in vendor reference data but were missing from our `_STATS_8000`:
- id 211 `grinding_count` ("Anz_Mahlung") — total grinder uses.
- id 212 `reserve_count` ("Anz_Reserve") — internal reserve counter; semantics not fully clear, surfaced for parity.
- id 602 `descale_status` ("Entkalken_Status") — descale state machine flag, complements id 600 (descale percent) and id 601 (descale warning).
- id 630 `frother_rinse_needed` ("SpuelenAufsch_Notwendig") — flag that the milk frother needs a rinse cycle.

### Added (1030/1040 family)
- id 210 `my_coffee` ("Anz_Bezuege_MyCoffee") — the MyCoffee dispense counter was missing entirely on these families. Cross-references the existing MyCoffee slot system.

### Migration
- Config entry version bumped from 2 → 3. `async_migrate_entry` handles the slug renames automatically on the next HA restart after upgrade. Old entity IDs (e.g. `sensor.<name>_warm_milk`) become the new ones (`sensor.<name>_hot_milk`); statistics history is preserved.

### Tests
- 3 new tests in `tests/test_brands.py` verifying per-family stat sizes and specific (id, key) alignment against the vendor register set.
- 2 new tests in `tests/test_sensor.py` for the Total Cups brand gating.
- 3 new tests in `tests/test_init.py::TestMigrateEntryV2ToV3` covering both renames and a Melitta no-op case.
- Full suite: 963 passed (was 956 on v0.76.1).

## [0.76.1] — 2026-05-28

### Fixed
- **HU handshake response is now fully validated** end-to-end. The response handler now requires the response to be ≥ 8 bytes, verifies that `payload[0:4]` echoes the random seed we sent, and recomputes the HU verifier over `payload[0:6]` to check `payload[6:8]`. Any mismatch is logged at WARNING and rejected — `_key_prefix` stays `None` and `_handshake_done` is set so `perform_handshake` returns `False` immediately instead of hanging until the frame-timeout. Previously the handler trusted whatever the machine sent: a corrupted / mismatched response would install a junk session key, and every subsequent RC4-encrypted frame would fail to decrypt with no obvious error.

### Tests
- 4 new tests in `tests/test_protocol.py::TestHandshakeResponseVerification` (happy path, wrong echoed seed, wrong verifier, short response).
- Existing `test_handshake_sends_challenge` pins `os.urandom` to a fixed seed so the test response can be crafted with the correct verifier; existing `test_handshake_response_too_short` updated for the new "event set on reject" contract.

## [0.76.0] — 2026-05-27

### Fixed
- **Nivona advertisement regex is now permissive about digit-count and dash-count** (#15). Every new Nivona model series has revealed a new advertisement shape — NIVO 8107 / NICR 6xx-7xx use 10 digits + 5 dashes, NICR 930 uses 15 digits with no dashes, NICR 779 (#14) uses 15 digits + 5 dashes, and NIVO 8101 (#15) uses 17 digits + 3 dashes. The `ble_name_regex` previously enumerated these combinations individually and required a follow-up patch for each new model; it now accepts any `\d{10,}` serial with optional trailing dashes (and optional `NIVONA-` prefix). Brand discrimination from Melitta is unaffected because Melitta's tighter 6-prefix regex is still matched first.
- **D-Bus connect failure in `ble_agent` now falls through to "skip pairing" instead of being reported as a pairing failure** (#15). When the system D-Bus is unreachable (typical for HA OS containers without a host BlueZ stack — the device is reached via ESPHome BLE proxy that handles bonding at the ESP32 level), the integration used to bubble the `MessageBus.connect()` exception up as `pairing_failed`. It now treats this case the same as a missing `Adapter1` interface — `async_pair_device` returns `"ok"` with an info-log, and pairing succeeds against the proxy.

### Notes
- `_PREFIX_TO_FAMILY` mirrors the known model-prefix table (`8101`/`8103`/`8107` → `8000`). The reporter of #15 originally posted the issue as "NIVO 8001" — turned out to be a typo for "NIVO 8101", which is already supported. Discovery and pairing now succeed thanks to the permissive regex; if a future report surfaces an unknown serial prefix, the resulting family will be `None` and the user sees "unknown model" — preferred over guessing capabilities wrongly.

## [0.75.0] — 2026-05-27

### Added (panel)
- **Dedicated "Producers" tab** in the admin panel. Producers (the table referenced from both Beans and Additives via `producer_id`) get their own top-level CRUD UI between Additives and System. The inline producer-management widget in the Beans tab is removed; the producer dropdown inside the Bean Add/Edit modal stays as a selector. Empty list shows a hint pointing to the new tab. EN + RU i18n.
- **Per-row "in stock" toggle on milk types** in the Additives panel, matching the syrup / topping pattern from P4a (`✓` / `○` chip, dimmed row when out-of-stock). Backed by two new WS endpoints: `melitta_barista/sommelier/milk/list_full` (returns all rows with the `available` flag) and `melitta_barista/sommelier/milk/set_available` (per-row upsert toggle). The existing `melitta_barista/sommelier/milk/get` continues to return only in-stock milks, so the Sommelier chip picker respects availability with zero FE change.

### Changed
- **Additives Add/Edit modal field order matches Beans**: producer dropdown → name → Fill-from-LLM → variant → notes → composition → flavor-notes chips → attribute chips. The standalone "Brand" text input is removed — the producer dropdown already covers that role. On save, the `brand` DB column is populated from the selected producer's name so existing queries / external consumers keep working (no migration).
- **LLM autofill for syrups / toppings takes `(name, producer_id)` instead of free-text `brand`.** The handler resolves the producer's name (and falls back to the producer's stored website when the message omits `website`) via a SELECT against `producers`. `DEFAULT_PROMPTS["syrups_autofill"]` / `["toppings_autofill"]` now reference `{name}` and `{producer}`; the `{brand}` placeholder is dropped. `PROMPT_PLACEHOLDERS` updated accordingly. Beans autofill is unchanged (it already used the `{brand}` + `{product}` pair correctly).
- **`async_set_milk(list)` preserves `available` on surviving rows.** The previous DELETE-everything-then-INSERT-with-default-true behavior resurrected any milk the user had toggled off. New behavior is closer to UPSERT-with-prune: `INSERT OR IGNORE` for new rows, `DELETE` for rows not in the new list, leave the rest untouched. Empty-list still wipes the table.

### Notes
- The `brand` column on syrups / toppings stays — no migration. The UI no longer exposes it for direct edit, but it's still populated on save from the producer dropdown so downstream queries / external consumers see a stable value.
- Five new tests on top of the existing milk-config + autofill suites: bulk-save-preserves-toggle, single-row-upsert, list_full-returns-all-rows, autofill-unknown-producer-returns-not-found, autofill-falls-back-to-producer-website.

## [0.74.2] — 2026-05-26

### Fixed
- **Nivona NICR 779 (and other 7xx variants advertising as 15 digits + 5 dashes) is now detected as Nivona instead of falling back to Melitta** (#14). The `ble_name_regex` only matched `\d{15}` (no dashes) OR `\d{10}-----`; NICR 779's `779573191222251-----` advertisement form was neither, so the brand resolver picked Melitta, the wrong RC4 keys were used, and the HU handshake timed out. The regex now accepts `\d{10,15}-----` alongside the existing `\d{15}` branch.

### Notes
- The second half of #14 (registering the `_NoInputOutputAgent` D-Bus agent during ongoing connections, not just initial pairing) is **not** included in 0.74.2. The agent is already wired in via `config_flow.py` for first-time pairing and via `bleak-retry-connector`'s `establish_connection(pair=True)` for reconnects. If headless-Linux Nivona installs still need agent-during-every-notify-subscribe coverage we'll iterate after hardware confirmation from the reporter.
- 16+ digit + dashes ad forms continue to be rejected, intentionally.

## [0.74.1] — 2026-05-26

### Fixed
- **Panel components now import the i18n resolver from `./i18n/index.js` directly** instead of going through the `./i18n.js` re-export shim. The static-import path matters for browser HTTP caching: existing installs that had the pre-P11 monolithic `i18n.js` cached would keep serving the stale module to new component code, surfacing raw i18n keys (`presets.label`, `additives.fill_from_llm`, etc.) in the UI. The new path is a fresh URL that's never been in any browser cache. The `./i18n.js` shim stays in place for external consumers / Lovelace cards.

## [0.74.0] — 2026-05-26

### Changed (P11 — i18n decomposition)
- **Panel translations split into per-locale ESM modules** under `www/i18n/locales/`. The 731-line monolith is now `www/i18n/index.js` (54-line resolver) + `www/i18n/locales/en.js` + `www/i18n/locales/ru.js`. `www/i18n.js` is a tiny re-export shim so existing callsites (`import { t } from "./i18n.js"`) keep working unchanged.
- **`tests/test_i18n_parity.py`** enforces full key-set parity between every non-English locale and `en.js` (both directions — no missing keys, no stale orphans). Adding a new key requires touching every locale in the same PR.

### Notes
- Resolver API (`t`, `makeT`, `SUPPORTED_LANGUAGES`) is unchanged. No JS callsite edits.
- 302 keys × 2 locales as of 0.74.0. Adding a new language is now a single PR: drop `www/i18n/locales/<HA-lang-code>.js` mirroring `en.js`, register it in `index.js`'s STRINGS dict, parity test guards the rest.

## [0.73.0] — 2026-05-26

### Added (P10 — Nivona-safe Sommelier)
- **`LiveCapabilities` now carries `supports_recipe_writes: bool`** (schema v1 → v2). The flag is sourced from each family's `MachineCapabilities.supports_recipe_writes`. Surfaced through `melitta_barista/capabilities/get`. v1 cached blobs default to `True` on parse so existing Melitta installs see no change.
- **`ws_brew` and `ws_favorites_brew` refuse the BLE write** when the active machine reports `supports_recipe_writes=False`, surfacing `recipe_writes_unsupported` via `send_error` instead of failing silently in the BLE layer. The new `RecipeWritesUnsupportedError` carries the offending `family_key`.
- **Brew-related buttons are disabled in the Sommelier UI** when the active machine doesn't support recipe writes — applies to the per-card "Brew this" action, the brewing wizard's "Start brewing" button, and the brew / "Brew again" actions in the Favorites and History modals. The wizard still opens so the user can read the recipe + steps as a print-only card; an inline note in the pre-phase explains why brewing is unavailable. EN + RU i18n via `brewing.unsupported_tooltip` / `unsupported_note` / `unsupported_error`.

### Notes
- All Nivona families declare `supports_recipe_writes=False` because their recipe protocol differs from Melitta's freestyle slot — the integration cannot write a custom recipe to a Nivona machine. Adding Nivona freestyle support is a separate RE / protocol effort, out of scope here.
- The Sommelier data + UI surface (generation, favorites, history, ratings, presets, pantry) is brand-agnostic and remains fully functional on Nivona as a recipe notebook.

## [0.72.0] — 2026-05-26

### Fixed (TZ §10 B6 — preference-key write allowlist)
- **`use_weather`, `weather_entity`, and `use_presence` are now writable via `melitta_barista/sommelier/preferences/set`.** They have always been **read** by `ws_generate` (powering the weather and presence context blocks in the LLM prompt), but the write-side allowlist `VALID_PREFERENCE_KEYS` only covered the four `default_*` keys, so the WS API surface couldn't actually configure them. Frontends had to write into the DB out-of-band. Now they're first-class preferences.

### Notes
- This closes the only live backend bug from the TZ's §10 open-issues snapshot. The remaining items in that list are either documentation placeholders (`recipes/list` empty `base_recipes`), explicit deferrals (multi-machine routing, milk catalogue rewrite), or non-issues now (R9 audit, P3 ratings/history, rich-field syrups/toppings).

## [0.71.0] — 2026-05-26

### Added (P8b — R1 slice 2: autofill endpoints + UI modal extension)
- **`melitta_barista/syrups/autofill` and `melitta_barista/toppings/autofill` WS endpoints.** Mirror `/beans/autofill`: take `{brand, variant?, website?, agent_id?}`, call `_structured_call` against an HA conversation agent, return `{raw, parsed, validation_errors, via, schema_version}`. The `parsed` dict is validated by the new shared `AdditiveAutofillResult` pydantic model (`flavor_notes: list[str]`, `composition: str`, `attributes: dict[str, bool]`, `variant: str`). Backed by `DEFAULT_PROMPTS["syrups_autofill"]` / `toppings_autofill` with `{brand}` / `{variant_hint}` / `{website_hint}` placeholders.
- **Additives modal: rich-field block for syrups & toppings** in `melitta-additives.js`. Producer dropdown (loads `melitta_barista/producers/list`), Variant input, Flavor-notes chips (removable), Composition textarea, predefined Attribute chips (`vegan` / `sugar_free` / `lactose_free` / `gluten_free` / `nut_free`). Save sends only the populated fields — partial-patch semantics on the backend keep prior values intact for fields the user didn't touch.
- **"Fill from LLM" button** in the modal. Disabled until the user enters a brand. On success merges the parsed response into the editing state (variant only fills if empty; attributes filtered to `true` values; flavor_notes deduped). Errors stay scoped to a `.autofill-error` banner inside the modal.

### Notes
- Milk rows are intentionally unchanged — the milk catalogue still uses the flat-list `/milk/get|set` shape. Rewriting it to a CRUD catalogue with the same rich fields requires a legacy shim and stays out of scope.
- The new fields are persisted via the existing P8a `<table>/add` / `<table>/update` endpoints; no breaking changes to schemas.

## [0.70.0] — 2026-05-26

### Added (P8a — R1 slice 1: rich-field syrups & toppings catalogue)
- **`syrups` and `toppings` catalogue tables gain `producer_id`, `variant`, `flavor_notes`, `composition`, and `attributes` columns.** Legacy DBs migrated via idempotent `ALTER TABLE` guards inside `_ensure_panel_schema` (extends the P4a pattern). `flavor_notes` is a JSON-encoded list of strings; `attributes` is a JSON-encoded object; both are NULL by default. The existing `brand` column carries over unchanged.
- **`<table>/list` returns the new fields** with JSON values parsed back into Python lists/dicts. Bad JSON in a column returns `None` instead of crashing the handler (defensive fallback).
- **`<table>/add` and `<table>/update`** accept the new fields as optional parameters with voluptuous length/type constraints. Existing partial-patch semantics on `update` (`no_fields` error when nothing changes) are preserved; the new fields count toward the patch.

### Notes
- Mirrors the existing `coffee_beans` rich-metadata shape. The producers table already supports cross-category use, so no producer-table changes are needed.
- UI extensions to the Additives modal (producer dropdown, variant input, flavor-notes chips, attributes chips) and the LLM-backed `/syrups/autofill` / `/toppings/autofill` endpoints are deferred to **P8b**.
- Milk-config rewrite (turning the flat list into a CRUD-able catalogue with the same rich fields) is a separate, larger refactor with a legacy shim for the existing `/milk/get|set` endpoints — scoped out of P8.
- The Sommelier LLM prompt does not yet consume the new fields. Whether to enrich the prompt with brand / flavor_notes / composition is gated on observed recommendation quality — that's an optional future **P8c**.

## [0.69.0] — 2026-05-26

### Added (P7b — R8 slice 2: machine_profile UI)
- **"Profile N" badge in the Sommelier panel header** when the machine reports an active hardware profile. Sourced from `melitta_barista/status`'s `active_profile` field; falls back silently if the integration cannot reach the machine.
- **Preset / favorite / history lists auto-filter to the active profile** by passing `machine_profile_filter` on every list call. Shared entries (`machine_profile IS NULL`) always come through, so nothing disappears when a user switches profiles.
- **"Save as preset" gains an optional "Bind to profile N" checkbox** — visible only when a profile is active, default OFF (shared). Checked → preset is bound to the current machine profile via the P7a `machine_profile` parameter.
- **`sommelier/generate` is auto-tagged** with the active profile so the resulting `generation_sessions` row surfaces under the same filter in History.

### Notes
- R8 is now functionally closed: tagging + filtering work across presets, favorites, history, and new generate sessions. The favorites "Add" path inherits shared semantics (no per-machine binding UI yet — the Manage modal hides per-profile edit because R8 didn't request it for favorites).
- Profile-aware filtering is implicit (no toggle). The TZ §R8 mention of a "Show shared toggle" is deferred — every profile-aware list already includes shared rows, which addresses the common case.

## [0.68.0] — 2026-05-26

### Added (P7a — R8 slice 1: machine_profile tagging, data layer)
- **`machine_profile INTEGER` column on `sommelier_presets`, `favorites`, and `generation_sessions`.** NULL means "shared" (visible across all machine profiles); a specific integer binds the row to that profile slot. Existing rows are retro-flagged shared via the v8 → v9 migration's `ALTER TABLE ... ADD COLUMN` (SQLite leaves the new column NULL for existing rows by default). Row dicts now include `machine_profile`.
- **Optional `machine_profile` parameter** on `melitta_barista/sommelier/presets/add`, `favorites/add`, and `sommelier/generate` (tags the created `generation_sessions` row).
- **Optional `machine_profile_filter` parameter** on `melitta_barista/sommelier/presets/list`, `favorites/list`, and `history/list`. When set to an integer N, the response includes rows where `machine_profile = N` OR `machine_profile IS NULL`. Shared rows always come through.

### Notes
- This is the data-layer slice of TZ §R8. The FE work — surfacing the active profile from `client.active_profile`, choosing a profile on save, filtering the lists by current profile — is **P7b**.
- The `machine_profile` integer here refers to the machine's hardware profile (the same value `client.active_profile` exposes via `melitta_barista/status`), not the Sommelier user-profile concept tracked separately by `sommelier_profiles`.

## [0.67.0] — 2026-05-26

### Added (P6b — schema_version envelope, R10 slice 2)
- **Every `melitta_barista/*` WS response now carries a `schema_version: int` key** alongside its existing fields. `API_VERSION` (from 0.66.0) still tracks the integration-wide surface; `schema_version` is the per-endpoint discriminator that lets consumers pin against an individual endpoint's response shape. All endpoints ship at `schema_version = 1` in this release.
- **Centralised helper `_send_versioned(connection, msg_id, data, *, schema_version=1)`** in `panel_api.py`, imported by `sommelier_api.py` and `__init__.py`. Every `connection.send_result(...)` call in the integration now routes through this helper. Future endpoints should use it instead of `send_result` directly.

### Notes
- Purely additive — existing response keys are unchanged; clients that ignore uf nknown keys (the default for both Lit and HA companion app) keep working without changes. Tests asserting exact response shape were relaxed to ignore `schema_version` via a small `_assert_result` helper in the affected test files.
- TZ §R10's MUST for per-endpoint versioning is now satisfied. Slim list variants and a REST wrapper (§O10.1) stay out of scope until a real consumer asks for them.

## [0.66.0] — 2026-05-26

### Added (P6a — API contract foundation, R10 slice 1)
- **`docs/SOMMELIER_API.md`.** Exhaustive enumeration of every `melitta_barista/*` WebSocket endpoint (~55 entries), organised by namespace, with inputs / outputs / decorators / stability tag. This is now the canonical API contract — bumping `api_version` requires updating this doc. Each endpoint is marked `≤0.65.0` (pre-existing) or `0.66.0` (the new `api/info` itself).
- **`API_VERSION = "1.0"` constant** in `const.py`. Semver: bump **major** on a breaking change to any endpoint's input or output shape; bump **minor** on additive changes (new endpoint, new optional field, new optional response key).
- **`melitta_barista/api/info` WS endpoint.** Non-admin discovery handshake returning `{api_version, integration_version, schema_db_version, endpoints}`. `endpoints` is the domain-prefixed subset of HA's registered WS commands; consumers cross-reference `docs/SOMMELIER_API.md` for per-endpoint details. The integration-version lookup is wrapped in a broad try/except so the handshake never fails.

### Notes
- Per-response `schema_version` envelopes (TZ §R10's MUST) are deferred to **P6b** — a mechanical retrofit across ~55 handlers and their tests.
- Slim list variants and a REST wrapper (TZ §O10.1) stay out of scope until there's a concrete consumer asking for them; HA companion app and Lovelace both speak WS.

## [0.65.0] — 2026-05-26

### Added (P5b — Sommelier presets closing slice + §O7.1)
- **Four built-in presets** seeded on first setup: Morning, After lunch, Work, Guests. Names resolve through i18n (`presets.system.*`), so the select shows them in the user's language. All four ship with `dynamic_occasion=true` (see below), mirroring the existing `_suggestOccasionByTime()` time bands.
- **`dynamic_occasion` flag in the preset payload.** When `true`, `_applyPreset` recomputes `occasion` from the current local time instead of taking the snapshot value — applying "Morning" at 3pm fires the form with `occasion=after_lunch`. System presets default to `true`; user-created presets default to `false` (snapshot semantics).
- **System presets are read-only.** The DB layer raises `ValueError("system_preset_readonly")` for update/delete on `is_system=1` rows; the WS handlers translate that into `send_error("system_preset_readonly", ...)`. The Manage modal hides the rename + delete buttons for built-ins and shows a `(built-in)` badge instead.
- **DB schema v7 → v8.** Adds `is_system` and `dynamic_occasion` columns to `sommelier_presets`. Existing user presets retain `is_system=0` and `dynamic_occasion=0`. Seeding runs idempotently at the end of `async_setup`.

### Fixed (R9)
- `melitta-beans.js:619` rendered "Validation errors:" as a hardcoded literal — the last visible string outside `i18n.js`. It now lives in `common.validation_errors` with English and Russian entries.

## [0.64.0] — 2026-05-26

### Added (P5a — Sommelier presets, R7 slice 1)
- **Named presets for the Sommelier generate form.** Snapshot of `mode`, `preference`, `cup_size`, `moods`, `occasion`, `temperature`, `caffeine_pref`, and `dietary` — applied with one click from the new "Preset" select in the Sommelier header. Save the current form state via "Save as preset"; manage existing entries (rename, edit description, delete) via the new `<melitta-sommelier-presets>` modal.
- **`sommelier_presets` table (DB v6 → v7).** Backed by four `melitta_barista/sommelier/presets/{list,add,update,delete}` WS endpoints (`require_admin`, opaque JSON payload, `preset_id` to avoid the HA WS top-level `id` collision).

### Changed (incidental)
- The pre-existing `melitta_barista/sommelier/presets/list` handler that served the static `coffee_presets.json` bean catalogue was renamed to `melitta_barista/sommelier/bean_presets/list` to free the namespace. No in-tree caller used the old name.

### Notes
- Pantry constraints (`allow_syrups` / `allow_toppings` / `allow_milk`) and per-generation `count` are intentionally **not** snapshotted — pantry tracks catalogue availability and count is a knob, both better picked fresh per generation.
- System defaults, profile binding (R8), and the "dynamic occasion" toggle from §O7.1 are deferred.

## [0.63.0] — 2026-05-26

### Changed (P4b — Pantry, R6 closing slice)
- **The Sommelier AI now reads its pantry directly from the syrups / toppings catalogue** (`available=1`), not from `user_extras`. `ws_generate`, `melitta_barista/sommelier/extras/get`, and the `sommelier_intro` prompt-preview path are all backed by the new `async_get_pantry_extras` helper. Liqueurs and misc/ice still live in `user_extras` and are unaffected.
- **Sommelier UI chip list hides out-of-stock items.** `_loadAvailable` filters by the catalogue's `available` flag, so toggling a syrup off in the Additives panel removes it from the chip picker on the next Sommelier visit. The backend enforces the same filter.
- **`set_available` no longer mirrors into `user_extras`.** The mirror was a P4a bridge so the AI (which read `user_extras` then) would see catalogue toggles. With the AI reading the catalogue directly, the mirror is dead weight and is dropped.

### Migration note
- If your Sommelier suggestions used to draw on syrups/toppings that were stored only in `user_extras` (never added via the Additives panel), re-add them via the Additives panel. They will land in the catalogue with `available=1` and become visible to the AI again.

## [0.62.0] — 2026-05-26

### Added (P4a — Pantry, R6 slice 1)
- **`available` column on the `syrups` / `toppings` panel catalogue tables.** Schema lifted on fresh DBs via `CREATE TABLE`; legacy DBs get the column via an idempotent `PRAGMA table_info`-guarded `ALTER TABLE` inside `_ensure_panel_schema`. Existing rows are retro-flagged in stock (`DEFAULT 1`). The flag is exposed in `melitta_barista/syrups/list` / `toppings/list` responses and patchable via the existing `<table>/update` handler.
- **`melitta_barista/<table>/set_available` WS endpoints** for `syrups` and `toppings`. Resolves the catalogue row by `additive_id`, updates the flag, and mirrors the state into `user_extras` so the Sommelier AI prompt context (which still reads `user_extras` in P4a) reflects pantry state without a separate UI step. The mirror is one-way (catalogue → `user_extras`) and upserts on enable.
- **Inline "in stock" toggle on every syrup / topping row** in the Additives panel. Out-of-stock rows render at 50% opacity; the toggle reads `additives.in_stock` / `additives.out_of_stock` for its tooltip.

### Notes
- This is the first slice of TZ §R6. Beans availability, milk-row toggle, and the Sommelier-side "Show only in-stock items" UX are intentionally out of scope here. Full cutover (Sommelier reads the catalogue directly, `user_extras` retired) is **P4b/P4c**.

## [0.61.0] — 2026-05-25

### Added (frontend, finishes the P3 ratings/history surface)
- **`<melitta-sommelier-history>` modal.** Opened from the new "🕓 History" button in the Sommelier header. Paginated session list (loads `melitta_barista/sommelier/history/list`) with expandable rows: clicking a session inlines its recipes with per-recipe star rating, "Brew again" action (routes through the wizard with `source="generated"` so the user can re-tune extras / cup before brewing), and a tasting note when one is recorded.
- **"Clear history" footer action.** Confirms via `<melitta-confirm>` and calls the P3a `melitta_barista/sommelier/history/clear` endpoint with `keep_favorited=true`. Sessions referenced by favorites are preserved (server-enforced); the returned `{cleared}` count drives the success toast.

### Notes
- Star rating uses the shared `<melitta-star-rating>` component introduced in 0.60.0; ratings written from the history view are immediately reflected because the modal re-loads `history/list` on every open.
- This release closes the P3 surface. Further Sommelier ergonomics (e.g. cross-session recipe search, comparative ratings across capability snapshots) are out of scope.

## [0.60.0] — 2026-05-25

### Added (frontend, consumes P3a ratings backend)
- **`<melitta-star-rating>` shared component** (`www/components/ui/`). Five clickable stars; emits `rate` with the chosen value and `unrate` when the user clicks the currently-active star. Supports a `readonly` mode for view-only contexts. Used in both Generate result cards and the Favorites modal.
- **`<melitta-sommelier-favorites>` modal.** Opened from the new "★ Favorites" button in the Sommelier header. Lists saved favorites with inline rating, optional tasting note (gated by an existing rating, matching the P3a `favorites/update` contract), rename / edit description (inline form), brew (routes through the wizard with `source="favorite"`), and delete (with confirm). Loads `favorites/list` on every open.
- **Star rating inline in Generate result cards.** A rated recipe persists across history reads — `_ratings` is a local optimistic cache layered on top of the server-supplied `rating` field.

### Changed
- **`<melitta-brew-wizard>` accepts `source` ("generated" | "favorite") + `sourceId`.** When `source === "favorite"`, the brew call goes through `melitta_barista/sommelier/favorites/brew` (which increments `brew_count`) instead of `sommelier/brew`. Backward-compat: when unset, defaults to "generated" / `recipe.id`.

### Notes
- History view (`<melitta-sommelier-history>`) and full Sommelier sub-tabs refactor are deferred to **P3c**. The Favorites modal is a pragmatic shortcut that exposes the P3a backend without restructuring the Sommelier tab.
- Tasting notes still require a rating to exist first (P3a constraint). The Favorites modal surfaces this with `favorites.note_needs_rating` hint when the favorite has no rating yet.

## [0.59.0] — 2026-05-25

### Added (backend, foundation for History/Favorites/Ratings UI in P3b)
- **`recipe_ratings` table (DB v5 → v6).** Stores 1..5 star ratings + optional tasting notes, keyed by `(target_id, target_type)` where `target_type ∈ {"generated", "favorite"}`. Lets the same recipe carry a separate "first impression" (on the generated row) and an "after saving" rating (on the favorite copy). Validation: range check via CHECK constraint + Python `ValueError` for defensive depth.
- **`melitta_barista/sommelier/recipe/rate`** and **`recipe/unrate`** WS endpoints. Upsert / delete a rating for any recipe. Voluptuous validation: rating in 1..5; target_type in the two enum values. `require_admin`.
- **`melitta_barista/sommelier/favorites/update`** WS endpoint. Patch a favorite's name, description, or note. Notes route through the unified `recipe_ratings` table (a rating must exist first; the UI is expected to combine the two operations in P3b).
- **`melitta_barista/sommelier/history/clear`** WS endpoint with `keep_favorited` (default `true`) — protects sessions whose recipes are referenced by `favorites.source_recipe_id`. Relies on the existing `ON DELETE CASCADE` between `generation_sessions` and `generated_recipes` (`PRAGMA foreign_keys=ON` already set in `async_setup`). Returns `{cleared: <count>}`.
- **`async_list_favorites`, `async_get_favorite`, `async_list_history`, and `async_get_recipe` now expose `rating` + `note`** via a `LEFT JOIN recipe_ratings`. Both `target_type='favorite'` and `target_type='generated'` JOINs supported. Recipes without ratings return `null` for both fields.

### Notes
- Frontend components (favorites view, history view, `<melitta-star-rating>`) are out of scope here — P3b will consume these endpoints.
- The `brew_count` regression (wizard path calls `/sommelier/brew` instead of `/favorites/brew`, so the favorite's `brew_count` never increments after the initial add) is also deferred to P3b — it requires wizard-level wiring that depends on the favorites view UX.

## [0.58.0] — 2026-05-25

### Added
- **`<melitta-brew-wizard>` component (R3).** Pre/during/post-brew wizard opened from "Brew this" in the Sommelier panel. The pre phase lists user prep steps (cup choice, ice, additive measurement) and the chosen cup type. The during phase fires the BLE brew, animates a progress bar driven by an estimated duration, and polls `melitta_barista/status` every 2 s to auto-advance when the machine returns to READY. The post phase lists finishing-touch steps and the recipe's `extras.instruction` text. Cancel / "I'm done" buttons keep the wizard usable in offline / no-poll modes.
- **`RecipeStep.phase` field** (`Literal["pre", "during", "post"]`, default `"during"`). LLM is now explicitly instructed to phase-tag each step; the wizard splits steps by this field. Recipes without phase fields (legacy or LLM oversight) all render as during-brew steps, matching prior behaviour.
- **Estimated brew duration heuristic** (`estimateBrewSeconds(recipe)` in `melitta-brew-wizard.js`). Frontend-side formula: `8 s warmup + portion_ml / 50 × 5 s` per phase. Conservative; drives the progress bar saturation at 95 % and the manual-finish-button timeout (`estimated + 30 s`).

### Changed
- **Sommelier "Brew this" no longer fires `melitta_barista/sommelier/brew` directly.** Instead it opens the wizard, which orchestrates the brew call when the user clicks "Start brewing" in the pre phase. The user-facing latency between click and machine starting is roughly the same; the wizard adds explicit phases and the option to back out before any BLE write fires.
- **`ws_favorites_add` now stores `machine_phases`** alongside legacy `component1`/`component2` (closes a pre-existing bug where `ws_favorites_brew` read `machine_phases` but `ws_favorites_add` only stored the old shape).

### Notes
- WS status pushing is NOT in scope — the wizard polls `melitta_barista/status` instead. A future P2c / P3+ may introduce a proper push subscription if poll-latency becomes a UX bottleneck.
- Sequential per-phase brewing with explicit user-action pauses between machine phases is deferred to **P2c**. For multi-phase recipes today, the BLE protocol still fires both components in a single `brew_freestyle` call (the machine sequences them internally without exposing the gap to the host).
- TTS / voice-prompted wizard steps are explicitly out of scope.

## [0.57.0] — 2026-05-25

### Changed (data-model migration)
- **`GeneratedRecipe.component1` + `component2` replaced by `machine_phases: list[MachinePhase]`** (length 1..2). Each `MachinePhase` carries a `component: RecipeComponent` and a `user_action_before: list[RecipeStep]` (always empty in P2a; populated by the Brewing Wizard in P2b). The pydantic model change automatically propagates into the LLM-prompt JSON Schema and the validation/retry loop.
- **DB schema v4 → v5.** New `machine_phases TEXT` column on `generated_recipes` and `favorites`. Migration populates the new column from existing `component1`/`component2` via SQLite JSON1 (`json_array`/`json_object`). Old columns stay NOT NULL for cross-version readability; new rows write synthesized placeholders. Physical column drop is a P3+ housekeeping task.
- **`_brew_recipe_components`** now takes `phases: list[dict]` instead of `comp1`/`comp2` kwargs. The BLE call (`client.brew_freestyle(component1=..., component2=...)`) is unchanged — the helper unpacks the first two phases and synthesizes a `"none"`-process component2 for single-phase recipes. The `portion // 5` conversion and `blend`-alternation between components are preserved.
- **LLM prompt:** example JSON, rules block, and capability-instruction text reference `machine_phases` instead of `component1/2`. Single-phase brews are encouraged by default; a second phase is added only when a single-phase brew can't achieve the result.

### UI
- **`melitta-sommelier.js`** iterates `r.machine_phases` to render per-phase chips. A fallback to `r.component1`/`r.component2` for legacy WS responses is kept until P2b.

### Notes
- BLE-protocol layer (`client.brew_freestyle` signature) is untouched in P2a. Sequential brewing with explicit user-action pauses between phases is the Brewing Wizard's job (P2b), not the BLE layer's.
- Read path for favorites / history synthesizes `machine_phases` from `component1`/`component2` for legacy rows; it still returns `component1`/`component2` for backwards-compat readers (the frontend keeps its fallback).
- 19 new tests: `test_machine_phases.py` (7 on the pydantic model) + updates to `test_ai_recipes.py` / `test_sommelier_db.py` / `test_capabilities_db.py`.

## [0.56.0] — 2026-05-25

### Added
- **Capability-driven LLM prompt (R4).** `_build_prompt` now accepts a `LiveCapabilities` object (from P1a) and emits the `## Machine Capabilities` section from the connected machine's actual supported set. Explicit instruction tells the LLM to ignore JSON-schema values not listed in this section. `ws_generate` fetches caps from the DB cache, falls back to live-derive, then to `None` (legacy universal block).
- **Per-request `agent_id` override (B7).** `melitta_barista/sommelier/generate` WS now accepts an optional `agent_id` field; `_resolve_agent_id` is the single source of truth (msg.override > settings > HA default).
- **Optional `entry_id` for `prompts/preview`.** Capability-aware prompt preview for development.

### Changed
- **Pydantic is now a mandatory dependency (B8).** `pydantic>=2.0` added to `manifest.json`. The `try/except ImportError` soft-degrade path is removed; `_PYDANTIC_OK` flag retired; `_schema_for` and `_validate_parsed` no longer guard against missing pydantic. In HA's runtime, pydantic v2 is always available — the degrade path was dead code.
- **Eager `sommelier_db` initialization in `async_setup_entry`.** Fixes the P1a probe-on-connect caveat: capabilities cache is now populated on the very first handshake rather than only after a panel open.

### UI
- **`melitta-sommelier.js` capability-aware temperature chips.** Chips for `hot` / `iced` dim and disable when not supported by the connected machine. Tooltip ("Not supported by this machine" / "Не поддерживается этой машиной") explains why. New state field `_capabilities` populated via `melitta_barista/capabilities/get` at mount.

### Notes
- Dynamic-per-request pydantic models (`Literal[*supported_processes]`) explicitly deferred: the JSON schema still enumerates the universal set, but the Machine Capabilities section explicitly instructs the LLM to ignore schema values not listed. Pragmatic — re-evaluate if LLM compliance turns out poor.
- Cup-size / mood / occasion / caffeine / dietary chips are UI-only conventions (no direct machine mapping) — not gated against capabilities.

## [0.55.0] — 2026-05-25

### Added
- **`LiveCapabilities` data model** (`custom_components/melitta_barista/capabilities.py`) — typed view of machine capabilities (supported processes / intensities / aromas / temperatures / shots, per-process portion limits, forbidden combinations). Frozen dataclass with `to_json()` / `from_json()` round-trip; rejects unsupported `schema_version` early.
- **`machine_capabilities` SQLite table** (sommelier DB schema v3 → v4). Cached per `entry_id` with `probed_at` UTC timestamp. New `async_get_capabilities(entry_id)` / `async_save_capabilities(entry_id, json_payload)` methods on `SommelierDB`.
- **`derive_capabilities(client)` builder** — produces `LiveCapabilities` from a client's static brand profile + `const.py` enum maps. `strength_levels=3` → center three intensities (`mild/medium/strong`); `strength_levels=5` → all five. `has_aroma_balance=False` → only `standard` aroma. Per-process portion limits use a global default (`{min: 0, max: 250, step: 5}`) for P1a.
- **Probe-on-connect hook** — `_make_capabilities_probe_callback` factory in `__init__.py` wired via `client.add_connection_callback`; on a successful handshake it derives + saves capabilities. Errors during derive / save are swallowed and logged.
- **`melitta_barista/capabilities/get` WebSocket endpoint** — returns cached blob with `source: "cache"`, or falls back to on-the-fly derive with `source: "derive"`, or `send_error` if neither is possible. Corrupt or future-schema cached payloads are gracefully detected and fall through to the live-derive path (regression test included).

### Notes (P1a scope)
- No new BLE round-trips. `forbidden_combinations` is always `[]`; real values arrive when protocol observation produces them.
- **Known caveat:** `sommelier_db` is initialized lazily on the first WS call — at `async_setup_entry` time it is usually `None`, so the probe-on-connect callback silently no-ops on a fresh setup and the cache is populated only after the panel opens. The fallback-to-derive path in the WS endpoint covers this transparently. Eager DB initialization is deferred to P1b (or a follow-up hotfix).
- LLM-prompt rewrite (R4 prompt section), B7 (agent_id override in `/generate`), B8 (pydantic mandatory dep), UI gating, and per-process portion limits are explicitly out of scope — see `docs/SOMMELIER_TZ_DRAFT.md` §13 / §14.

## [0.54.1] — 2026-05-25

### Changed
- **HACS download counter enabled.** `hacs.json` now declares `zip_release: true` + `filename: melitta_barista.zip`. New `.github/workflows/release.yml` builds a release zip and uploads it as an asset on every published GitHub Release. Previously HACS fell back to the GitHub Contents API (which doesn't increment any download counter), so the badge in HACS UI always showed 0 / "unknown". Existing installs are unaffected — HACS will simply pull the zip on next update instead of fetching files individually. Old releases (pre-0.54.1) still have no asset and will not retroactively gain a counter; only v0.54.1+ will count.

## [0.54.0] — 2026-05-25

### Added
- **`<melitta-confirm>` shared dialog component** — promise-based replacement for native `window.confirm()`. All deletion dialogs in Beans / Add-ins now use it with destructive-styling.
- **`design-tokens.js` + `sharedStyles` export from `lit-base.js`** — spacing scale, radius, focus-ring tokens for uniform component styling. Foundation for the wider design-system work in upcoming P1–P5 plans.
- **`<melitta-system>` container** with sub-tabs **Status / Settings / Diagnostics / Machine recipes** — collapses what used to be four top-level navigation buttons into one.

### Changed
- **Top tabs reduced to four** in new order: **Sommelier / Beans / Add-ins / System**. Sommelier becomes the primary (first) tab; everything machine-side / configuration / diagnostic lives behind a single "System" tab in last position.
- **Hopper-assignment flash messages** are now localized through `i18n.js` (en + ru) — previously the strings were hardcoded in Russian regardless of the user's HA language.
- **LLM autofill `via:` debug info** moved into a collapsed `<details>` block — production UI no longer leaks the agent backend name as a top-level label on the bean modal.

### Removed
- Native `window.confirm()` from `melitta-beans.js` (2 sites) and `melitta-additives.js` (1 site).
- `tabs.status`, `tabs.diagnostics`, `tabs.recipes`, `tabs.settings` i18n keys (replaced by `tabs.system` + `system.subtabs.*`).

### Notes
- No backend, BLE, LLM, or schema changes — pure frontend refactor. First plan in the P0–P5 series.

## [0.53.4] — 2026-05-24

### Changed
- **Migrated AES from `pycryptodome` to `cryptography` (pyca).** Both AES-CBC call sites (`protocol._derive_rc4_key`, `brands/melitta._derive_rc4_key`) now use `cryptography.hazmat.primitives.ciphers`. Ciphertext bytes are bit-identical to the previous implementation (verified against the pycryptodome reference). Dependency change: `pycryptodome>=3.0.0` → `cryptography>=41.0.0`. `cryptography` is already a transitive dependency of Home Assistant core, so installed footprint shrinks slightly.

### Fixed
- **Bandit `B413` and 5×`B608` warnings.** B413 (PyCrypto deprecation) is now moot after the cryptography migration. B608 (SQL injection) findings on `panel_api.py` were false positives — column names come from a literal whitelist in the same function, and `{table}` is a closure-captured string literal (`"producers"`, `"syrups"`, `"toppings"`). Annotated with `# nosec B608` plus a comment explaining the invariant. The lint job now passes end-to-end.

## [0.53.3] — 2026-05-24

### Fixed
- **CI green again.** Three classes of breakage that piled up since 0.53.0:
  - **Hassfest translations rejected `<machine>` placeholders** in `clock_entity_migration.description` (parsed as HTML) — replaced with plain `MACHINE` across `strings.json` and 29 translation files.
  - **Hassfest rejected `target.device` filter** on the `sync_clock` service (HA no longer supports device filters on `target` since the validator started calling `raise_on_target_device_filter`). Moved to an optional `fields.device_id` with a proper `device` selector; behavior is unchanged (omit the field to sync all configured machines, same as `repair_connection`).
  - **Tests workflow missed `aiosqlite`** — `tests/test_sommelier_db.py` and `tests/test_review_fixes.py` failed at collection. Added it to the test job's pip install line. `aiosqlite` was already declared in `manifest.json` requirements; only the CI runner needed it.
- **Ruff lint cleanup:** dropped unused `datetime.time` import in `__init__.py`, unused `async_generate_recipes` import in `sommelier_api.py`, and split two `;`-joined statements in `button.py` (E702).

## [0.53.2] — 2026-05-22

### Fixed
- **Recorder warning + DB bloat from oversized select attributes** (#13). The Profile select exposes the full DirectKey recipe table (`directkey_recipes`) and the Recipe select the full base-recipe table (`recipes`) live for the companion card/app — but these exceed the recorder's 16 KB per-state attribute cap, triggering `State attributes ... exceed maximum size` warnings and DB performance degradation. Both bulk attributes are now marked `_unrecorded_attributes`, so the recorder skips them while the live state attribute is preserved — the card and app keep working unchanged, and the small per-recipe / `active_profile` fields stay in history.

## [0.53.1] — 2026-05-22

### Fixed
- **False `pairing_wedged` repair when the machine is powered off** (issue #12). The reconnect loop counted every failed connect toward the wedge threshold regardless of whether the device was actually advertising. Turning the machine off between uses (a common pattern) racked up 5 consecutive failures and raised a bogus repair, plus spammed the log with hundreds of "Connection failed" errors. The loop now consults `bluetooth.async_address_present`: a device that is not advertising is treated as powered off / out of range — the connect attempt is skipped, the wedge counter is cleared, and the loop waits quietly for the next advertisement. A genuinely wedged device keeps advertising, so real wedges are still detected and recovered.

## [0.53.0] — 2026-05-21

### Added
- **Serial number sensor** (`sensor.<machine>_serial`) — read once on connect via the `HL` command (20-byte ASCII response). Confidence 0.95 from the Nivona protocol spec; size matches Melitta's frame registration, so the same opcode is expected to work across both brands.
- **BLE frame log in diagnostics** — `diagnostics.py` now exposes two new sections:
  - `ble_trace.recent_frames_raw` — last 100 raw notifications (pre-decryption hex preview, captured on every BLE event by `ble_client._on_notification`).
  - `ble_trace.frame_log_decoded` — last 200 decoded frames (post-RC4 payloads), captured by `protocol._dispatch_frame`. Useful for inspecting `HF` (16 B) / `HQ` (15 B) / `HP` (14 B) — three opcodes whose payload semantics remain unresolved across all public sources.
- DEBUG log line `[FRAME-UNH] cmd=X len=N hex=...` for any decoded frame the integration does not actively handle (i.e. not `HX`, not `HU`, not a response to a pending request). Activated via the standard HA "Enable debug logging" toggle on the integration page.

### Changed
- `device.serial` is now included in the diagnostics download.

## [0.52.0] — 2026-05-21

### Added
- New `time.<machine>_clock` entity — display and set the machine RTC directly from HA.
- New service `melitta_barista.sync_clock` — push HA local time to the machine on demand.
- Auto-sync coordinator: writes the machine clock on BLE reconnect (with 12 h throttle) and once per day at a configurable time (default 03:17).
- Options Flow → Advanced: `auto_sync_clock` (toggle), `auto_sync_drift_minutes` (skip threshold), `auto_sync_daily_time` (HH:MM).

### Changed
- `docs/PROTOCOL.md` clock setting notes filled in with verified semantics.

### Removed (BREAKING)
- `number.<machine>_clock` and `number.<machine>_clock_send` (introduced in 0.20.0). They were two writable sliders for what is really a read-only / write-only pair. Migration: use the new `time` entity for manual changes, or the `sync_clock` service for automations. A Repair card surfaces on upgrade.

## [0.51.0] — 2026-05-15 — Pairing recovery — GA

Stable release of the pairing-recovery work that ran through beta.1
through beta.7. Real-device validated: the Force re-pair (hard) flow
now resolves the issue #10 wedge end-to-end as long as the user
puts the coffee machine into pairing mode before pressing Submit.

> **Required ESPHome action**: pull the latest `esphome/ble-proxy-xiao-*.yaml`
> from this repo and flash via the ESPHome dashboard. The recovery
> flow depends on three actions that ship in the YAML:
> `clear_ble_bonds`, `disconnect_ble_peer`, and the `factory_reset`
> button. Without a reflash, the integration falls back to a partial
> recovery path.

### Summary of what made it into 0.51.0

- **Layered recovery** for the issue #10 wedge:
  - Settle delay between `pair=False` fail and `pair=True` so the ESP
    has time to release the BLE socket (beta.1).
  - `disconnect()` resets `_paired` (beta.1).
  - Counter for `_consecutive_connect_failures`; auto-trigger of the
    repair routine after 5 consecutive failures (beta.1).
  - Soft repair: reload the ESPHome ConfigEntry to evict the cached
    `BLEDevice` from `habluetooth._previous_service_info` (beta.1).
  - `melitta_barista.repair_connection` service for manual trigger
    (beta.1).
  - Options Flow → **Repair connection** menu entry (beta.2).
  - `clear_ble_bonds` action in `esphome/ble-proxy-xiao-*.yaml` to
    wipe the ESP NVS bond table (beta.3).
  - Robust proxy-entry matcher: tries `entry.unique_id`,
    `entry.data["bluetooth_mac_address"]`, `device_info.bluetooth_mac_address`,
    `device_info.mac_address`, and `device_info.name` (beta.4 + beta.5).
    The critical fix in beta.5: ESP32 chips have separate WiFi and
    BLE MACs (BT = WiFi + 2); we were comparing the wrong one.
  - Options Flow → **Force re-pair (hard)** menu entry — wipes ESP
    bond, surgical GAP disconnect of the peer, reloads the proxy
    entry, and re-arms the reconnect loop (beta.4).
  - `disconnect_ble_peer` action in the proxy YAML to drop a stuck
    `state: ESTABLISHED` connection slot (beta.6).
  - UI strings now spell out the manual pairing-mode step
    everywhere recovery is referenced (beta.7).
- **Pairing-wedged Repair Issue** in HA UI with a learn-more link
  to issue #10 and a 3-step recovery list. Auto-cleared on the next
  successful connect.
- **Best-practice ESPHome YAML extras** carried over from the
  official `esphome/bluetooth-proxies` reference: `factory_reset`
  button (nuke the whole NVS), `safe_mode` button (recovery boot),
  `BLE bonds` text sensor (live count from
  `esp_ble_get_bond_device_num`), `min_version: 2025.8.0`,
  `esp32_ble.max_connections` raised to match `connection_slots+1`.
- **Tests**: `tests/test_pairing_recovery.py` covers the settle
  delay, disconnect hygiene, counter increment/reset, repair
  callback firing at threshold, threshold=0 off switch, missing
  callback safety, public callback API, and all four Options Flow
  abort paths (repair done / partial / no-action / failed). **759
  total tests passing**.
- **Documentation**: README now has an `ESPHome BLE proxy
  (recommended transport)` section listing the YAML reference and
  the four buttons it provides, plus a `BLE pairing recovery`
  section walking through the three escalating recovery paths.
  Pairing instructions in `Step 3` are updated to spell out that
  pairing mode is a one-time step per central.

### Migration / upgrade notes

If you're coming from any `0.51.0-beta.*`: nothing to change beyond
the manifest version bump. If you're coming from 0.50.x: pull the
latest `esphome/ble-proxy-xiao-*.yaml` and reflash your proxy as
described above. Without it, Force re-pair (hard) and the
`melitta_barista.repair_connection` service will fall back to the
soft path (reload ESPHome entry only) — that's enough for cache
eviction but does not wipe the ESP NVS bond.

## [0.51.0-beta.7] — 2026-05-14 — Pairing-mode requirement documented

Real-device beta.6 testing surfaced the remaining piece: Melitta
firmware **requires the machine to be in explicit pairing mode**
(menu-activated) before it accepts SMP from a new BLE central. Even
with the ESP completely clean (no bond, no stuck slot, fresh BLEDevice
cache), the machine answers every SMP exchange with `auth fail
reason=82` until you put it into pairing mode via its UI. After a
single successful pair the bond persists on both sides — pairing
mode is not needed for subsequent reconnects.

This isn't a code bug, but the integration was silent about it.
beta.7 surfaces the requirement in every recovery message and in the
repair issue's UI.

### Changed

- `repair`, `full_pair`, and the issue `pairing_wedged` descriptions
  now spell out the pairing-mode step (en + ru, plus the other 27
  locales carrying the en text as placeholder).
- `full_pair_done` abort text now says "IMPORTANT: now put the
  machine into pairing mode within 1 minute" so the user knows the
  next move.
- `pairing_wedged` issue body lists the full 3-step recovery:
  pairing mode on the machine → call repair_connection → bond
  persists, done.

## [0.51.0-beta.6] — 2026-05-14 — Surgical GAP disconnect on stuck slot

Production log on beta.5 showed `auth fail reason=82` (SMP rejection
from the machine) **continuing** even after `clear_ble_bonds` wiped
both ESP NVS bonds. The bluetooth_proxy connection slot then sits in
`state: ESTABLISHED` and the next line in the log is
`Connection request ignored, state: ESTABLISHED` — every subsequent
client-side connect is dropped on the floor.

Wiping the bond table is necessary but not sufficient. We also need
to drop the half-closed GAP link so the next pair=True actually
opens a new SMP exchange.

### Added

- New ESPHome action `disconnect_ble_peer` in both
  `esphome/ble-proxy-xiao-c6.yaml` and `esphome/ble-proxy-xiao-s3.yaml`.
  Takes a `peer_mac` string variable and calls
  `esp_ble_gap_disconnect(bd_addr)` on it. Logs the API return code.
- `_async_force_repair` now calls
  `esphome.<proxy>_disconnect_ble_peer` with the machine's MAC
  immediately after `clear_ble_bonds`. New result key
  `peer_disconnected` indicates whether the GAP-disconnect ran.

### What this fixes in the user-visible flow

Before beta.6, after issuing "Force re-pair" you would see in the ESP
log:
```
[ble_bonds] Removed 2 bonded device(s)
... auth fail reason=82
[bluetooth_proxy] Connection request ignored, state: ESTABLISHED
```
… in a tight loop. After beta.6 (with the new YAML action flashed):
```
[ble_bonds] Removed 2 bonded device(s)
[ble_disconnect] GAP disconnect F1:2C:72:3F:75:ED -> 0
... clean reconnect with fresh SMP
```

### Note for users hit by issue #10

If the machine ALSO holds a stale bond (which the log above suggests),
clearing the ESP side alone isn't enough — the machine refuses every
new SMP request because its remembered LTK doesn't match what we
present. Look in the machine menu for **Settings → Bluetooth →
Disconnect / Reset connection** to forget its side. Some Melitta TS
firmwares require a power-cycle of the machine after that for the
state to actually persist.

## [0.51.0-beta.5] — 2026-05-14 — Proxy matcher: use BT MAC (not WiFi MAC)

### Fixed

beta.4's robust matcher still missed every proxy in the wild because
of a subtle ESP32 hardware detail: **every ESP32 has separate WiFi
and Bluetooth MAC addresses (BT = base + 2)**. The scanner's
`source` field is the BT MAC. ESPHome's `device_info.mac_address`
and `entry.unique_id`, however, are the WiFi MAC. So the matcher
compared two MACs that were always different by a fixed offset and
never lined up.

The matcher now also checks:
- `entry.runtime_data.device_info.bluetooth_mac_address` — the
  ESPHome-reported BT MAC at runtime.
- `entry.data["bluetooth_mac_address"]` — the value ESPHome
  persists at discovery/reconfigure time (manager.py:563-567 in
  HA core), covers the case where the proxy entry is mid-setup
  and runtime_data isn't populated yet.

Verified against Home Assistant developer docs (`scanner.source`
is documented as "source MAC address") via context7. Confirmed
no public API exposes a scanner → config_entry_id reverse lookup;
matching by MAC keys is the supported pattern.

## [0.51.0-beta.4] — 2026-05-14 — Force re-pair option + robust proxy matcher

### Added — Options Flow "Force re-pair (hard)"

A second menu entry under Configure that does, in order:

1. Disconnect the Melitta client.
2. Find the ESPHome proxy ConfigEntry that owns the scanner for this peer.
3. Call the `esphome.<proxy_name>_clear_ble_bonds` service if it exists
   (i.e. the user has wired the `clear_ble_bonds` action from
   `esphome/ble-proxy-xiao-c6.yaml` — beta.3 introduced this).
4. Reload the proxy ConfigEntry (evicts HA-side cached BLEDevice).
5. Re-arm the reconnect loop.

5 localised abort outcomes: `full_pair_done`, `full_pair_partial`,
`full_pair_no_action`, `full_pair_local_only`, `full_pair_failed`.

### Fixed — Proxy-entry matcher kept missing valid proxies

`_find_proxy_entry_for_address` used to compare `scanner.source` only
against `entry.unique_id`. When the ESPHome entry was added via zeroconf
discovery (or reconfigured later) the `unique_id` could drift from the
proxy's actual MAC, and the integration would return None even though
the ESPHome proxy clearly was advertising the machine. Result: every
Repair / Force re-pair call fell back to the local-adapter path with the
"No ESPHome proxy found" abort, even though one existed.

The matcher now compares the (normalised) scanner source against three
keys per ESPHome entry: `entry.unique_id`,
`entry.runtime_data.device_info.mac_address`, and
`entry.runtime_data.device_info.name`. Also logs the source UUID and the
candidate count at DEBUG so a future mismatch can be diagnosed without
a code change.

### Tests

5 new tests in `tests/test_pairing_recovery.py` for the Force re-pair
abort paths (done / partial / no-action / local-only / failed). 759
total passing.

## [0.51.0-beta.3] — 2026-05-14 — ESP-side bond clearing recipe

beta.1 and beta.2 reload the ESPHome scanner to evict the **HA-side**
cached `BLEDevice`. That fixes the wedge when the cache points at a
dead `source` UUID — but it does NOT touch the **ESP-side bond
table** (LTK stored in NVS flash on the proxy). If the ESP firmware
holds a stale bond key and the machine reset its internal SMP state,
the proxy keeps presenting an LTK the machine refuses to acknowledge,
and every `pair=True` lands on the same rejection.

`client.unpair()` only fixes that when the ESP firmware was built
with the unpair feature flag. Many community-built proxies don't
have it, so the call returns `BluetoothConnectionDroppedError` and
the bond stays forever.

### Added

- `esphome/ble-proxy-xiao-c6.yaml` now ships an `api.actions:` block
  with a `clear_ble_bonds` action that calls
  `esp_ble_remove_bond_device` for every entry in the ESP bond
  table. After flashing the proxy, HA exposes the action as the
  service `esphome.<proxy_name>_clear_ble_bonds`. Calling it once
  resets the NVS bond table; the next `pair=True` triggers a fresh
  SMP exchange and the machine creates a new bond from scratch.

### Changed

- `_try_unpair` now logs a WARNING (with concrete service name) when
  `client.unpair()` fails on the ESPHome path, pointing users at the
  `clear_ble_bonds` workaround instead of just hiding the failure in
  DEBUG.

### Recovery workflow when handshake stays wedged

If the integration's auto-recovery / `repair_connection` does not
fix the red-indicator state, the bond on the ESP is the next thing
to clear:

1. Update your ESPHome proxy YAML with the `clear_ble_bonds` action
   from `esphome/ble-proxy-xiao-c6.yaml` (api → actions block).
2. Flash the proxy (OTA from the ESPHome dashboard is fine).
3. Developer Tools → Services →
   `esphome.<your_proxy_name>_clear_ble_bonds` → Call.
4. Settings → Devices & Services → Melitta entry → Configure →
   Repair connection → Submit.

Step 3 wipes the NVS bond on the ESP; step 4 evicts the cached
BLEDevice and forces our `_connect_impl` to start from `pair=False`
(which now fails fast because there is no bond) then escalate to
`pair=True`, this time provoking a fresh SMP exchange.

## [0.51.0-beta.2] — 2026-05-14 — Repair step in Options Flow

Builds on beta.1. Same recovery routine, now also exposed as a UI
button — no need to remember the service name.

### Added

- "Repair connection" entry in the integration's Options Flow menu
  (Configure → Repair connection → Submit). Calls the same
  `_async_repair_pairing` routine that the service and the auto-
  trigger use. Three abort outcomes with localised messages:
  `repair_proxy_reloaded` (an ESPHome entry was reloaded),
  `repair_local_reconnect` (no proxy found — fell back to a local
  disconnect + advertisement wait), `repair_failed` (the routine
  raised — see HA logs).
- 4 new tests in `tests/test_pairing_recovery.py` covering the three
  abort paths and the initial form display.

### Translations

`step.repair` and `abort.repair_*` blocks added to all 29 locale
files (en + ru real translations; 27 placeholders carry the EN text).

## [0.51.0-beta.1] — 2026-05-14 — Pairing recovery (PRE-RELEASE)

Pre-release. Must be installed explicitly from HACS by toggling
"Show beta versions" on the integration page. Targets issue #10:
after long BLE silence the encrypted HU handshake gets stuck, the
machine displays a red Bluetooth indicator, and the only known
recovery used to be removing and re-adding the integration via UI.

This release adds a 3-layer fix; each layer is independent so partial
backports work.

### Root cause (full write-up: see `docs/PAIRING.md` after this commit)

habluetooth's `BaseHaRemoteScanner._previous_service_info` caches the
`BLEDevice` instance per peer address with a frozen
`details["source"]` / `details["address_type"]`. After long quiet
periods the cached `source` can point at a dead scanner UUID (e.g.
the ESP proxy reconnected to HA between sessions), or the address
type can drift after the machine resets its bond. Every reconnect
attempt then hands `establish_connection` that stale BLEDevice, the
HU response never finds its way back, and the machine displays red.

`hass.config_entries.async_reload(melitta_entry)` does NOT clear that
cache (the scanner lives on the **ESPHome** entry, not ours).
Deleting the integration entry happens to work because by the time
the user finishes the config flow, the long pause has caused
`_previous_service_info[address]` to expire on its own — the next
advertisement then builds a fresh BLEDevice with current `source` /
`address_type`.

### Added — Layer 3 (root-cause recovery)

- `melitta_barista.repair_connection` service. Walks every melitta
  config entry, finds the ESPHome config entry that owns the proxy
  scanner for that peer (via `bluetooth.async_scanner_devices_by_address`
  and matching `scanner.source` against `ConfigEntry.unique_id`), and
  reloads the ESPHome entry. The reload unregisters the scanner,
  which is the only HA-public path that evicts the cached BLEDevice.
  The next advertisement builds a fresh one and the next `pair=True`
  succeeds in ~1 s.
- Automatic recovery: after `DEFAULT_REPAIR_AFTER_FAILURES = 5`
  consecutive failed `connect()` calls the reconnect loop calls the
  same routine without user action. Counter resets on every successful
  connect; threshold can be set to 0 to disable (useful for debugging
  the underlying transport).
- Repair issue (`pairing_wedged_<address>`) raised at the same
  threshold so the user gets a UI card explaining what happened and
  pointing at issue #10 for logs. Auto-cleared on the next successful
  connect.
- New constants in `const.py`: `DEFAULT_PAIR_SETTLE_DELAY = 2.0`,
  `DEFAULT_REPAIR_AFTER_FAILURES = 5`.

### Added — Layer 1 (paint-the-bike-shed timing fix)

- 2-second settle delay in `_connect_impl` between a failed
  `pair=False` handshake and the next `pair=True` attempt, and again
  between `_try_unpair()` and the final `pair=True`. Without this gap
  the ESP proxy / BlueZ does not always release the previous BLE
  socket before we re-pair, manifesting as the 60-second
  `TimeoutAPIError waiting for BluetoothDevicePairingResponse` users
  see in logs. Configurable via the new `pair_settle_delay` ctor arg.

### Added — Layer 2 (hygiene)

- `disconnect()` now resets `self._paired = False`. Field was tracked
  on connect but never cleared — kept the bond-state mental model
  inconsistent across reconnects.

### Fixed

- Reconnect-loop now tracks `_consecutive_connect_failures` and
  resets it on every successful `connect()`. Surfaces as a public
  property `consecutive_connect_failures` for diagnostics.

### Tests

- `tests/test_pairing_recovery.py` — 10 new tests covering the settle
  delay invariant (no sleep on success, sleep between attempts on
  failure), disconnect hygiene, counter increment / reset, callback
  firing exactly at threshold, threshold=0 off switch, missing
  callback not crashing the loop, and the public callback API.

### Known limitations

- The recovery does not auto-tune itself: if the ESPHome proxy keeps
  re-acquiring stale state quickly (e.g. flaky power), the user will
  see repeated reload spikes. The `repair_after_failures` knob is
  exposed for diagnostics but not yet wired through Options Flow.
- The repair routine assumes one ESPHome entry per peer address. A
  setup with multiple proxies all hearing the same machine will only
  reload the first matching entry per cycle.
- No `melitta_barista.repair_connection` target selector in the
  services dialog yet — the service applies to every melitta entry
  it finds.

## [0.50.2] — 2026-05-14 — hassfest validation fixes

Closes the three findings raised by the nightly `validate-hassfest`
CI job (these were broken before 0.50.1 — the audit didn't surface
them because the agents reviewed source, not CI logs).

### Fixed

- **`strings.json` + 29 translation files**: removed the top-level
  `"brand": {melitta, nivona}` block. HA's translations schema does
  not allow a top-level `brand` key, so every nightly hassfest run
  was failing. The block was dead code anyway — no
  `translation_key="brand"` lookup exists in the integration.
- **`manifest.json`**: declared `http` in `dependencies` since
  `__init__.py:131` calls `hass.http.async_register_static_paths()`
  to mount the panel SPA assets.

## [0.50.1] — 2026-05-14 — Code review: critical security + crash fixes

Closes the full Critical list, all Important findings (including
the BLE test gaps and the i18n / enum-ID rendering), and the
Minor pack from the v0.50.0 code review. 740 tests passing
(was 721).

### Security / authorization

- Admin guard on every mutating WebSocket command in panel_api.py and
  sommelier_api.py (31 handlers in total) plus sensitive reads
  (diagnostics, diagnostics/llm_calls, prompts/list, prompts/preview).
  `require_admin=True` on the panel registration only hides the
  sidebar entry — without these guards, any authenticated household
  user could change the system prompt template, the LLM agent
  setting, or physically start a brew via `sommelier/brew`.
- `safeHttpUrl()` for the producer website link in melitta-beans.js so
  a `javascript:`-scheme URL stored in the producers table cannot
  execute when the row is rendered. `rel="noopener noreferrer"`
  added on the `target="_blank"` link.
- Allowlist for `sommelier/settings/set` and `sommelier/preferences/set`
  keys via `vol.In(...)`. Previously a caller could overwrite the
  shared `settings.schema_version` row and break future migrations.
- WS error responses now log full exception traces server-side and
  return a static message to the panel — SQLite paths and
  conversation-integration error text no longer leak via WS errors
  for /producers/add, /beans/autofill, /sommelier/generate,
  /sommelier/brew, /sommelier/favorites/brew, /sommelier/presets/list.

### Correctness

- `sommelier/profiles/activate` no longer crashes. The handler called
  `db.async_activate_profile()` which never existed; renamed to the
  actual `async_set_active_profile()`. The DB method now returns
  `bool` so the not-found path is reported correctly to the panel.
- `ws_profiles_add`: the old code called the DB method with kwargs
  `name=..., preferences=...` that the method never accepted — every
  add-profile call raised TypeError. The handler now builds a single
  data dict so the DB row + the nested preferences both land in
  storage.
- Schema migration: SCHEMA_VERSION 2 → 3 with a new MIGRATE_V2_TO_V3
  block that adds a `steps TEXT` column to `generated_recipes` and
  `favorites`. The headline new feature of 0.50.0 — numbered
  preparation steps with dosages — used to be dropped on reload and
  on brew-from-favorite. Migration runner now applies each version
  step in sequence instead of a hardcoded v1→v2 jump.
- `ws_favorites_add` forwards `extras`, `steps`, and `cup_type` from
  the source recipe (they used to be dropped).
- `_find_client` resolves through entity registry's
  `config_entry_id` instead of substring-matching the BLE address
  into the entity unique_id — eliminates a multi-machine false
  match path.
- `async_unload_entry` removes all six services (`brew_freestyle`,
  `brew_directkey`, `save_directkey`, `reset_recipe`,
  `confirm_prompt`, `nivona_write_recipe_param`,
  `nivona_write_mycoffee_param`) on last-entry removal so they
  don't leak in HA's service registry until restart. Gated on
  `unload_ok` so we don't tear down shared state while platform
  entities are still live.
- `MelittaTotalCupsSensor.available` now gates on the connection
  state. It used to return `True` forever after the first read,
  masking BLE drops from automations.
- `services.yaml`: `enabled` and `icon` added to the
  `nivona_write_recipe_param` param_key selector (the voluptuous
  schema already accepted them).
- `config_flow`: explicit WARNING before the BleakScanner.discover
  fallback so ESPHome-proxy-only setups can see why discovery
  returned empty results.
- `_auto_confirm_task` is now tracked with a done callback so any
  unexpected exception surfaces in HA logs instead of being
  swallowed by asyncio's "task exception was never retrieved".

### Frontend i18n + a11y

- `melitta-sommelier.js`: every user-visible label, toast, and
  diagnostics message now resolves through `_t()` (was a mix of
  hardcoded Russian and English). Constraints block, Add-ins
  section, favorite toast, machine-line label, Why?-summary, plus
  the 26 enum values for cup-size / mood / occasion / temperature /
  caffeine / dietary preferences. en + ru keys added.
- `melitta-beans.js`: the autofill-brewing-recommendation note that
  gets appended into the bean composition field goes through
  `_t(beans.brewing_label)` — earlier it wrote literal
  "Заваривание: …" into the row regardless of locale.
- `melitta-additives.js` / `melitta-beans.js`: `confirm("Delete?")`
  now uses a localized prompt.
- `melitta-modal.js`: bind `aria-labelledby` on the dialog role to
  the `<h3>` id so screen readers announce the modal title.
- `melitta-diagnostics.js`: null out `this._timer` after
  `clearInterval`, same pattern as melitta-status.js.

### Tests / tooling

- `tests/test_review_fixes.py` — regression coverage for steps
  round-trip, `async_set_active_profile` return contract, settings
  / preferences allowlist schemas, `safeHttpUrl` text contract,
  and the service-removal block in __init__.py.
- `tests/test_protocol_full.py` — split-BLE-notification parser
  tests (frame cut mid-payload + byte-by-byte feed).
- `tests/test_ble_client.py` — `_auto_confirm_task` error-path
  coverage (BleakError caught; unexpected exception routed to the
  done-callback).
- `pyproject.toml` — pytest `timeout = 10` default per the project
  memory rule.

### Internals

- Removed dead `_CRC_TABLE` / `_compute_handshake_crc` from
  protocol.py; live code routes through `MelittaProfile.hu_verifier`.
- `_BleClientProtocol` typing stub now declares `_brand`,
  `_capabilities`, `_profile_callbacks`,
  `_recipe_refresh_callbacks`, and `record_error` so mypy sees the
  full mixin contract.
- `ai_recipes._validate_extras` drops the hardcoded English
  VALID_SYRUPS / VALID_TOPPINGS / VALID_LIQUEURS allowlists — the
  LLM is informed of the user's actual extras via the prompt and
  Pydantic accepts any string. Kept normalisation (strip, lowercase,
  64-char cap).
- Docstrings added on the 13 WS handlers in panel_api.py that were
  missing them.

### Known limitations carried over

- WS handlers' end-to-end coverage with a full HA harness is still
  out of scope; the new regression tests target DB invariants and
  text contracts of the critical fixes.
- Some recipe metadata (`estimated_caffeine`, badges) still
  formats English-only on the recipe card.

## [0.50.0] — 2026-04-27 — Admin SPA panel + AI Coffee Sommelier (alpha)

### Fixed

- **`sommelier/profiles/activate` no longer crashes.** Handler called
  `db.async_activate_profile()` which never existed; renamed to the actual
  `async_set_active_profile()`. The DB method now returns `bool` so the
  not-found path surfaces correctly to the panel.
- **Admin guard on all mutating WebSocket commands.** `require_admin=True`
  on the panel registration only hides the sidebar; the WS endpoints
  themselves had no authorization check, so any authenticated household
  user could change prompt templates, modify the LLM agent setting, or
  physically start a brew via `sommelier/brew`. Added
  `@websocket_api.require_admin` to all CRUD endpoints (producers, beans,
  syrups, toppings, tags, prompts, milk, hoppers, favorites, history
  config, profiles, sommelier preferences/extras/settings, generate,
  brew, autofill) plus sensitive read endpoints (diagnostics,
  diagnostics/llm_calls, prompts/list, prompts/preview). Read-only data
  endpoints (status, list, get) remain open.
- **`javascript:` URI XSS on producer website link.** Producer rows
  rendered `<a href=${p.website} target="_blank">` with a user-stored
  value. A `javascript:` website would execute in the HA frontend
  origin (with access to the WS token). Added `safeHttpUrl()` that
  only returns the URL if it parses as http/https, plus
  `rel="noopener noreferrer"` on the link.
- **Services no longer leak after the last entry is removed.** Six
  services (`brew_freestyle`, `brew_directkey`, `save_directkey`,
  `reset_recipe`, `confirm_prompt`, `nivona_write_recipe_param`,
  `nivona_write_mycoffee_param`) were registered with a
  `has_service` guard but never deregistered; when the last config
  entry was removed they stayed in HA's service registry until restart
  and would report `device_not_found` on every call.
- **Domain-wide teardown now gated on `unload_ok`.** Panel
  unregistration, Sommelier DB close, and service removal are now
  only executed when the platform unload actually succeeded — they
  used to run unconditionally even if entities were still live.

## [0.50.0] — 2026-04-27 — Admin SPA panel + AI Coffee Sommelier (alpha)

Big release. The integration now ships an in-HA admin panel with a full
Sommelier workflow that goes from "I have these beans + this milk +
this mood" to a one-tap brew on the machine.

### Added

- **Admin SPA panel** in the HA sidebar (`/melitta-barista`). Built on
  vendored Lit 3.x (no HACS-card side effects required), localised
  en + ru, panel module URL is cache-busted by the integration version.
- **Tabs**: Status (live BLE + machine snapshot), Diagnostics
  (ring-buffered errors + frames + recent LLM calls with full prompt /
  raw response / validation errors), Recipes (DirectKey viewer), Beans
  (producers + beans CRUD with dynamic flavour tags + LLM autofill +
  hopper assignment), Add-ins (syrups / toppings / milk via a unified
  modal), Sommelier, Settings.
- **AI Coffee Sommelier (alpha)** — end-to-end:
  - Rich form: allowed syrups / toppings / milk multi-selects, mood
    multi-select, cup size, occasion (auto-suggested from the local
    clock), temperature, caffeine, dietary multi-select.
  - Hybrid structured-output pipeline. SmartChain agents go through
    that integration's native JSON Schema mode (OpenAI Structured
    Outputs / Gemini responseSchema / Anthropic tool-use / Ollama 0.5+
    format=schema). All other agents go through a Pydantic-validated
    text-with-retry path with the JSON Schema appended to the prompt.
  - Locale-aware prompt: `hass.config.language` is forwarded so names /
    descriptions / step instructions come back in the user's language;
    enum values stay English so validation works regardless.
  - Recipes carry a complete numbered preparation sequence with
    explicit dosages (`1. Brew espresso — 30 ml`, `2. Add Vanilla
    syrup — 15 ml`, …) on top of the machine portion. ★ to favourite,
    "Brew this" to send the freestyle payload.
  - Diagnostic transparency: every LLM round-trip is recorded and
    visible in the Diagnostics tab (full prompt, response, validation
    errors, the path that handled it).
- **Beans LLM autofill**: brand + product + producer URL → strict
  Pydantic-validated bean fields (roast / bean_type / origin /
  origin_country / flavor_notes / composition / brewing recommendation).
  Any agent works; the URL is passed as a hint that browsing-capable
  agents follow on their own.
- **Settings tab**: LLM model picker, prompt template editor with
  inline placeholders documentation and "Preview assembled prompt"
  showing the exact text that will be sent.
- **Diagnostics tab**: ring-buffered BLE errors + notification frames
  with consecutive-duplicate collapsing, full LLM call log,
  configuration snapshot.

### Changed

- `sommelier_api` flavor_notes / milk_types schemas relaxed from
  hardcoded English vocabularies to free-form string lists. Russian /
  brand-specific names work everywhere now.
- Status tab uses a compact single-line label-value layout.
- Bean / producer / additive saves use explicit writable-field
  allowlists (no more spreading the whole record back, which tripped
  voluptuous extra-keys validation on `created_at` / `updated_at`).

### Fixed (along the way)

- HA WS payload key collision: `id` is the framework's message id,
  not a row pk. Renamed to `producer_id` / `additive_id` / `bean_id`
  in all panel-side schemas.
- Hopper dropdown lost selection on tab switch — Lit's `.value=` on
  `<select>` races with option rendering; switched to per-option
  `?selected`.
- `customElements.define()` registration race on panel re-import:
  every component file now guards with `if (!customElements.get(...))`.

### For users

- Backwards compatible. Existing config entries continue to work as
  before; the panel adds a sidebar entry and a couple of new
  per-domain WS commands.
- HACS will pick up 0.50.0 as a normal upgrade — the alpha label is
  scoped to the Sommelier feature, not the integration as a whole.
  Reload the browser hard (Ctrl+Shift+R) once after the update so the
  panel module URL refreshes its cache.

## [0.49.7] — 2026-04-27 — Fix HA startup blocking + bleak-retry-connector warning

Bug fix release addressing
[issue #9](https://github.com/dzerik/melitta-barista-ha/issues/9).

### Fixed

- **HA startup no longer blocked by our reconnect loop.**
  `async_setup_entry` was scheduling `_async_connect_and_poll` (an
  infinite `while True:` reconnect loop) via `hass.async_create_task`,
  which puts the task into `hass._tasks` and makes HA's bootstrap
  *wait* for it during the `EVENT_HOMEASSISTANT_START` → `running`
  transition. With an unreachable / slow machine this surfaced as the
  `Setup of domain melitta_barista is taking over 10 minutes` warning
  and a delayed "started" state for HA itself. Switched to
  `hass.async_create_background_task` which is exactly the right
  primitive for never-returning monitor loops.
- **`habluetooth.wrappers` warning eliminated.** The connect path used
  to fall back to raw `BleakClient.connect()` whenever the cached
  `BLEDevice` was `None` (typical on a cold boot via ESPHome BLE proxy)
  or whenever `establish_connection()` raised — which triggered:

  > `BleakClient.connect() called without bleak-retry-connector. For reliable connection establishment, use bleak_retry_connector.establish_connection().`

  Inside HA we now **always** route through
  `bleak_retry_connector.establish_connection()`. Without a cached
  `BLEDevice` the call raises `BleakError` so the reconnect loop waits
  for the next advertisement (via `set_ble_device` /
  `_reconnect_event`) instead of burning a 30 s timeout per attempt
  on a raw connect. Without `bleak_retry_connector` (tests / CLI
  scripts) the raw fallback still works.

### Why it matters

The two bugs reinforced each other: the raw `BleakClient.connect()`
fallback grabbed BlueZ slots without coordination, and the
`async_create_task` choice made the resulting slow connect cycles
visible as a startup hang. After this release a cold boot with the
machine off / out of range completes the integration setup
immediately and the reconnect loop runs quietly in the background
until the first advertisement arrives.

### Changed

- `tests/test_ble_client.py::TestEstablishConnection`: rewrote two
  tests that previously locked in the raw-fallback antipattern. The
  new tests assert that `BleakError` propagates and that a missing
  `BLEDevice` raises instead of silently falling back.

## [0.49.6] — 2026-04-15 — Documentation site (MkDocs Material)

Documentation infrastructure.

### Added

- **MkDocs Material site** at <https://dzerik.github.io/melitta-barista-ha/>
  serving the committed docs (`docs/BLE_ARCHITECTURE.md`,
  `docs/PROTOCOL.md`, `docs/adr/001-...md`) plus an auto-included
  changelog. Mermaid diagrams render natively, full-text search, dark
  / light toggle, edit-on-GitHub links.
- GitHub Actions workflow (`.github/workflows/docs.yml`) auto-deploys
  on push to `main` whenever README, CHANGELOG, `docs/`, or
  `mkdocs.yml` change.
- `mkdocs.yml` `exclude_docs:` whitelist guards local-only RE / audit
  notes from being published if a contributor runs `mkdocs build`
  locally with those files present.

### Changed

- README header gains a docs-site link near the top.
- `.gitignore` now excludes `/site/` and `.cache/`.

## [0.49.5] — 2026-04-15 — Docs: BLE name formats + companion app/card scope

Documentation-only patch.

### Changed

- README and docs (`multi-brand-architecture.md`, `adr/001-...md`,
  `NIVONA_HA_INTEGRATION_AUDIT.md`) now describe **all three**
  observed Nivona advertisement formats: legacy `NIVONA-NNN-----`,
  bare `NNN-----`, and the 15-digit no-dash serial form (e.g.
  `930254000000000`) seen on real NICR 930 / firmware `0254A013A10`.
  Previously docs only mentioned the legacy form, even though the
  regex was broadened in 0.49.1.
- README marks the **Custom Lovelace card** and **Standalone PWA**
  as **Melitta only** — both companion projects assume Melitta-shaped
  entities (HC/HJ extensions, named cup counters, profile selects)
  and don't yet render Nivona's per-family stats / brew override
  layout.

## [0.49.4] — 2026-04-15 — README + repo description: full Nivona scope

Documentation-only patch.

### Changed

- README intro and Features bullet now spell out the full Nivona
  family list — **NICR 6xx / 7xx / 79x / 9xx / 1030 / 1040** plus
  **NIVO 8xxx** — instead of the misleading "Nivona NICR/NIVO 8xxx".
  The supported-families table further down was already correct;
  only the headline copy understated coverage.
- GitHub repo description updated to match. Also dropped "AI Coffee
  Sommelier" from the repo blurb pending the recipe → brew handoff
  (see 0.49.3 README clarification).
- Mention that NICR 930 is now validated on real hardware (PR #7,
  Cyrill).

## [0.49.3] — 2026-04-15 — README: clarify AI Sommelier WIP status

Documentation-only patch.

### Changed

- README marks **AI Coffee Sommelier** as work-in-progress: the
  WebSocket API, persistence, bean catalog, and conversation-agent
  prompt building are functional, but the **recipe → Freestyle brew
  handoff is not yet wired up** — generated recipes can be inspected
  but not brewed with one tap. Section reorganized into "Currently
  working" / "Not yet working" / "Planned end-to-end flow".
- Project tagline no longer lists "generate AI recipes" as a
  shipped feature; references the Sommelier section for current
  scope instead.

## [0.49.2] — 2026-04-15 — NICR 930 follow-up: cleanup of PR #7

Quality follow-up to 0.49.1 — same external behavior on NICR 930
plus regressions fixed.

### Fixed

- **Brew button respects override sliders again.** PR #7 removed the
  override-collection loop because `payload[5]=0x01` brewed with
  zeros when no temp-recipe HW writes happened. The new implementation
  flags each `NivonaBrewOverrideNumber` as `user_set` only when the
  user actually moves the slider; the brew button forwards just those
  fields, so unchanged sliders fall through to the machine's saved
  recipe defaults.
- **`is_ready` strict again** — the global relaxation in 0.49.1
  could let Melitta brews fire in states they shouldn't. The
  `MOVE_CUP_TO_FROTHER` tolerance is now declared per-family on
  `MachineCapabilities.tolerated_brew_manipulations` and applied via
  a new `is_ready_for_brew(tolerated)` helper. Only Nivona 9xx /
  9xx-light opt in.

### Changed

- `EugsterProtocol.start_process_nivona` gained an explicit
  `use_temp_recipe: bool` parameter — replaces the overloaded
  `chilled` flag that PR #7 was reusing to mean "use saved
  defaults". `payload[5]` is now `0x00` when either `chilled` or
  `not use_temp_recipe`. Docstring updated.

### Tests

+18 unit tests covering the override pipeline, the new readiness
helper, the per-family tolerated-flag declaration, and the byte
layout of `start_process_nivona`. 721 total (+18 from 0.49.1's 703).

## [0.49.1] — 2026-04-15 — Nivona NICR 930 support (PR #7 by @Cyrill)

Fixes for NICR 930 (family 900), validated on real hardware
(firmware 0254A013A10).

### Fixed

- **BLE name regex** now accepts the 15-digit no-dash advertisement
  form (`930254000000000`) observed on real NICR 930. Previously the
  regex required `\d{10}-----` and brand detection fell through to
  Melitta, breaking the HU handshake.
- **Stats enabled** for families `900` / `900-light` — the
  `_STATS_900` table was already populated but gated behind
  `supports_stats=False`.
- **Capabilities resolved at setup time** via the HA bluetooth
  scanner cache + BLEDevice advertisement-name fallback. Previously
  `client.capabilities` was `None` when entity platforms ran
  `async_setup_entry` (BLE not connected yet), so no stat / setting
  entities were created.
- **Brew defaults** now use `payload[5]=0x00` (saved recipe
  defaults) when no overrides are pre-written via HW; previously
  `0x01` caused the machine to brew with zeros.
- **`is_ready`** no longer rejects `MOVE_CUP_TO_FROTHER` — this flag
  was observed to persist after a completed brew on some Nivona
  models and blocked subsequent brews.

### Known limitations (addressed in 0.49.2)

- Nivona brew button currently ignores user-facing override number
  entities (strength / coffee_amount / temperature / milk_amount).
- `is_ready` relaxation is global (also affects Melitta).

## [0.49.0] — 2026-04-14 — Nivona accuracy pass + new entities for every family

Closes the prioritised findings of `docs/NIVONA_HA_INTEGRATION_AUDIT.md`.
The biggest item is a critical fix: `NivonaBrewOverrideNumber` no
longer corrupts the persistent standard-recipe slots on real
hardware. Most of the rest is bringing per-family stats / settings
into line with what the machines actually expose.

### Fixed (CRITICAL)

- **Temp-recipe HW writes go to the dedicated 9001-based register**
  instead of the persistent `10000 + selector*100 + offset` slot. The
  previous code permanently rewrote the standard recipe definition
  on the machine whenever a user adjusted a Nivona override number
  entity. New flow announces the recipe class at register 9001 first,
  then writes per-field offsets into the same temp slot, then issues
  HE — matching how the official app builds a temporary recipe.

### Fixed (HIGH)

- **Stat tables now exist for `600`, `900`, `900-light`, `1030`,
  `1040`** — these previously rendered zero stat sensors on any
  Nivona of that family. New tables expose 7–24 recipe / cumulative
  counters plus the universal 600/610/620/640 maintenance gauges per
  family.
- **`_STATS_700` no longer over-includes IDs 213-221** that don't
  exist on 700-family hardware (would have shown 7 broken sensors).
- **`_STATS_79X` rebuilt** — adds 202 Lungo, drops the spurious 213,
  adds the universal maintenance gauges; selector 4 (Cappuccino)
  remains absent, matching real 79X hardware.
- **`strength_levels` corrected for 8 NICR models** (660 / 670 / 675
  / 680 / 768 / 769 / 778 / 779) from 3 to 5 — previously truncated
  the strength dropdown for these owners.
- **HX parser is `>hhhh`** on the Nivona side — bytes 4-5 are a
  single 16-bit Message field, not info(U8)+manip(U8). Old shape
  worked for currently observed Message values 0/11/20 but would
  have silently lost any future ≥256 value.
- **NICR 8107 chilled recipes** — selectors 8/9/10 are now exposed
  via the recipe select on NICR 8107 entries; HE flag byte switches
  to 0x00 (chilled) for those selectors.

### Added — settings

- **`_SETTINGS_900`** expanded from 3 → 11 entries (tank lighting
  accents, save_energy, touch lock, AutoOn deactivated +
  hours/minutes pair).
- **`_SETTINGS_900_LIGHT`** expanded from 2 → 6 entries
  (save_energy, AutoOn-deactivated + pair).
- **`_SETTINGS_1030` and `_SETTINGS_1040`** expanded from 7/10 to
  14/17 entries (cup heater, milk-products toggle,
  direct-start-deactivated, touch lock, AutoOn pair).
- **`_SETTINGS_79X`** is now its own table (not the 700 alias) —
  drops id 103 (off-rinse) which 79X hardware does not expose.
- **NICR 758 drops setting 106** (profile) via a new per-model
  filter — that specific model omits the aroma-balance feature and
  HR-reading id 106 would NACK on real hardware.

### Added — entity wiring

- New `BrandSettingNumber` in `number.py` for options-less
  capability settings (auto_on_hours / auto_on_minutes; future
  numeric settings). `BrandSettingSelect` in `select.py` is now
  gated to descriptors that carry an options list — previously it
  would have crashed on options-less entries.

### Changed — docs / hygiene

- `Manipulation` enum docstring flags values 1-6 as Melitta-derived
  (only 0 / 11 / 20 are observed identical on Nivona); future
  per-brand overrides may rebind 1-6.
- `confirm_prompt` docstring spells out the fire-and-forget contract
  — a False return is "the write didn't ACK", not "the prompt is
  still showing"; callers should poll HX for authoritative state.
- `reset_recipe_default` swallows `FeatureNotSupported` on the HC
  re-read step so calling HD on a Nivona machine no longer raises.
- `fluid_write_scale_10` reverted to False on 900 / 900-Light —
  the ×10 scaling assumption was unverified by observed behaviour.

### Translations

- All entity translation keys (sensor / select / number) added to
  `strings.json`; the same keys mirrored into all 29 translation
  files with English fallback. Native translations for the new
  strings will land as community contributions.

## [0.48.1] — 2026-04-14 — Decouple emulator versioning

**Policy change:** the ESP32 BLE emulator under `esp_emulator/` now
has its own independent version (`esp_emulator/VERSION`) and its own
changelog (`esp_emulator/CHANGELOG.md`), and will be tagged separately
as `emu-v<MAJOR>.<MINOR>.<PATCH>`. The HA-integration version in
`manifest.json` no longer bumps for emulator-only changes and vice
versa. This commit itself contains the emulator Phase A work, released
as `emu-v0.2.0`; see the emulator changelog for details. From
`emu-v0.2.0` onwards the two projects move independently.

### Added

- `docs/NIVONA_RE_NOTES.md` — living scratch-pad for per-family
  Nivona protocol findings (Phases A→H of the emulator roadmap).
  Each fact is sourced to a specific external-reference line so
  later contributors can re-verify.
- `esp_emulator/VERSION` + `esp_emulator/CHANGELOG.md` — independent
  versioning channel for the emulator.

## [0.48.0] — 2026-04-14 — Show brand & model at discovery time

### Added

- **Discovery picker now shows brand + model**, not just the raw
  advertisement local_name. Instead of `"8107000001----- (MAC)"` you
  see `"Nivona NICR 8107 · 8107000001----- · MAC"` — resolved at
  advertisement time (no BLE connect required) via the new
  `_describe_advertisement()` helper.
- **Bluetooth-confirm + pair forms** list the resolved brand, model,
  raw advertisement name, and MAC before you commit to pairing, so
  a misdetection is caught *before* the config entry is created.
- **Config-entry title and ``CONF_NAME`` default to the
  brand + model** (e.g. ``"Melitta Barista TS Smart"`` /
  ``"Nivona NICR 8107"``) instead of the raw advertisement name.
  The device shows up in Home Assistant's device registry under the
  friendly name straight away — no manual rename required.

### Changed

- **strings.json** bluetooth_confirm / pair descriptions gained
  ``{brand}`` / ``{model}`` / ``{address}`` placeholders alongside
  ``{name}``; all **29 translation files** updated with native-language
  labels (Marke/Modell, Marque/Modèle, Марка/Модель, Μάρκα/Μοντέλο,
  Zīmols/Modelis, …) — `tr`, `sv`, `el`, etc. all localised.
- **Direct-scan fallback in `_async_discover_devices`** also matches
  `"nivona"` substring and delegates to `detect_from_advertisement` so
  discovery picks up both brands uniformly.

## [0.47.2] — 2026-04-14 — Fix Nivona brand detection for bare-serial advertisements

### Fixed

- **Emulator and real Nivona machines were being misdetected as
  Melitta.** The Nivona `ble_name_regex` still required the legacy
  `"NIVONA-"` prefix (`^NIVONA-\d{10}-----$`), but real machines (and
  therefore the emulator, as of v0.45.0) advertise the bare serial
  form `"8107000001-----"` so the official Nivona Android app can
  derive the model code via `Substring(0, 4)`. The regex never
  matched, `detect_from_advertisement` returned None, and
  `MelittaProfile` (the default) was picked — entities appeared
  under "Melitta" manufacturer and process-code parsing fell back to
  Melitta's 2/4 table.
- Regex now accepts both forms: `^(?:NIVONA-)?\d{10}-----$`. Trailing
  5-dash suffix remains the distinguisher from Melitta's
  `8xxx + hex` advertisement.
- Direct-scan fallback in `config_flow._async_discover_devices` now
  also delegates to `detect_from_advertisement` (in addition to the
  legacy Melitta substring checks) and matches `"nivona"` in the
  BLE name.

## [0.47.1] — 2026-04-14 — Highlight the ESP32 BLE emulator in README

- Added a Features bullet and a dedicated `## ESP32 BLE Emulator
  (unique)` section in README.md describing the bundled ESP-IDF
  firmware (`esp_emulator/`) that impersonates a real Nivona machine
  at the BLE layer — byte-exact ADV, AD00 GATT, full Eugster/EFLibrary
  encrypted protocol, HU handshake, HX FSM, HE brew ramp. Discovered
  and controlled by HA **and** the official Nivona Android app, so
  the whole pair → discover → brew flow works without physical
  hardware.

## [0.47.0] — 2026-04-14 — Brand-neutral UI, docs, and legal notices

Comprehensive de-branding sweep — no more "Melitta Barista" strings shown
to Nivona users, no legal disclaimers that forget Nivona / Eugster, and
no stale module docstrings that claim Melitta-only scope when the code
handles both brands.

### Changed — user-facing strings

- **Config-flow titles, descriptions, and placeholders** are now
  brand-neutral ("Coffee Machine Setup", "Select your coffee
  machine…") across `strings.json` and all **29 translation files**
  (`bg/bs/cs/da/de/el/en/es/et/fi/fr/hr/hu/it/lt/lv/mk/nb/nl/pl/pt/ro/
  ru/sk/sl/sr/sv/tr/uk`). Each translation uses its native term for
  "coffee machine" (Kaffeemaschine, Machine à café, Кофемашина, …)
  rather than the English literal.
- **Entity-name fallbacks** in `config_flow.py`, `button.py`,
  `sensor.py`, `switch.py`, `text.py`, `select.py`, `number.py`,
  `binary_sensor.py` now derive the default from the active
  `BrandProfile.brand_name` (e.g. `"Melitta Coffee Machine"`,
  `"Nivona Coffee Machine"`) instead of the hardcoded
  `"Melitta Barista"` literal.
- **`model_name`** (used by `DeviceInfo.model`) falls back to
  `f"{brand_name} Coffee Machine"` when no DIS / legacy model-table
  hit is available, rather than `"Melitta Barista"`.
- **AI sommelier prompt** ("You are an expert barista…") describes
  the target as "a bean-to-cup smart coffee machine" rather than
  "a Melitta Barista Smart".
- **`conversation`-facing error messages** ("No coffee machine
  available") and WebSocket sommelier API errors no longer mention
  a specific brand.
- **Log lines** — `"Connecting to Melitta at …"` →
  `"Connecting to {brand_name} machine at …"`.

### Changed — docstrings and module headers

- Module-level docstrings in `__init__.py`, `ble_client.py`,
  `protocol.py`, `config_flow.py`, `diagnostics.py`, `entity.py`,
  `sensor.py`, `switch.py`, `number.py`, `binary_sensor.py`,
  `button.py`, `select.py`, `text.py`, `_ble_commands.py`,
  `_ble_recipes.py`, `_ble_settings.py` now describe their actual
  scope (coffee-machine entities / Eugster protocol / multi-brand)
  rather than claiming Melitta Barista only.

### Changed — documentation, metadata, legal

- **`NOTICE`** now carries full trademark disclaimers for
  **Melitta Group Management GmbH & Co. KG**, **Nivona Apparate
  GmbH**, and **Eugster/Frismag AG** (OEM). Previously only Melitta
  was disclaimed.
- **`README.md` Disclaimer** mirrors the NOTICE file and names all
  three trademark holders.
- **`README.md` Requirements** section lists both Melitta Barista
  T/TS Smart (stable) and Nivona NICR/NIVO 8xxx (alpha) as
  supported machines.
- **`README.md` installation / UI paths** reference
  `"Melitta Barista Smart & Nivona"` (matching the manifest `name`)
  instead of the legacy `"Melitta Barista Smart"`.
- **`README.md` Known Limitations** single-BLE-connection note
  covers both the Melitta Connect and Nivona App.
- **`hacs.json`** `name` synced with `manifest.json` (adds `& Nivona`).
- **`CHANGELOG.md`** header updated to multi-brand scope.
- **`docs/PROTOCOL.md`** retitled to reflect the shared
  Eugster/EFLibrary OEM protocol rather than Melitta-only.
- **`docs/BLE_ARCHITECTURE.md`** subtitle updated for multi-brand
  scope.

### Unchanged

- On-device entity identity, unique IDs, storage keys, and service
  payloads are untouched — this release is purely cosmetic /
  descriptive. Existing installations see new labels after restart;
  no reconfiguration required.

## [0.46.0] — 2026-04-14 — Brand-aware HX status parsing

### Fixed

- **Nivona machines no longer report "unknown" state.** `MachineStatus.
  from_payload` used a hardcoded Melitta `MachineProcess` enum (READY=2,
  PRODUCT=4), so raw process codes from Nivona firmware (NIVO 8000 uses
  3/4, other Nivona families use 8/11) fell through to `process=None`
  and the whole integration looked idle / never-ready. Surfaced while
  the official Nivona Android app refused to start brewing against
  the emulator with "machine not ready" — the vendor app expected
  family-specific codes that the emulator wasn't reporting.

### Changed

- `BrandProfile` Protocol gained a `parse_status(family_key, data)`
  method. `MelittaProfile` delegates to the canonical
  `MachineStatus.from_payload` (Melitta-native codes); `NivonaProfile`
  overrides with per-family tables — `8000 → {3:READY, 4:PRODUCT}`,
  other Nivona families → `{8:READY, 11:PRODUCT}`.
- `EugsterProtocol` now tracks the detected family (`set_family`) and
  routes every HX parse through `brand.parse_status(family, payload)`.
  `MelittaBleClient` pushes the family key immediately after
  `_resolve_capabilities()`.

## [0.45.0] — 2026-04-14 — Nivona emulator app compatibility

Completes the BLE emulator so the official Nivona Android app discovers,
connects to, and operates it exactly like a real machine.

### Fixed (emulator)

- **Advertisement format now byte-exact to a real machine.** Company ID
  switched from the wrong 7425 to **0x0319 (Melitta)**, manufacturer
  payload is `ff ff 00 00 00 00` (customerId=65535 LE + vendor tail),
  and DIS (0x180A) is advertised in the scan response so the app can
  see the device class during scan.
- **BLE name no longer prefixed with `NIVONA-`.** The official app
  treats `Peripheral.Name` as the serial number — it strips trailing
  dashes and takes `Substring(0, 4)` to derive the model code
  ("8107" → NICR 8107). A `NIVONA-` prefix made the substring resolve
  to `"NIVO"`, no family matched, and the app silently skipped the
  emulator.
- **Primary-ADV 31-byte budget respected.** Moved the 16-bit DIS UUID
  from primary to scan response; primary keeps flags + AD00 + mfr data
  = 31 bytes exact.
- **NimBLE stack overflow on HE brew.** `nivona_frame` local buffers
  (`plain`/`cs_in`/`frame`) promoted to `static` and NimBLE host task
  stack raised to 8 KB — previously the emulator silently reset on
  valid HE frames because 1.5 KB of stack buffers collided with the
  4 KB default host task size.
- **Per-cmd size gating in the frame parser.** A spurious `0x45`
  byte in an encrypted HE payload was triggering a premature
  `FRAME_END`. The parser now looks up the expected request size
  (HE=25, HU=11, HX=7, …) per cmd and only completes frames at the
  exact byte count.

## [0.44.0] — 2026-04-14 — Nivona brew + BLE emulator

Adds brewing UI for Nivona (no HC/HJ needed — uses HE with per-family
recipe layouts) and introduces a standalone ESP32 firmware that
impersonates a Nivona machine for offline integration development.

### Added

- **Nivona brew button + recipe select** — `select.<name>_recipe`
  exposes the per-family `_RECIPES_*` drink list (Espresso, Coffee,
  Americano, Cappuccino, Caffè Latte, Latte Macchiato, Milk, Hot
  Water on 8xxx); `button.<name>_brew` submits the choice via HE
  with the family-correct `brew_command_mode` (0x04 for NIVO 8000,
  0x0B for NICR).
- **Nivona brew overrides as persistent `number` entities** —
  `<name>_brew_strength` (1–5), `<name>_brew_coffee_amount` (20–240 mL),
  `<name>_brew_temperature_preset` (0/1/2), `<name>_brew_milk_amount`
  (0–240 mL). Values survive restarts via `RestoreEntity` and are
  written via HW into per-family temporary-recipe registers
  (`10000 + recipe_id * 100 + field_offset`) right before HE —
  mirrors the `SendTemporaryRecipe()` flow in the Android app.
- **`BrandProfile.temp_recipe_register(family, recipe_id, field)`** helper
  and `fluid_write_scale()` accessor on `NivonaProfile`, reading from the
  existing `_STANDARD_RECIPE_LAYOUTS` tables.
- **`EugsterProtocol.start_process_nivona(selector, mode)`** — Nivona-
  specific 18-byte HE payload (`byte[1]=mode, byte[3]=selector,
  byte[5]=0x01`) distinct from the Melitta `start_process()` layout.
- **`esp_emulator/`** — ESP32 firmware that acts as a Nivona BLE
  peripheral for development. Implements HU handshake, RC4 framing,
  all documented H* commands, per-family recipe layouts, and a brew
  FSM. Exposes HTTP OTA, telnet CLI, mDNS, and diagnostic counters.
  Tested against a Seeed XIAO ESP32-C6 + BlueZ and Seeed XIAO ESP32-S3
  ESPHome BLE proxy + Home Assistant. Python test suite in
  `esp_emulator/tests/`.

### Fixed

- **`ble_client.brew_nivona()`** accepts an optional `overrides` dict
  to apply HW writes before HE — previously only the bare
  HE-with-defaults path existed.

## [0.43.0] — 2026-04-14 — Nivona gaps 1-6 closed

Closes the six remaining Nivona-support gaps from the upstream RE port:
entity wiring for settings/stats descriptors, DIS service reads at
connect, family-override in Options Flow, experimental recipe-write
path, and experimental MyCoffee-slot write path. The
manufacturer_data advertisement matcher (gap 4) is documented as
deferred pending real Nivona adv captures.

### Added

- **Generic `BrandSettingSelect`** driven by `SettingDescriptor` tuples
  from the active brand's `MachineCapabilities`. Reads via HR, writes
  via HW. For Nivona, instantiated for every setting in the per-family
  table (up to 10 entries on 1040). Melitta continues to use its
  hand-tailored setting entities.
- **Generic `BrandStatSensor`** driven by `StatDescriptor` tuples.
  Per-recipe cup counters, maintenance counters, and
  percentage/flag gauges for Nivona 700/79x/8000 families. Up to 27
  new diagnostic sensors on NIVO 8xxx.
- **Device Information Service (0x180A) read at connect**: Manufacturer
  / Model / Serial / HW / FW / SW revision strings. Used to refine
  capability detection via serial-prefix cascade AND to populate HA
  Device Registry with precise model information (no longer generic
  "Nivona Barista").
- **`BleCoffeeClient.capabilities` property** exposes the resolved
  `MachineCapabilities` (family-level + per-model overrides).
- **`BleCoffeeClient.dis_info` property** exposes the DIS snapshot.
- **Options Flow family override** (`family_override`, Basic Settings):
  dropdown of the active brand's family keys. Empty = auto-detect.
  Unblocks future / misdetected models without waiting for a release.
- **Experimental write-path services** for Nivona:
  - `melitta_barista.nivona_write_recipe_param` — write a single byte
    of a standard recipe slot via HW. 14 supported param keys:
    strength / profile / two_cups / temperature (+ per-fluid temps on
    900 family) / overall_temperature / coffee_amount /
    water_amount / milk_amount / milk_foam_amount / preparation.
  - `melitta_barista.nivona_write_mycoffee_param` — write a single
    byte of a MyCoffee user slot. Additional param keys: enabled, icon.
  - Both services marked EXPERIMENTAL in description — offsets are
    ported from upstream RE but have NOT been validated on real Nivona
    hardware; writes persist. Use at your own risk.
- **`RecipeFieldLayout` dataclass** in `brands/base.py` with all 14
  per-family byte offsets.
- **Per-family standard-recipe and MyCoffee layouts** in
  `brands/nivona.py` covering all 8 Nivona families. Fluid writes on
  900-family families multiplied ×10 per upstream quirk.
- **`NivonaProfile.standard_recipe_layout`, `.mycoffee_layout`,
  `.standard_recipe_register`, `.mycoffee_register`** helper methods.
- **`write_standard_recipe_param` / `write_mycoffee_param`** client
  mixin methods (brand-gated, graceful False on missing layout).

### Changed

- `BleCoffeeClient.model_name` now prefers resolved
  `capabilities.model_name`, falling back to DIS model string, then to
  legacy `MACHINE_MODEL_NAMES`.
- `MelittaDeviceMixin.device_info.model` now reflects the precise
  per-model name for Nivona entries (e.g. "NICR 756", "NICR 1040",
  "NIVO 8101" instead of generic "Nivona NICR 7xx").

### Deferred (documented)

- **Gap #4 — manufacturer_data advertisement matcher**: upstream's
  `CheckDiscovered` inspects a non-standard adv structure `0x0D` with
  Eugster-proprietary `customerId=65535`. That structure has no clean
  mapping to HA's `BluetoothMatcher` schema, and reconstructing the
  exact byte layout without real Nivona adv captures is unreliable.
  `local_name` regex continues to cover all standard advertisements.
  A manufacturer_data-based secondary matcher can be added once a
  real capture is available.

### Tests

- 692 → 703 (+11).
- New: recipe layout validation per-family (8 families × 14 offsets),
  MyCoffee layout validation, register calculation (10000+ and
  20000+), write_standard_recipe_param / write_mycoffee_param happy
  path + slot-bounds / family-gating edge cases.

## [0.42.0] — 2026-04-14 — Nivona data-completeness

Completes the port of Nivona-specific data. Crypto + recipe lists
landed in 0.40.0/0.41.0; this release ports per-family **settings
register descriptors** and **stats register descriptors**, plus
per-model capability overrides that are needed for correct
MyCoffee slot counts.

### Added

- **Per-family settings tables** (`SettingDescriptor` tuples) with
  4–10 entries per family covering water hardness, off-rinse, auto-off,
  temperature, profile, and per-fluid temperatures (1030/1040). All
  option enums (HARDNESS / AUTO_OFF / TEMPERATURE / PROFILE /
  MILK_TEMPERATURE / MILK_FOAM_TEMPERATURE / POWER_ON_FROTHER_TIME) are
  ported with value-code → label mapping.
- **Per-family stats tables** for families with `supports_stats=True`:
  27 counters on 8000, 25 on 700, 10 on 79x. Includes per-recipe cup
  counters, maintenance counters (clean/descale/rinse/filter), and
  percentage/flag registers for descale/brew-unit-clean/frother-clean/
  filter progress + warnings.
- **`NivonaProfile.capabilities_for_model(ble_name, dis)`** — per-model
  refinement. Returns a
  `MachineCapabilities` with correct `my_coffee_slots` and
  `strength_levels` per individual model code (e.g. NICR 788 = 5 slots
  vs 756 = 1 slot; NICR 1040 = 18 slots vs 920 = 9 slots).
- Recipe/MyCoffee register base constants for future recipe-write
  support: `RECIPE_BASE_REGISTER = 10000`, `MY_COFFEE_BASE_REGISTER =
  20000`, both with `stride = 100`.
- Fixed `_PREFIX_TO_FAMILY` mapping for NICR 1030/1040: serial prefix
  is actually `"030"` / `"040"`, not `"1030"` / `"1040"`.

### Tests

- 688 → 692 (+6 Nivona coverage tests).
- New tests: per-family settings count, per-family stats count, per-
  model capability overrides (10 model codes covering all 8 families),
  unknown model returns `None`.

### Gaps deliberately not closed

The following items remain `TODO` for future Nivona work:

- **HN Flying Picture** — not implemented anywhere we can reference;
  only the HI feature bit is known.
- **Standard-recipe layout offsets** (per-family byte positions for
  strength/profile/temperature in the HE payload) — data ported as
  register-base constants, but the full recipe-layout write path is
  not wired through BleCoffeeClient yet. Requires live Nivona
  hardware to validate HW byte-by-byte writes.
- **Advertisement manufacturer_data customerId** — optional secondary
  discovery matcher; local_name regex already works for standard
  Nivona advertisements.
- **DIS-service reads (0x180A)** — would populate device registry
  with precise Manufacturer/Model/Serial/FW at connect time. Currently
  we rely on BLE advertisement local_name only.
- **HE factory-reset opcodes (0x0032/0x0033)** — destructive, user
  explicitly deferred.
- **Chilled add-ons (NICR 8xxx)** — requires field data we don't have.

These are documented in the project's internal roadmap.

## [0.41.0] — 2026-04-13 — Nivona support (alpha)

First public release with **Nivona NICR / NIVO 8xxx** machines as a
supported brand alongside Melitta. Ships the Nivona profile that has
been in the codebase since 0.40.0 but inactive, plus polish for proper
multi-brand device-registry rendering.

### Added (Nivona-specific)

- `NivonaProfile` is now active in the BrandRegistry and advertised via
  `bluetooth: local_name: "NIVONA-*"` in `manifest.json`. Home Assistant
  will auto-discover Nivona machines and offer to set them up.
- Seven family capability entries (`600`, `700`, `79x`, `900`,
  `900-light`, `1030`, `1040`, `8000`) with per-family brew command
  mode, MyCoffee slot count, strength levels, and aroma-balance flag.
- Nivona-specific HU verifier with the upstream 256-byte S-box and
  `+0x5D`/`+0xA7` fold offsets — independently validated against the
  published `seed FA 48 D1 7B → verifier 7E 6E` vector.
- Runtime RC4 stream key `NIV_060616_V10_1*9#3!4$6+4res-?3` (the fixed
  per-brand runtime key, identical across the Nivona range).

### Changed

- `MelittaDeviceMixin` now renders `manufacturer` from the active brand
  profile instead of hard-coded `"Melitta"` — Nivona entries show up
  correctly as `Nivona` in the HA Device Registry.

### Known limitations / not in this release

- **Alpha status**: this release has not yet been validated on real
  Nivona hardware by the maintainer. The crypto + handshake
  implementations match the upstream reference against published test
  vectors, but live BLE interop (pair, handshake, brew) is unverified.
  Please report via GitHub issue if you own a NICR / NIVO machine.
- **No recipe editing**: Nivona firmware does not expose `HC`/`HJ`
  recipe read/write opcodes, so the Recipe Select, Freestyle builder,
  and Profile Activity switches do not appear on Nivona entries. Only
  maintenance actions, HY prompt confirmation, HD reset, and settings
  (HR/HW) are available.
- **Cup counters**: Nivona 700+ families expose stats via different
  register IDs than Melitta. Currently the `Total Cups` sensor shows
  `unknown` on Nivona; family-specific stats entities are planned for
  a future release.

## [0.40.0] — 2026-04-13 — Multi-brand refactor

Internal architecture refactor introducing pluggable **BrandProfile**
abstraction, preparing the integration for adding Nivona (0.41.0) and
potentially other OEM Eugster/EFLibrary-family brands later. **No
user-visible changes for existing Melitta Barista users.**

### Added
- `custom_components/melitta_barista/brands/` package:
  - `base.py` — `BrandProfile` Protocol + `MachineCapabilities` /
    `RecipeDescriptor` / `SettingDescriptor` / `StatDescriptor` PODs
    + `FeatureNotSupported` exception.
  - `melitta.py` — `MelittaProfile` hosting Melitta-specific crypto
    (RC4 key, HU CRC table, verifier algorithm), advertisement regex
    (`8301/8311/8401/8501/8601/8604`), 2 family capability entries
    (`barista_t`, `barista_ts`), supported extensions `{"HC", "HJ"}`.
  - `nivona.py` — `NivonaProfile` (alpha — code-complete, untested on
    real hardware; see 0.41.0).
  - `__init__.py` — `BrandRegistry` with `get_profile`,
    `all_profiles`, `detect_from_advertisement`.
- `docs/adr/001-brand-profile-abstraction.md` — architectural decision
  record (4 alternatives considered).
- 21 new brand-profile unit tests (including a Nivona HU verifier
  vector guaranteed to match upstream RE).

### Changed
- `MelittaProtocol` → `EugsterProtocol(brand=...)` (brand-agnostic
  Eugster/EFLibrary core). `MelittaProtocol` retained as backward-compat
  alias — all existing imports continue to work.
- `MelittaBleClient` accepts `brand: BrandProfile | None` kwarg; all
  crypto is delegated to the active profile.
- `HC` / `HJ` opcodes (recipe read/write) now gated on
  `brand.supported_extensions` — future Nivona clients will not try to
  issue commands the firmware doesn't understand.
- Entity registration (`button.py`, `select.py`, `text.py`,
  `number.py`, `switch.py`) filters Melitta-only entities (recipe
  select, freestyle builder, profile activity switches, cup counters
  via HC) when `"HC"` / `"HJ"` is not in the brand's supported set.
- `bluetooth` matchers in `manifest.json` now include `local_name:
  "NIVONA-*"` in addition to the shared service UUID.

### Migration
- Config entries automatically upgrade from v1 → v2 via
  `async_migrate_entry`: all pre-existing entries receive
  `data["brand"] = "melitta"`. No action required from users.
- Entity unique IDs are stable — all existing automations continue to
  work.

### Tests
- 665 → 686 (+21 brand-profile tests).

## [0.34.1] — 2026-04-13

### Fixed
- **Stale recipe cache after HD reset**: after `reset_recipe_default`
  received an ACK, the Recipe select entity's cached `recipes`
  attribute kept showing pre-reset values until a reconnect. Now the
  client re-reads the recipe via HC and notifies subscribers through
  a new `add_recipe_refresh_callback` hook; `MelittaRecipeSelect`
  subscribes and refreshes its cached attributes immediately.

## [0.34.0] — 2026-04-13

### Added
- **HY confirm-prompt** protocol command (`CMD_CONFIRM_PROMPT`) +
  `protocol.confirm_prompt()` + client mixin `confirm_prompt()`.
- **`Awaiting Confirmation` binary_sensor** (PROBLEM device class) that
  turns on whenever `MachineStatus.manipulation` reports any active
  prompt (codes 1–6, 11, 20).
- **`Confirm Prompt` button** — manual acknowledgement, available only
  when a prompt is active.
- **`melitta_barista.confirm_prompt` service** for automation use.
- **Global `Auto-confirm soft prompts` Options Flow toggle** — when
  enabled, the integration automatically sends HY for soft prompts
  (`MOVE_CUP_TO_FROTHER`, `FLUSH_REQUIRED`) so brew flow proceeds
  without user intervention. Hardware-blocking prompts (fill water,
  empty trays, etc.) intentionally still require manual confirmation.
- Auto-confirm uses per-code debounce — each prompt is auto-confirmed
  only once per "appearance" to avoid loops if the machine reasserts.
- Two new `Manipulation` enum members: `MOVE_CUP_TO_FROTHER = 11`,
  `FLUSH_REQUIRED = 20`.
- New platform: `Platform.BINARY_SENSOR`.
- Translations (29 languages) for new entities, options, errors.

## [0.33.0] — 2026-04-13

### Added
- **HD reset-to-default** protocol command (`CMD_RESET_DEFAULT`) +
  `protocol.reset_default(value_id)` + client mixin method
  `reset_recipe_default(recipe_id)`.
- **`Reset Recipe` button** — config-category entity that sends HD for
  the currently selected recipe. Available only when the machine is
  ready and a recipe is selected. NACK/timeout logged as warning,
  does not crash the entity.
- **`melitta_barista.reset_recipe` service** with optional `recipe_id`
  (defaults to currently selected). Raises `ServiceValidationError` if
  no machine matched the entity or no recipe selected;
  `HomeAssistantError` on NACK/timeout.
- Translations (29 languages) for the new button and error messages.

### Fixed
- **Blocking file I/O in event loop**: `ws_presets_list` was reading
  `coffee_presets.json` synchronously inside the event loop, triggering
  HA warnings. Now cached in-memory after a single executor-thread load.

## [0.32.0] — 2026-04-13

### Added
- **HI feature capability read** on connect — machine reports supported
  capability bits (currently known: bit 0 = `IMAGE_TRANSFER`). Graceful
  degradation via 3s timeout — some firmwares do not answer HI.
- **`Features` diagnostic sensor** (disabled by default) exposing parsed
  flags + raw byte in `extra_state_attributes`.
- `features` field in diagnostics output.
- `FeatureFlags` IntFlag enum in `const.py`.
- `send_and_wait_response()` now accepts optional `timeout` override
  (backwards-compatible).

## [0.29.0] — 2026-03-20

### Added
- Recipe select entity: `recipes` attribute with all preloaded recipe details
- Profile select entity: `directkey_recipes` attribute with per-profile DK data
- Info-level logging for recipe preload progress

## [0.28.0] — 2026-03-20

### Added
- Dark theme brand icons (dark_icon.png, dark_logo.png + @2x variants)
- GitHub community files: CODE_OF_CONDUCT, CONTRIBUTING, SECURITY, issue/PR templates
- Milk category in brew_directkey service schema

### Changed
- Git history cleaned: removed scripts/, audit/, docs/QUALITY_SCALE_PLAN.md
- Cleaned out external-reference language from code, docs, and git history

## [0.27.0] — 2026-03-19

### Added
- **Repair Issues**: BLE connection instability warning in Settings → Repairs (Gold: `repair-issues`)
- **GitHub Actions CI**: automated tests, coverage, HACS validation, hassfest, ruff, bandit
- README badges updated: 497 tests, 97% coverage

### Stats
- **497 tests**, **97% coverage**, 12 modules at 99-100%
- Bronze 18/18 ✅, Silver 10/10 ✅, Gold ~18/22

## [0.26.0] — 2026-03-19

### Added
- **HA Quality Scale compliance**:
  - `PARALLEL_UPDATES = 0` in all 6 entity platform files (Silver: `parallel-updates`)
  - Service actions now raise `HomeAssistantError` / `ServiceValidationError` (Silver: `action-exceptions`)
  - Exception translations in `strings.json` (Gold: `exception-translations`)
  - `ConfigFlowResult` return types (HA best practice)
- **Quality Scale Plan**: `docs/QUALITY_SCALE_PLAN.md` — detailed roadmap to Platinum

### Changed
- Service handlers (`brew_freestyle`, `brew_directkey`, `save_directkey`) raise exceptions on failure instead of silently returning

## [0.25.0] — 2026-03-19

### Added
- **Diagnostics support** (`diagnostics.py`) — HA diagnostics panel with redacted BLE address
- **Reconfigure flow** (`async_step_reconfigure`) — change BLE address/name without re-adding
- **Type safety** (`_ble_typing.py`) — Protocol class for mypy mixin type checking

### Changed
- `manifest.json`: added `integration_type: "device"`, `loggers: ["melitta_barista"]`
- `config_flow.py`: migrated `FlowResult` → `ConfigFlowResult` (HA best practice)
- Mixin classes now use conditional `_MixinBase` for mypy compatibility

### Improved
- Test coverage: 89% → 89% (371 tests, was 349)
- `button.py`: 78% → **100%** (22 new tests)
- `config_flow.py`: maintained 90% (reconfigure flow added)
- HA Quality Scale: 10/14 → **13/14** (diagnostics, loggers, integration_type added)

## [0.24.0] — 2026-03-19

### Changed
- **Refactor**: `ble_client.py` split from 1386 lines into 4 modules using mixins:
  - `ble_client.py` — connection, reconnect, polling (684 lines)
  - `_ble_commands.py` — brew, cancel, maintenance (262 lines)
  - `_ble_recipes.py` — recipe/profile CRUD, cup counters (447 lines)
  - `_ble_settings.py` — settings, alpha read/write (62 lines)
- All external imports unchanged — fully backward-compatible

## [0.23.4] — 2026-03-19

### Fixed
- `_SHOTS_NAMES` mapped to integers instead of strings — shots entity attributes rendered as `0/1/2/3` instead of `"none"/"one"/"two"/"three"`
- Brew/recipe methods used hardcoded `DEFAULT_POLL_INTERVAL` instead of `self._poll_interval`, silently overriding user Options Flow configuration

## [0.23.3] — 2026-03-19

### Fixed
- `_load_post_connect_data` task now tracked and cancelled on disconnect (was fire-and-forget, could write to closed BLE)
- `set_ble_device()` no longer spawns duplicate `_reconnect_loop` when `_async_connect_and_poll` is still active (shared `_reconnect_event` race condition)
- `MelittaProtocol()` in `_try_connect_and_handshake` now passes `frame_timeout` from Options Flow (was using hardcoded default)
- `write_alpha()` now checks `was_polling` before restarting poll loop in `finally` (was unconditionally starting polling)
- `send_and_wait_response()` now cleans up stale future via `finally` block (was leaking future when `write_func` raised)
- Cup counter refresh now checks `_brew_lock.locked()` before launching (could interleave with brew sequence)

## [0.23.2] — 2026-03-19

### Fixed
- **Critical**: reconnect loop silently cancelled itself — `_connect_impl` called `_reconnect_task.cancel()` on the currently running task, preventing any reconnection after BLE disconnect
- Poll-loop forced disconnect now calls `_safe_disconnect()` to properly close the BLE connection on ESPHome proxy before scheduling reconnect

### Added
- New test verifying reconnect loop does not cancel itself

## [0.23.0] — 2026-03-14

### Added
- **Options Flow UI**: configurable integration parameters via Settings → Integrations → Melitta Barista → Configure
  - **Basic settings**: poll interval, reconnect initial delay, reconnect max backoff, poll errors before disconnect, BLE frame timeout
  - **Advanced settings**: BLE connection timeout, pairing timeout, recipe read/write retries, initial connect delay
- All 9 parameters have sensible defaults matching previous hardcoded values — no changes needed after upgrade
- 4 new tests for Options Flow (init menu, basic form, basic submit, advanced submit)

### Changed
- `MelittaProtocol` accepts `frame_timeout` parameter instead of using module-level constant
- `MelittaBleClient` accepts all configurable parameters via constructor kwargs
- `_async_connect_and_poll` accepts `poll_interval`, `initial_delay`, `reconnect_delay`, `reconnect_max_delay` parameters
- Integration reloads automatically when options are changed

## [0.22.2] — 2026-03-14

### Changed
- Settings switches and number entities no longer poll via BLE every 30s; values are read once on connect (`should_poll=False`)
- Parameter mappings (`PROCESS_MAP`, `INTENSITY_MAP`, etc.) consolidated into `const.py`, eliminating duplication across `button.py` and `__init__.py`
- Profile data and cup counters now load in background after connect, not blocking the connection phase
- All 11 `device_info` properties replaced with shared `MelittaDeviceMixin` (new `entity.py`)
- Hardcoded `interval=5.0` replaced with `DEFAULT_POLL_INTERVAL` constant

## [0.22.1] — 2026-03-14

### Fixed
- **Graceful shutdown**: background connect task is now cancelled on integration unload, preventing "task still running after shutdown" warnings
- **Callback cleanup**: all entity callbacks are unsubscribed in `async_will_remove_from_hass`, preventing duplicate state updates and stale references after integration reload
- **Poll loop disconnect detection**: 3 consecutive poll errors now force disconnect and trigger reconnect, fixing silent "zombie" connections where BLE link is dead but no disconnect callback fires (e.g. ESP32 reboot without clean disconnect)

## [0.22.0] — 2026-03-14

### Added
- Instant reconnect on BLE advertisement: when machine powers on after being offline, reconnect triggers immediately instead of waiting up to 5 minutes for next backoff retry
- Reconnect event mechanism (`_reconnect_event`) wakes up both initial connect and reconnect loops when BLE advertisement is received
- Backoff delay resets to 5s when advertisement arrives (machine is likely available)
- Catch-all exception handler in reconnect loops prevents silent reconnect death

### Fixed
- Machine not reconnecting after long power-off without HA restart
- Profile and Recipe select entities no longer store all DirectKey/recipe data in state attributes, preventing Recorder "exceeds maximum size of 16384 bytes" warnings
- Config flow test `test_step_pair_success_creates_entry` no longer times out

### Removed
- `directkey_recipes` attribute from Profile select (was causing >16KB state attributes)
- `recipes` attribute from Recipe select (redundant bulk data; selected recipe details still available)

## [0.21.1] — 2026-03-10

### Fixed
- BLE connection: 3-phase pairing strategy to handle ESPHome proxy bond issues
  - Phase 1: `pair=False` (reuse existing bond — fast reconnect)
  - Phase 2: `pair=True` (create new bond — first-ever connection)
  - Phase 3: `unpair` + `pair=True` (clear stale bond on ESP32, then fresh pair)
- Fixes `TimeoutAPIError`, `BluetoothConnectionDroppedError`, and pairing error 82 on ESPHome BLE proxy after ESP32 reboot
- Refactored connect logic into `_try_connect_and_handshake` / `_try_unpair` for clean retry

### Added
- ESPHome config for Seeed XIAO ESP32-S3 BLE proxy (`esphome/ble-proxy-xiao-s3.yaml`)

## [0.21.0] — 2026-03-09

### Added
- Aroma parameter (standard/intense) for freestyle entities, services, and recipe attributes
- Freestyle Aroma select entities (aroma_1, aroma_2)
- Aroma fields in brew_freestyle and save_directkey services

### Fixed
- Profile Activity switches no longer poll periodically (was causing "update taking over 10 seconds" warnings); values are now read once on connect

## [0.20.0] — 2026-03-09

### Fixed
- `select.py`: Temperature.COLD now correctly maps to "cold" instead of "normal" (was losing COLD value)
- `ble_client.py`: `reset_profile_recipe`, `update_profile_recipe`, `copy_profile_recipe` now use `_brew_lock` and stop/resume polling to prevent BLE contention
- `ble_client.py`: `write_profile_recipe` only restarts polling if it was active before the operation
- `ble_client.py`: Race condition between disconnect callback and manual disconnect prevented with `_disconnecting` guard
- `ble_client.py`: Replaced deprecated `asyncio.ensure_future` with `asyncio.create_task`
- `sensor.py`: `MelittaActivitySensor` now has `available` property based on connection state

### Added
- Number entities: Language, Clock, Clock Send, Filter machine settings
- Button entities: Filter Insert, Filter Replace, Filter Remove, Evaporating maintenance operations
- Switch entities: Profile Activity (enable/disable user profiles 1-8)

## [0.19.0] — 2026-03-09

### Fixed
- HJ write_recipe: omit `recipe_key` byte for DirectKey slots (`recipeKey=null` skips the byte, components start at offset 3)
- Only TEMP_RECIPE writes (for brewing) include `recipe_key`; DK slot writes (save, reset, copy, update) do not
- This fixes "ACK timeout" errors when saving DirectKey recipes

## [0.18.2] — 2026-03-09

### Fixed
- `write_profile_recipe` now retries write_recipe up to 3 times on ACK timeout
- Added detailed debug logging for DirectKey recipe write (recipe_id, type, key)

## [0.18.1] — 2026-03-09

### Fixed
- `write_profile_recipe` no longer fails when `read_recipe` returns None — falls back to default `recipe_type` per DirectKey category
- Added `DIRECTKEY_DEFAULT_RECIPE_TYPE` mapping for all 7 categories

## [0.18.0] — 2026-03-09

### Added
- Two cups (2x) mode: `two_cups` flag in HE startProcess payload at offset 6
- `two_cups` parameter in `brew_recipe`, `brew_directkey`, `brew_freestyle` methods
- `two_cups` field in `brew_directkey` and `brew_freestyle` service schemas

## [0.17.1] — 2026-03-09

### Fixed
- HC response parsing: remove incorrect recipe_key byte skip — HC payload is `id(2)+type(1)+comp1(8)+comp2(8)`, no recipe_key
- HJ write payload: pass correct `recipe_key` per RecipeType→RecipeKey mapping
- Fix `RECIPE_KEY_MAP`: Espresso Macchiato → CAPPUCCINO(2), not MACCHIATO(3)
- Add `RECIPE_TYPE_TO_KEY` mapping and `get_recipe_key()` helper for all 25 recipe types
- All `write_recipe` call sites now pass correct `recipe_key` (brew, DirectKey, freestyle, profile edit, copy, reset)

## [0.17.0] — 2026-03-09

### Added
- DirectKey brewing: read DK recipe → write to temp slot → start brew
- Profile data caching for faster recipe access

### Fixed
- BLE protocol: rewrite frame parser to match original Melitta app algorithm
- A/N (ACK/NACK) frames are plaintext — no longer RC4-decrypted
- Frame timeout to prevent stale buffer corruption
- Drop corrupted BLE frames, retry read_recipe on checksum mismatch
- Stop polling during BLE writes to prevent command conflicts
- Eliminate BLE reads from text entity polling, retry ACK on timeout

## [0.11.5] — 2026-03-08

### Added
- 75 new tests for ble_client.py (26→101), covering connect/disconnect, reconnect, BLE write, notifications, brew, maintenance, cup counters, discovery
- Total: 249 tests, 89% coverage (was 174 tests, 82%)
- `ble_client.py` coverage: 62% → 100%

## [0.11.4] — 2026-03-08

### Fixed
- Fix 14 ruff errors in tests (unused imports, unused variables)
- Suppress Bandit B413 false positive for pycryptodome (`# nosec B413`)
- Update audit report with fresh results (ruff 0→0, 174 tests, 82% coverage)

## [0.11.3] — 2026-03-08

### Changed
- Narrow 30 broad `except Exception` to specific types (`BleakError`, `OSError`, `asyncio.TimeoutError`) across ble_client, __init__, config_flow, select, protocol
- Refactor `async_pair_device` (154→6 helper functions, CC 17→5) in ble_agent.py
- Extract `_async_discover_devices()` from `async_step_user` (CC 18→8) in config_flow.py

### Added
- 51 new tests: config_flow (100% coverage), ble_agent (93% coverage)
- Total: 174 tests, 82% coverage (was 123 tests, 71%)

## [0.11.2] — 2026-03-08

### Fixed
- Fix failing test `test_recipe_select_option` — mock missing `active_profile` and `read_recipe`
- Remove unused imports (`asyncio` in config_flow, `TYPE_CHECKING`/`HomeAssistant` in ble_client)
- Fix undefined `RecipeComponent` type annotation — add proper import
- Add `# noqa: F821` to D-Bus type signature annotations in ble_agent.py
- Sync `strings.json` accent characters with `translations/en.json` (Café, Crème, Caffè)
- Add `_write_lock` to BLE client for serialized GATT writes (prevents concurrent write races)
- Ruff: 18 errors → 0 errors

## [0.11.1] — 2026-03-08

### Added
- ESPHome `.gitignore` and `secrets.yaml.example` for easy proxy setup
- Test scripts for BLE connection verification (local adapter and ESPHome proxy)

## [0.11.0] — 2026-03-08

### Added
- Automatic BLE pairing via Bleak's `pair=True` — works with both local BlueZ adapter and ESPHome BLE proxy
- Config flow gracefully skips D-Bus pairing when unavailable (pairing handled on connect)

### Changed
- ESPHome proxy config: removed aggressive scan parameters (1100ms/1100ms) — use defaults for stable single-core ESP32-C6 operation
- `establish_connection()` and fallback `BleakClient` now pass `pair=True` for cross-platform bonding

## [0.10.2] — 2026-03-08

### Fixed
- Check `Adapter1` interface existence (not just D-Bus path) when detecting local BlueZ adapter
- Added CHANGELOG.md

## [0.10.1] — 2026-03-08

### Fixed
- Skip D-Bus pairing when no local BlueZ adapter — enables ESPHome BLE proxy support
- `ble_agent.py` now checks for `hci0` existence before attempting D-Bus pairing; returns "ok" if missing (proxy handles bonding at ESP32 level)

## [0.10.0] — 2026-03-08

### Added
- Preload all recipe details on BLE connect — cached in `recipes` attribute
- Web app shows recipe details instantly without per-click BLE reads

## [0.9.3] — 2026-03-08

### Fixed
- Harden BLE code against race conditions and short payloads
- Capture `self._client` to local var in `connected`, `_write_ble`, `disconnect()` to prevent race with `_on_disconnect` callback
- Add length guards to `NumericalValue`, `AlphanumericValue`, `MachineRecipe`, `RecipeComponent` `from_payload`/`from_bytes` — return `None` on short data
- Handle fire-and-forget cup counter refresh task errors via `done_callback`

## [0.9.2] — 2026-03-08

### Fixed
- Wrap handshake-failure disconnect in `try/except` — prevents `EOFError` noise when D-Bus connection is already dead

## [0.9.1] — 2026-03-08

### Fixed
- Handle short HR payloads in cup counters (IDs 111, 122 return < 6 bytes)
- Fix race condition in `_connect_impl` error handler where `_on_disconnect` could null `self._client` between check and `disconnect()` call

## [0.9.0] — 2026-03-08

### Added
- Cup counter sensor (`total_cups`) with per-recipe statistics as attributes
- Counters auto-refresh after each brew completes (PRODUCT → READY transition)
- Counter IDs discovered via BLE scan: HR 100–123 (per recipe) + HR 150 (total)

## [0.8.1] — 2026-03-07

### Fixed
- Map temperature `0` to "normal" (standard brew temperature) instead of "low"

## [0.8.0] — 2026-03-07

### Added
- Expose recipe details (intensity, temperature, shots, portion) as `extra_state_attributes` on recipe select entity
- Reads recipe via HC command on selection, respects active profile (DirectKey)

### Changed
- Documentation: added freestyle entities reference and PWA app section to README

## [0.7.1] — 2026-03-06

### Added
- Freestyle recipe entities for standard HA UI:
  - Select entities for process, intensity, temperature, shots (both components)
  - Number entities for portion sizes (ml)
  - Text entity for recipe name
  - "Brew Freestyle" button that reads entity values and brews

### Fixed
- Rename "steam" to "milk" in freestyle UI for clarity (protocol value unchanged)
- Legacy cleanup now preserves `brew_freestyle` button

## [0.7.0] — 2026-03-06

### Added
- Profile select entity with DirectKey-based per-profile brewing
- `brew_freestyle` service for custom drink recipes via TEMP_RECIPE
- `DirectKeyCategory` enum and `get_directkey_id()` calculation
- `services.yaml` for HA service UI
- 15 new tests for profiles, DirectKey, freestyle

## [0.6.6] — 2026-03-05

### Fixed
- Instant entity availability update on BLE reconnect — all entities (buttons, select, sensors, switches, numbers, text) now register connection callbacks

## [0.6.5] — 2026-03-05

### Fixed
- Expand legacy cleanup to handle named recipe button entities (`{address}_brew_espresso`, etc.) in addition to numeric IDs

## [0.6.4] — 2026-03-05

### Added
- Comprehensive test suite: 107 tests covering protocol, BLE client, entities, and integration lifecycle

### Fixed
- Code quality improvements from audit:
  - Fix firmware sensor race with background connect
  - Fix maintenance buttons accessing private client members
  - Fix incorrect `Callable` type annotations in `protocol.py`
  - Fix state sensor returning "unavailable" string instead of `None`
  - Move connection callback registration to `async_added_to_hass`
  - Remove dead code
- Additional audit fixes:
  - Add `pycryptodome` and `bleak-retry-connector` to manifest requirements
  - Fix duplicate device entries in `discover_melitta_devices`
  - Type `async_step_bluetooth` with `BluetoothServiceInfoBleak`

## [0.6.2] — 2026-03-04

### Added
- Initial release of Melitta Barista Smart integration for Home Assistant
- BLE communication via `bleak` with D-Bus Agent1 pairing
- Recipe select entity + brew button pattern (replaces 24 individual buttons)
- 29 language translations
- HACS-compatible structure with GitHub Actions validation
