# Debugging Nivona and Melitta machines

**Testing a Nivona for the first time?** Start with [Capture a status](#capture-a-status). One short sequence with the machine's exact display text is often enough to investigate a missing message. Leave the live BLE debugger disabled for this test.

This guide covers integration **0.99.0b5 and later**. Install the integration through HACS, restart Home Assistant and refresh the browser. If you are testing a beta, choose the requested pre-release when downloading the integration. Sign in as a Home Assistant administrator, open **Melitta** in the sidebar and check the selected machine.

| What happened? | Where to look | What to keep |
| --- | --- | --- |
| The machine asks for something that HA misses | [Recent BLE frames](#capture-a-status) | HX codes just before, during and after the message |
| The connection drops or takes a long time | [System diagnostics](#check-a-connection) | Times of the last advertisement, handshake and valid HX |
| A status looks wrong on a particular model | [Status profile · YAML](#test-a-status-profile) | Comparison report and the expected reading |
| A counter, timer or care warning looks wrong | [Compare snapshots](#compare-snapshots) | A and B with raw values, sources and timestamps |
| A saved Melitta recipe looks wrong | [Recent BLE frames](#read-the-journal) | HC slot, components, portions and a cropped picture of the recipe |

## Capture a status

1. Open **Melitta → Debug tools → Recent BLE frames**. The journal is on the right on a wide screen. On a phone, use **Recent BLE frames ↓** to jump to it.
2. While the machine is idle, expand the numbers under an **HX** row. Note the time and the usual codes for your machine.
3. Watch the next normal use. When the message appears, write down its exact wording, the time and the action immediately before it. Note what HA displays at the same time. Follow the instructions on the machine as usual.
4. Record the first status after the message clears. Use **Pause view** to read the rows, then **Resume view**. Repeated rows may show a count such as **×28**. If the codes never changed, say so.
5. Copy the three sets of numbers into the [report template](#share-a-report) or export a [comparison report](#test-a-status-profile) while the event is still in the buffer. Save the evidence before reloading the integration or restarting HA.

**Example from a Melitta Barista TS Smart** — expand `2/0/0/0/0` to see Ready, no active phase, no information flags, no requested action and 0% progress.

| Position | Melitta | Nivona |
| --- | --- | --- |
| 1 | Process | Process |
| 2 | Active phase | Active phase |
| 3 | Information flags | Machine message |
| 4 | Requested action | Cycle progress |
| 5 | Cycle progress | — |

The numbers are raw codes. A code can mean different things on different boards. Even the progress scale can vary. Some NICR 795 care cycles use 0–1000 for 0–100%. Include the original numbers when the displayed percentage looks wrong.

### Read the journal

The journal keeps up to **100 incoming BLE notifications**. Each row shows the time, byte count and up to 32 bytes in HEX. Expand **Quick reference** for the selected machine.

- **HX** reports current machine status. A local profile can change the displayed meaning.
- **HR** returns a register value. Known registers can show a title, raw value, interpretation and unit.
- **HC** on Melitta describes a saved recipe. It can show the slot, drink and portions even when nobody has started a brew.
- **ACK** and **NACK** mean a command was accepted or rejected. The acknowledgement alone cannot identify the register or verify a changed value.

**Why are some rows just HEX?** A reply may span several notifications. The meaning becomes available when the last fragment completes a valid reply. For example, a Melitta recipe can arrive as 20 + 20 + 20 + 11 bytes. The journal groups matching, verified fragments into one expandable HC row. Partial captures, unclear boundaries, protected data or unknown replies can leave raw rows. Keep consecutive rows together if you need to report one.

### Hide repetitive frames

Open **Hide frames** in either journal. Select a command to hide the whole type, or use **Choose a frame…** to hide just one observed value. Hiding only the usual Ready value leaves unusual HX messages visible. In **Traffic monitor**, RX and TX have separate entries.

Counts cover the current buffer before the text filter and duplicate grouping. Hidden frames continue to count until they leave the buffer. Select a hidden item again or use **Show all** to undo the filter. Pausing freezes the view and its counts while capture continues. **Filters do not remove previously checked rows from an export.** Review the selection before sharing.

## Check a connection

Open **Melitta → System → Diagnostics**. Record **Transport**, **Bluetooth connection**, **Last advertisement**, **Last handshake** and **Last valid HX status** around the drop. Include the machine's power state, your time zone and how long recovery took. If a timestamp is unavailable, say so. An advertisement alone only establishes that HA heard the device.

If only saved values remain, check **System → Status** and the entity's `last_read` attribute in HA. Compare that time with the disconnect. A retained counter can still be useful when the machine is off. Live activity requires a current connection.

## Test a status profile

Open **Debug tools → Status profile · YAML**. This works independently of the live debugger. On a Nivona it uses the selected entry's model profile. On a Melitta, **Demo mode** uses a recording of 200 HX samples from a NIVO 8112. Demo edits are temporary. Mark any demo result as such.

1. For a report with the current profile, leave the YAML as it is and choose **Compare readings**. This compares the built-in profile with the draft on up to 200 recent HX samples. Each row shows elapsed time, the raw codes and both interpretations. Identical columns are fine when reporting an unknown status.
2. To test a mapping, change one observed code under `processes`, `phases` or `messages`. Open **Quick reference** for the available names. For example, `1: GRINDING` in `phases` assigns a meaning to phase 1. Use only a mapping you observed on your model. Message code zero is reserved.
3. Press **Ctrl+Space** on a value or after the colon, or tap **Insert value**. Use the arrow keys and Enter or Tab to insert a suggestion. Escape closes the list. Validation runs automatically. Select an error to jump to its line and column.
4. Choose **Compare readings** again. Check idle and unrelated phases as well as the target message. **Export report** saves the normalized profile, changes, relative HX timeline and simulated event counts. You can export without applying anything.

To compare an earlier recording, use **Import… YAML / HX JSON** with a Home Assistant diagnostic JSON from this integration, a comparison report or a YAML draft. The panel extracts HX samples from the diagnostic locally. **Use recent frames** switches back to the live history. The **↓ YAML** and **↓ JSON Schema** buttons download the draft and validation rules separately.

**Apply locally** saves a validated display profile for this Nivona entry. Automations that react to displayed sensor values can run when those values change. Review those automations first. The profile cannot enable commands, change automatic confirmations or alter native brewing events. **Restore built-in profile** removes the saved override. Review an inactive profile after an update or a model change before applying it again.

### Reading a NIVO 8112 recording

For a previous session, open **Status profile · YAML**, choose **Import… YAML / HX JSON**
and select the integration diagnostic JSON. Choose **Compare readings** and
**Export report**. A screenshot or a Home Assistant activity log does not
contain the raw HX samples needed for this comparison.

Process 4 indicates preparation. Its phases distinguish grinding, coffee,
steam and water. Different drinks can share that sequence. Record the actual
drink and approximate time alongside the report. The report counts observed
events in the recording. It cannot provide a lifetime total. A Home Assistant
button whose state is `unknown` has no known last press time. To check for
a cancellation, look for a `brew_cancelled` event or an explicit abort message.

## Open the BLE debugger

> **Warning — live commands reach your machine.** A confirmed setting change can affect its next operation. Stay with the machine, check which entry is selected and use only the reads needed for your test. No report in this guide requires a write.

1. In HA, go to **Settings → Devices & services**, open the integration and configure the intended machine. Under **Advanced Settings**, enable **Enable the BLE debugger for this machine** and save.
2. Open **Melitta → Debug tools → BLE debugger → Open debugger**. Confirm the model and connection. The available fields depend on the machine. Status-only models such as the NIVO 8112 can still use the passive journal and status editor.
3. When finished, choose **End session** and disable the option again. Leaving the debugger also closes the session. Save your exports first.

### Traffic monitor

The monitor holds up to **200 classified observations**. TX is traffic sent by the integration and RX is traffic received from the machine. This is a rolling application trace. The passive journal and monitor have different limits and count different things.

Select the relevant rows, choose **Export…**, review the result and download `ble-trace.json`. If older rows have been discarded, repeat the selection using the available rows. Melitta HC trace rows contain parsed recipe information and omit raw recipe payloads. Use the passive journal to inspect individual notification fragments.

## Compare snapshots

[Open the BLE debugger](#open-the-ble-debugger), then select **Compare snapshots**. Each capture attempts live reads. Use this only when the machine is ready and the relevant fields are available.

1. Select the same small set of fields for both captures (up to 32). Choose **Capture A · before** and let it finish.
2. Make one observation during ordinary use. For example, note which MyCoffee slot you used and whether it was one or two cups. For a care warning, record the exact message and which routine the machine requested. If the machine is busy, capture HX instead of delaying care.
3. Once the machine is ready again, choose **Capture B · after**. Compare the raw values, sources and times. The fields are read in sequence, so a snapshot covers an interval.
4. Choose **Export…** for the **Copyable issue report** and `ble-snapshots.json`. Save the report before closing the session.

| Source in the report | Meaning |
| --- | --- |
| `ble` | Successful live read at the indicated time |
| `ha` | Previously published HA value with its own timestamp. The raw BLE value is unavailable |
| `missing` | No usable sample. Check the read status, such as busy, disconnected or timeout |

**NICR 778 example** — if available, keep the four suggested fields 621, 630, 641 and 642. Record whether the machine asked for a frother rinse or cleaning. The meaning of 642 is still under investigation. Leave the water filter and its settings alone.

## Decode a request offline

In **Offline decoder**, select the correct brand and variant. Choose **application** for a command and its payload or **transport** for a framed packet. Paste HEX and choose **Decode bytes**. You can also import a previously exported trace JSON (up to 256 KiB). Decoding and importing send no BLE commands.

For example, try these two application messages with a Melitta Barista TS profile.

| HEX | Interpretation |
| --- | --- |
| `48 52 00 16` | HR request for register 22, brew temperature |
| `48 52 00 16 00 00 00 02` | HR reply with raw value 2, high on this model |

The first two bytes identify the command. The next two encode the register. A reply with a numeric value adds four bytes. Without a direction, the decoder labels the short example `ambiguous` because a partial reply can start with the same bytes. Firmware-dependent values may remain numeric when there is insufficient context.

### Request builder

Choose a catalog field and **Read statistic** or **Read setting**. You can edit the request fields, paste an HR or HW request or load a supported TX row from the monitor. **Preview request** checks the draft against the server catalog. Editing or previewing a draft sends no BLE request. **Read from machine** performs a live read.

**Change setting** is for a deliberate, supported HW write. The **Before** value comes from the last successful read in this session, if available. Check the model, register and proposed value. Editing invalidates the preview. **Confirm write** requires a single-use confirmation that expires after 60 seconds. Arbitrary HEX, replay and maintenance starts are unavailable here.

If a write is acknowledged without verification or the outcome is unknown, check the machine and perform a fresh read when ready. **Do not retry blindly.**

## Share a report

Reply to the [matching issue](https://github.com/dzerik/melitta-barista-ha/issues) or open a new one. Paste only the relevant lines or attach one reviewed export. A photo cropped to the machine display can help with translations.

```text
Machine model and firmware =
Integration version and Home Assistant version =
Bluetooth adapter or proxy =
Local time and time zone =
Action on the machine =
Exact display text =
What HA showed instead =
HX before / during / after =
Optional register, raw A and B, sources and times =
Local profile or demo in use =
```

**Check the contents before posting publicly.** Remove serial numbers, BLE addresses, tokens, private profile or recipe names, locations and unrelated device information. Keep full HA diagnostics, unfiltered logs and private YAML comments local. If in doubt, share the three HX rows and the screen text first.
