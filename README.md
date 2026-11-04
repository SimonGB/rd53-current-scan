# RD53 v2 shunt-board current scan

Scan the current supplied to a shunt-regulator testboard and measure its
reference and output voltage. Reuses the HMP4040 and PicoScope 6426E / PS6000A
instrument code from the charge-pump measurement project
(`chargepump_measurement_hmp_settle_guard_20260731.zip`).
Hardware operation has not yet been verified on these RD53 boards.

## Connections

| Instrument | Channel | Connection |
| --- | --- | --- |
| Hameg / R&S HMP4040 | CH2 | Testboard power input and return |
| PicoScope 6426E | CH1 / A | Reference voltage relative to board return |
| PicoScope 6426E | CH2 / B | Output voltage relative to board return |

Use the board's documented input terminals; its pinout is not assumed here.
Both scope channels use DC coupling, high impedance and a configurable probe
attenuation (default x1). Both probe grounds go to the same board return.
This setup is for a single board at a common scope ground; ordinary grounded
probes must not be attached to different floating returns in a serial chain.
Close PicoScope's desktop application before opening the SDK connection.

## Install

Python 3.10+:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Hardware runs additionally require Pico Technology's native **PS6000A** SDK
library (`libps6000a` on Linux), installed from the vendor, and USB/serial access
permissions. `pip install picosdk` installs the Python wrapper, not the native
library. This driver targets the earlier **6426E**; other PicoScope families
require a different driver/API. Windows can use `--port COM3` (choose the actual
port) and `.venv\Scripts\activate`.

## First try: simulated scan

```bash
python scan.py --simulate --start 0.005 --stop 0.050 --step 0.005 \
  --voltage-limit 1.5 --max-current 0.050 --name demo --reverse
```

These numbers are **simulation examples, not validated RD53 board ratings**.
The program never energizes hardware in simulation mode.

## Hardware scan

Set values from the testboard documentation / your established safe operating
limits, then run (all current arguments are in amperes):

```bash
python scan.py --port /dev/ttyUSB1 --channel 2 \
  --start START_A --stop STOP_A --step STEP_A \
  --voltage-limit SAFE_COMPLIANCE_V --max-current SAFE_MAX_A \
  --settle 1 --captures 10 --name board_01
```

Replace the uppercase placeholders with numeric values. The compliance voltage
is the Hameg voltage setpoint: enough headroom for the regulator but within the
board's safe limit. Setting `CURR` controls the current limit. The supply delivers
the requested current only if the load can draw it within the compliance voltage.
Consequently the CSV records actual current before and after the captures;
plots use their average. `CURRENT NOT REACHED` flags deviation greater than
max(0.1 mA, 2% of the current setting); it is a tracking diagnostic, not a
calibrated CC/CV status or a board pass/fail criterion.

Start and stop must be positive. Steps are uniform; the stop is included only
when it lies on the step grid. `--reverse` repeats the highest point and then
scans down, useful for checking hysteresis. Add `--save-waveforms` for every raw
capture; use `--reference-probe 10 --output-probe 10` for x10 probes. Input ranges
are BNC full-scale ±voltages, before multiplying by probe attenuation.
Supported ranges: 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20 V.

The scope connects before power is enabled. The HMP adapter verifies setpoints,
uses staged delays, avoids the old driver's global reset, and disables the
selected output on completion, acquisition failure or Ctrl+C. It does not change
other channels' setpoints/selections. When the master is initially off, it refuses
to enable it if another channel is selected, since that would energize that
channel too. Leave supply front-panel controls untouched during a run.
Output-disable failures are reported as errors: manually verify power is off.
Termination by SIGKILL, loss of PC power or loss of communication cannot guarantee
shutdown, so the programmed hardware current and voltage limits remain essential.

## Saved results

Each run creates `results/<name>/<UTC timestamp>/`:

- `results.csv`: requested/measured current, supply voltage, reference/output
  mean, spread of repeated capture means, waveform RMS noise and peak-to-peak.
- `voltages.png` and `voltages.pdf`: two panels, reference/output versus actual
  supply current, with separate up/down curves.
- `metadata.json`: settings, actual scope resolution, supply identity,
  completion status and shutdown errors. Simulation is explicitly recorded.
- Optional `waveforms_*.npz`: voltage arrays and sample interval in seconds.

Error bars are the sample standard deviation of repeated **capture means**;
they are not the total measurement uncertainty. Waveform RMS noise is reported
separately, and neither quantity includes calibration/probe systematic errors.
The driver rejects scope over-range instead of saving clipped voltage readings.
CSV is flushed after each point, and partial results/plots survive ordinary
exceptions or Ctrl+C. The script does not determine regulator pass/fail thresholds.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover the sweep grid, limits, reverse scan and shutdown on errors/Ctrl+C.
A simulation exercises CSV and plot generation without Pico SDK or hardware.

## References

- [R&S HMP Series manual](https://scdn.rohde-schwarz.com/ur/pws/dl_downloads/pdm/cl_manuals/user_manual/1178_6833_01/HMPSeries_UserManual_en_04.pdf)
- [PicoScope PS6000A programmer's guide](https://www.picotech.com/download/manuals/picoscope-6000-series-a-api-programmers-guide.pdf)
# rd53-current-scan
# rd53-current-scan


## Desktop test station and Venelin ADC support

Update and launch:

```bash
git pull
python -m pip install -r requirements-gui.txt
python gui.py
```

The GUI starts in **simulation** mode. Set the Hameg device (default now
`/dev/hmp4040-1`), choose Pico or Venelin, and assign physical measurement inputs
to board/testpoint pairs. Start/stop controls, live plots, voltage readouts and
progress are included. Current fields in the GUI are **mA**; command-line current
arguments remain **A**. Configure Pico probe factors explicitly to match x1/x10
switches. Input assignments document your physical wiring; software does not
move probes or operate a hardware multiplexer.

- Add independent RD53 board IDs and testpoint names.
- Click a testpoint to select its assignment row; the row fields are editable.
- Load a board photo, enable “Place / move testpoints on click”, and click to add
  a named marker or move an existing one. Coordinates are saved with the profile.
- Save/load JSON wiring profiles, including probe factors, ranges and ADC paths.
  Photo paths are absolute local paths; copy photos separately when moving machines.
- Start a simulated run first. Hardware runs require checking the wiring/limits
  checkbox. Stop requests cooperative shutdown without force-killing the worker;
  closing the window while running requests Stop and defers closure until stopped.
  A single Pico block can take until its acquisition timeout to return.

The default graphic is a **schematic**, not a verified drawing of your PCB.
Vref/Vout are measurement labels, not inferred connector or TP numbers. Supply
safe ratings and physical testpoint positions from your actual board documentation.

### Venelin setup

Use the updated `SimonGB/pmod_adc` checkout and build its C++ helpers first.
The scan uses `install/bin/pm_adcs_quick_ini` for normal initialization at the
selected sample rate and `pm_adcs_startl` for fresh finite records. Set its serial
port at build time as described in that project's README. Close its GUI and
other acquisition processes before running this station; helper initialization
stops an existing board stream.

In the Venelin GUI tab choose that repository's root, `exe/pgm/config.toml`,
and the decoded data path (normally `exe/pgm/fadc.dat`). The helper's compiled
output path must match the selected data path. Select a sample rate of 250,
500, 1000, 2000, 4000, 8000, 16000 or 32000 S/s. The new adapter controls only
one ADC motherboard and its PMOD1..6 modules.

Channel IDs are physical `PMODn_Ch0..7` identities. The adapter derives sparse
acquisition masks, then matches decoded file-header identities to channels;
it never assumes that CSV column number is the global channel number. Input
profiles come from the TOML `[BoardInputs]` and `[Calibration]` sections:

- `dV`: signed ADC code × connector full-scale voltage / 2^(bits−1).
- `I`: convert shunt voltage, then divide by configured measurement shunt ohms.
- `aV`: use its configured absolute-voltage full-scale span.

Fitted types/gains must agree with the hardware. Software cannot turn an I input
into a dV input. The adapter applies nominal configured scaling; it **does not
import the PMOD GUI's separate two-point calibration records**. It does not run
zero calibration. ADC full-scale clipping, missing inputs, malformed/short
captures, acquisition timeouts and unchanged output files cause an error and
supply shutdown. A frame's physical inputs are sampled together; consecutive
captures and Pico versus ADC runs are not synchronized with each other.

Example using a wiring profile (replace its ADC paths first):

```bash
python scan.py --profile profiles/venelin-example.json \
  --port /dev/hmp4040-1 --start 0.005 --stop 0.050 --step 0.005 \
  --voltage-limit 3.5 --max-current 0.450 \
  --sample-rate 1000 --capture-time 0.1 --captures 10 \
  --name board1_adc --reverse --save-waveforms
```

These current/voltage values reflect the earlier bench command and are not
universal RD53 ratings. `profiles/pico-example.json` preserves A/B wiring with
x1 factors; adjust them if your probes are x10. Add `--simulate` to test either
profile without hardware. Original scans without `--profile` remain supported.

### Multiple RD53 boards

Multiple board IDs may be monitored during one shared Hameg-channel current
sweep. The Pico adapter currently supports **two total mapped inputs**; these
can be on different boards only when their measurement returns permit it. The
Venelin adapter can select up to **48 inputs** across six PMOD modules, subject
to installed modules and their fitted input types. This update does not control
multiple independent supplies or sequence separate boards with relays.

For a serial chain, verify differential-input common mode, amplifier supply
rails and total chain voltage against the actual ADC board documentation. The
board quickstart gives a nominal differential common-mode range of 0..27 V;
ordinary Pico probes share ground, and ADC inputs are not isolated. Physical
wiring must not short floating board returns together.

### Mapped output and fluctuations

Mapped runs create `measurements.csv` in **long format**, one row per board /
testpoint / current point, plus `mapped_voltages.png/.pdf` and metadata containing
the complete wiring profile, input scaling and run status.

- `capture_std`: standard deviation between repeated record means (plot bars).
  Empty when only one capture exists, since that statistic cannot be estimated.
- `sample_std`: sample standard deviation across all recorded samples, including
  between-record shifts.
- `within_capture_rms`: RMS fluctuations around each record's own mean.
- `peak_to_peak`: maximum minus minimum across all captures at that point.

V channels use V and I channels use A for these statistics. None of these is a
calibrated total measurement uncertainty. Samples can be correlated; increasing
sample count alone does not eliminate systematic errors. Raw `.npz` files store
scaled signals and nominal sample interval; acquisition gaps between records
are not part of that interval.

### Useful next additions

Prioritize a measured gain/offset calibration with provenance; voltage/temperature
abort thresholds; repeat-scan overlays and board comparison; automatic settling
detection; long-duration drift monitoring; and load-step measurements. Later,
add topology profiles for parallel/series/mixed configurations, independent supply
channels and hardware switching only after the corresponding wiring and hardware
interfaces are defined.

### Linux GUI startup: GNOME antialiasing schema error

If startup aborts with `org.gnome.settings-daemon.plugins.xsettings` missing
`antialiasing`, the desktop GTK/GNOME theme integration is incompatible with
its loaded settings schema. On Linux this GUI now selects Qt generic theming
and Fusion style before constructing QApplication. These settings apply only
to this process; the system desktop configuration is unchanged.

Update with `git pull` and launch `python gui.py`. For an older checkout, try:

```bash
QT_QPA_PLATFORMTHEME=generic QT_STYLE_OVERRIDE=Fusion python gui.py
```

To explicitly opt back into native desktop themes, use
`RD53_NATIVE_QT_THEME=1 python gui.py`. This bypass has been startup-tested
in an offscreen environment; the reported desktop crash cannot be reproduced
without the bench computer\x27s library/schema combination.

### Run comments

Use the GUI's **Comments** tab before starting a scan. Notes are stored in
`comments.txt`, run metadata and the `comments` column of every CSV row.
Multiline text is preserved with CSV quoting. The field remains editable during a run. Each update is saved with a UTC timestamp and revision; completed CSV rows retain their original point-specific note snapshot. Notes remain
in the GUI for the next run; edit or clear them as needed.

The CLI also supports `--comments "Board 1; probes x10; room temperature 23 C"`
with or without a wiring profile.

### Input types shared with the PMOD GUI

The RD53 adapter now loads `gui_board_inputs.json` beside the selected
`config.toml`, when present. This is the input setup saved by the PMOD GUI;
it takes precedence over TOML input profiles. Invalid saved setups abort
instead of silently reverting. Without a saved setup, explicit TOML profiles
still override the confirmed RD53-rig defaults:

| Modules | Current inputs | Differential voltage inputs | Absolute voltage inputs |
| --- | --- | --- | --- |
| PMOD1/2 | Ch0 | Ch1..Ch5 | Ch6/7 |
| PMOD3..6 | Ch0, Ch3 | Ch1, Ch2, Ch4, Ch5 | Ch6/7 |

Use **Venelin / ADC → Show effective ADC types / units** to inspect the selected
inputs, their engineering-unit full scale and the active settings source before
running. If an existing saved setup or explicit TOML profile still identifies
PMOD1 Ch3 as I, correct it in the PMOD GUI's input editor and save, then restart
the RD53 acquisition. Do not simply relabel old data: an incorrect type changes
the numeric conversion as well as the unit.

At nominal scales, a raw half-scale code on a dV input means 1.8 V; treating it
as an I input with 12 mV full scale and a 5 mOhm measurement shunt instead yields
1.2 A. Both the type and the full-scale/shunt settings must match fitted hardware.
The RD53 live plot now separates V and A signals onto distinct labelled axes;
CSV remains in V/A, while the swept Hameg current axis is displayed in mA.
The example Venelin wiring now uses Ch1/Ch2, leaving the fitted Ch0 current input
unassigned. Existing user wiring profiles retain their explicit assignments.

### Multi-PMOD initialization and timeout diagnostics

The RD53 station now derives the ADC chip mask from the mapped inputs and
passes it to `pm_adcs_quick_ini` together with an active DRDY chip and transfer
width. Channel readout masks and initialized ADCs therefore describe the same
modules. PMOD1 + PMOD2 uses chip mask `0x3`; PMOD2 alone uses `0x2` and DRDY
chip index 1. Only actually installed/connected PMOD modules should be assigned.

Update and rebuild the PMOD helpers once:

```bash
cd ~/pmod_adc
git pull
bash scripts/build.sh
```

Then update this repository and relaunch the GUI. Local tracked configuration
changes may require preserving/stashing them before pulling. Initialization
options are checked with `--dry-run` before hardware access; outdated helpers
produce an actionable rebuild error. An ADC test record is now acquired before
the Hameg is connected/enabled. This record is discarded, and does not program
ADC zero offsets. If it fails, the scan does not energize the DUT.

Timeout messages include selected chips, DRDY selection, mapped channels, rate,
sample count and the helper's captured output. This is a diagnostic improvement,
not a guarantee that a disconnected module, bad serial link or overloaded stream
can acquire successfully. Current updated PMOD helpers support rates through
32000 S/s (above 8000 requires global chopping disabled, selected automatically
by their initialization parser); high-rate reliability remains hardware-dependent.

### Editing comments while running

The Comments tab is editable during acquisition. Edits are saved immediately
in `comments.txt` and `comments_history.json`, including UTC time, revision and
last completed point. This remains active while a helper is waiting or blocked.
Each completed CSV point gets a snapshot of the current text and its revision;
prior rows are not rewritten. Final metadata contains the latest text/revision.
The history also survives ordinary errors or stopping a scan. Edits made after
the GUI marks the run stopped/completed are for the next run.


## Faster setup for several RD53 boards

![Multi-board GUI](assets/gui-five-boards.png)

Select **Venelin**, then **Quick setup…**. Enter the total board count, select
whether new boards copy the selected board's testpoints/photo or a standard
Vref/Vout (optionally Vin) template, and list the PMOD modules actually installed.
Automatic assignment proposes unused fitted dV inputs for voltage testpoints and
I inputs for current testpoints. Existing boards and assignments are preserved;
insufficient inputs produce an error without partly changing the setup.
Review the resulting wiring table and physically connect those inputs before
verifying wiring and starting a hardware scan. Auto-assignment does not switch
probes or connections. Unknown/custom testpoint names default to voltage unless
their profile has `"unit": "A"`; standard Iin/Iout/Iload/Ishunt names use current.

**Board tools** also provides bulk Add boards, Duplicate selected, Auto-assign,
Remove selected board, photo/PDF import and profile save/load. New boards inherit
testpoints/photo; input assignments are never duplicated onto already-used inputs.
Use **Include in scan** to temporarily exclude a board without deleting its
configuration. This selection is honored by GUI and profile-based CLI scans.

Click a testpoint marker, then **Remove testpoint**, to delete it and its input
assignment on that board. Other boards remain unchanged. Double-click a mapping's
input cell for a dropdown showing channel IDs and configured fitted types/units.
The default wiring table and live plot show the selected board; enable **All
wiring rows** or **Plot all boards** for comparison.

### Photos, thesis figures and window sizing

Photos retain their native aspect ratio and are centered with margins instead
of stretched. Testpoint coordinates and click detection use the same image
rectangle. Setup controls scroll on smaller screens; Start/Stop remain outside
the scrolling area, and long readouts no longer impose a huge window width.

The Zorn thesis source was verified from the FH Dortmund publications listing,
but its OPUS PDF download returned a bot-verification page during this update.
No thesis image has been bundled or substituted. Use **Board tools → Import
thesis PDF figure…** with a locally downloaded copy of `Masterthesis_Zorn.pdf`.
The importer presents embedded images, prioritizes pages mentioning test boards,
and saves the selected figure locally with source filename/page metadata.
Import it before duplicating a board to share the image. Marker positions remain
unverified until matched to your actual PCB. The PDF import dependency is included
in `requirements-gui.txt`; your original PDF is never modified or uploaded.

Source: Jendrik Zorn, master's thesis, FH Dortmund, August 2019;
[faculty listing](https://www.fh-dortmund.de/personen/Michael-Karagounis/index.php?loc=de-DE),
[thesis](https://opus.bsz-bw.de/fhdo/files/3054/Masterthesis_Zorn.pdf).

### Faster ADC acquisition and concurrent processing

Venelin now collects one finite record per current point for **all mapped inputs
at once**, then splits it into `--captures` consecutive equal-length windows.
For 10 windows, the helper launch count falls from 10 to 1 per point. Total
recorded signal duration stays approximately `captures × capture_time`; the
settling delay also stays unchanged. The one-time acquisition preflight remains.

`capture_std` now measures the spread of these consecutive window means for ADC
runs; these are not independent restarted captures. Within-window RMS and pooled
sample standard deviation retain their previous definitions. Pico still uses
separate captures. Metadata records `acquisition_mode` so the distinction is clear.

Signal statistics use a bounded two-worker pool. Raw-file compression can overlap
the next current step's supply programming/settling; only one pending raw save is
retained. The shared ADC/FPGA serial link still has a single owner. Starting one
acquisition process per RD53 board would contend for that link. Redundant supply
voltage readout before acquisition has been removed; current checks remain.

`metadata.json` includes per-point acquisition/elapsed timing to diagnose remaining
overhead on the bench. Five-board GUI simulation and helper-batching tests passed;
no hardware speedup factor is claimed until measured on the actual setup.


## Side-by-side assignment, sweep styling and run-time estimates

**All boards · assign inputs** is now the default view. Every RD53 board has a
card with its image, inclusion checkbox, testpoint input dropdowns and latest
readings. Assign channels directly on any card without switching the selected
board. Inputs already assigned to other testpoints are disabled in the dropdown;
choose **Not assigned** to release one. Channel tooltips show the full fitted
input type/unit. Editing is disabled during acquisition, while comments remain
editable. Cards remain in a horizontal row with scrolling on narrow screens.

Clicking a marker focuses its input selector and the corresponding wiring row.
Use **Selected board · place markers** for the larger image when positioning
markers. Quick setup, templates, automatic assignment, deletion and profiles
continue to work with the overview.

Upward curves use a **solid line with filled circles**. Downward curves use a
**dotted line with hollow downward triangles**, in the **same color** as the
upward curve for that board/testpoint. Live plots, mapped PNG/PDF exports and
legacy scan plots follow the same convention. Filtering boards does not change
a signal's color within a run.

The label next to the percentage bar shows an approximate total time before
Start, then approximate time remaining. Initial estimates use point count,
reverse sweep, recording duration, settling and provisional initialization/
readout/finalization overhead; simulation uses a shorter timing model. After
completed points, the estimate adapts using recent point-to-point durations.
During file saving/plotting after the last point it shows **Finalizing…**;
completion/stopping shows elapsed time. Estimates are indicative, not a timeout
or a guarantee: device initialization, blocked reads and file I/O can take longer.

Validation: 28 automated tests passed, including direct assignment on board 3
without switching views, input conflict prevention, time-estimate refinement and
matching export styles. A simulated five-board, 20-point scan verified card
readouts, editing interlocks and final ETA state. No instrument protocol or
hardware timing settings changed in this GUI update.

### Automatic up/down comparison plots

The GUI has separate **Up sweep** and **Down sweep** live tabs. Each board uses
one consistent color: Vin is dotted with open circles, Vout is solid with open
squares in both directions. The legend is inside the plot, with Vin and Vout
next to each other for each board. Other testpoints remain visible; current
and voltage channels use separate axes. The “Plot all boards” control applies
to both live tabs; saved plots always include all measured boards.

After a mapped scan, the run folder automatically receives
`mapped_voltages_up.pdf/.png` and, when a downward sweep was acquired,
`mapped_voltages_down.pdf/.png`, in addition to the existing overview plots.
The **Plot title** and **Plot maximum [mA]** fields default to
“5 RD53b in parallel” and 100 mA (the lower plot limit is 0 mA).
Change the title for other wiring arrangements. These display limits do not
change the acquisition or remove any saved samples. Both settings are recorded
in metadata; CLI equivalents are `--plot-title` and `--plot-max-ma`.

Exports use serif fonts, inward ticks, a dashed grid and 300 dpi PNG output.
They use Matplotlib text rendering and require no external LaTeX installation.

The editable **Configuration** field adds a small boxed note to both live and
exported sweep plots. Its current default is
“3 serial domains: Boards (1 & 2) → (3 & 4) → 5”; clear the field to hide it.
The default title is now “5 RD53b in 3 serial domains”. Set both fields to match
the actual wiring for each run. Configuration text is saved in metadata and is
also available via `--plot-configuration`.

### Replot an existing run

From the repository directory, run:

```bash
python sweep_plots.py results/RUN_NAME/TIMESTAMP/metadata.json
```

A run directory or `measurements.csv` path also works. This reads the saved title,
configuration visibility/text and current range from metadata and regenerates the
up/down PDF and PNG files. Override older runs or change the presentation with:

```bash
python sweep_plots.py results/RUN_NAME/TIMESTAMP \
  --title '5 RD53b in 3 serial domains' --max-ma 100 \
  --configuration '3 serial domains: Boards (1 & 2) → (3 & 4) → 5'
```

Use `--no-configuration` to hide the note, or `--output /path/to/plots` to save
elsewhere. Existing plot files with the same names are replaced.

The GUI's **Show configuration box** checkbox controls visibility without deleting
the editable text. Live plots use the blue background and brighter colors and
continue updating during acquisition; PDF/PNG exports retain the white style.
# Abort reasons and measurements between boards

Clicking **Stop**, or closing the window during a scan, immediately requests the
existing safe shutdown and opens a required reason dialog. Shutdown continues
while you type. The reason cannot be left blank or dismissed; save it before
starting another run or closing the application. It is stored in `abort.json`
and in `metadata.json` under `abort`, with the request time, reason time and
last completed point. Your comments remain separate. An interrupted process
before the reason is entered leaves `reason_pending: true`. Automatic stops
caused by a comments saving error record the error as their reason.

For a voltage between nodes, select **Venelin / ADC → Add connection…**:

1. Choose the positive and negative endpoints. Each physical board offers GND
   and its named testpoints; **Global / GND** names your setup's chosen reference.
2. Choose an unused **dV** input and physically wire its + and − terminals to
   the corresponding endpoints. For example, `board2 / GND − board1 / GND`
   measures the ground difference, while `board2 / Vout − Global / GND`
   measures output voltage relative to the global reference.
3. Verify the wiring, both pins' common-mode limits, and the differential range,
   then scan normally. The ADC inputs are not isolated. This feature does not
   connect, switch, or isolate nodes. Do not connect scope ground clips between
   different grounds; this feature is restricted to Venelin differential voltage
   inputs, rather than the shared-ground Pico channels.

A **Connections** card appears beside the physical boards. It supports direct
input reassignment, include/exclude, live values and normal up/down plots.
Measurements use one physical ADC input per connection and keep its signed
voltage and statistics; they are not computed by subtracting separate captures.
The CSV adds `positive_endpoint` and `negative_endpoint`; the saved profile
retains structured endpoints. Existing profiles continue to work.
Remove a connection with **Remove testpoint** on the Connections card, or clear
its input assignment to leave it out of a scan. Deleting a referenced board or
testpoint removes its dependent connections. Disabling a physical board also
excludes connections referencing it from that scan. Auto-assign skips the
Connections card and preserves its assigned inputs even when replacing the
physical board assignments.

Validation: 38 unit and offscreen GUI tests, including signed differential data
and CSV endpoints, wrong-input rejection before supply connection, immediate
stop with a required reason, persistence after shutdown, and abort before the
first point. Hardware common-mode limits and wiring require verification on
the actual setup.

### Voltage-drop subplot and opening saved runs in the GUI

**Show Vin − Vout subplot** adds a second panel to both sweep directions and their
PDF/PNG exports. Each curve is the signed local input-minus-output voltage for
one board, paired by acquired scan point and direction. Missing, ambiguous,
non-voltage and cross-board connection measurements are excluded, without
interpolation. The voltage drop is not a measurement of shunted current or power.
Use matching local references for Vin and Vout. Uncertainties are not inferred
from independent captures for this derived curve.

Click **Open old measurements…** in the GUI header, then select `metadata.json`
or `measurements.csv`. A separate window opens with blue up/down plots, a board
filter, editable title/configuration/range, both visibility checkboxes, zoom/pan
toolbars and **Export displayed plots…** for white PDF/PNG output. Plot changes
update immediately; this viewer does not connect to instruments or replace live
scan data, wiring or settings. Original CSV and metadata files remain unchanged.
Exports ask before replacing existing sweep plot files.

The voltage-drop checkbox defaults on for new and old runs. Its state is saved
in new-run metadata; CLI options `--plot-hide-difference` (scan) and
`--no-difference` (`sweep_plots.py`) hide the derived panel. If no valid Vin/Vout
pairs are available in the displayed range, the extra panel is omitted.


### Stable sweep controls and four PicoScope inputs (October 2026)

The **Sweep mode** selector offers **Current** and **Voltage** without rearranging
the scan setup. The Start / Stop / Step fields stay in the same rows and show
mA or V as appropriate. Each mode remembers its own scan values. In voltage
mode the **Current limit [mA]** is a fixed protective ceiling; the
**Maximum voltage [V]** limits the requested voltage range. Set both to
verified safe values for the connected chip(s) and check the HMP readback.

Live plots use **measured current (mA)** for current scans and **measured
voltage (V)** for voltage scans. Saved CSV rows include `sweep_mode`,
`voltage_set_V`, `voltage_measured_V` and `current_measured_A`. A
reopened run uses its **recorded** sweep mode even if the main GUI has since
switched to another mode. Empty live charts display the selected axis label.

The PicoScope backend now accepts **one to four distinct BNC channels A–D**
in the existing wiring editor. For each mapped input set the physical channel,
probe attenuation and analog range. All selected channels are configured and
captured in the same block, with individual overflow checks. The PicoScope
driver retains the older two-channel tuple-returning interface for legacy
scripts; mapped acquisition uses its dictionary-returning multi-channel mode.
Depending on the selected channels, timebase and instrument model, the driver
may need to reduce ADC resolution from 12 to 10 or 8 bits. Verify the reported
actual resolution and sampling rate before interpreting the noise floor.

**Electrical warning:** Four BNC probes do not provide four isolated grounds.
The PicoScope input returns are common: never clip them to separate floating
serial-powering domains. For floating-domain comparisons use correctly rated
differential/isolated instrumentation instead.

After pulling the update, run `python -m unittest discover -s tests` and use
**Simulation (no hardware)** for the first voltage sweep. Hardware acquisition
with four physical Pico probes has not yet been verified.


### Optional individual testpoint colors

The wiring assignment table now includes **Plot color**. Double-click a color
cell to choose a specific line color, or select **Use board color** to restore
automatic coloring. **Auto** is the default: all signals belonging to the same
board retain the same color, just like previous versions. Overrides apply to
both live (dark) and publication (white) plots, including up/down sweeps.
Color selections are included in saved wiring profiles and each newly recorded
measurement CSV so that reopening and exporting an old measurement reproduces
the selected colors. Older profiles and CSVs without a color field still work
and use automatic board colors.

Changing a color in the main GUI after a measurement updates the current
in-memory figure and **Save Plots** output. It does not rewrite the original
measurement CSV or metadata, which preserves what was recorded during acquisition.


### Plotting styles per testpoint and unified axis maximum

The testpoint assignment table's final column is now **Plotting**. Double-click
it to open the plotting editor. **Auto** retains the previous behavior:
same board colors and the usual Vin/Vout dotted/solid lines and marker shapes.
**Custom** lets you independently choose a color, a line pattern
(solid, dashed, dotted, dash-dot, or no line), and a symbol
(circle, square, triangles, diamond, cross, plus, star, point, or none).
Each individual Custom field also has an Auto/default option.
The choice is saved in wiring profiles and in new measurement CSV rows
(`color`, `linestyle`, `marker`), so that reopening a saved run and exporting
it will reproduce the selected presentation. Existing profiles and CSV files
with no style fields remain supported.

**Plot maximum** is now a single control. Its label and units follow the
selected sweep mode and it remembers separate current and voltage values.
The recorded run mode determines the displayed axis after acquisition.
The automatic plot export now applies `plot_max_v` for voltage sweeps
(instead of erroneously using the current-sweep 100 mA limit).
For previously saved voltage scans, use **Open old measurements…** and change
the axis maximum before pressing **Save Plots…** to regenerate the old files.

Validation: `python -m unittest discover -s tests`.


### Re-style archived measurements (without modifying original data)

Use **Open old measurements…** and select the saved `metadata.json` or
`measurements.csv`. The archive window now contains a **Testpoint plotting**
table with a **Plotting** column. Double-click any signal to select
**Auto** or a **Custom** line color, line pattern and marker. Changing one
signal updates both upward and downward figures immediately; other boards
retain their existing colors.

Click **Save Plots…** to export PDF and PNG as before. The archive editor
also writes `plot_presentation.json` to the chosen export folder, containing
the title, configuration, visibility, axis maximum and the selected styles.
The original `measurements.csv` and `metadata.json` are **never changed**.
When saving to the run's own folder, reopening that measurement restores these
presentation edits. `sweep_plots.py` also respects that file when it sits
beside the original run. When saving elsewhere, copy the JSON sidecar back
into the original run folder if you also want the next reopen there to restore
the edits.

Run `python -m unittest discover -s tests` to check the archived plot
style/export round trip.


## Compare current sweeps while varying external Rext (Zorn Figure 4.15)

Use **Compare Rext sweeps…** in the GUI header or run
`python rext_compare_gui.py results/board1`. This is a *read-only* analysis
window: no connection to the Hameg, PicoScope, or Venelin ADC is made.

For automatic grouping, give each acquisition a configuration such as:

`board #1 in SLDO mode - Rref = 150kOhm, Rext = 750 Ohm`

Keep the rest of the configuration text consistent between scans, and change
only `Rext`. Accepted values include `750 Ohm`, `750 Ω`, and
`0.75 kOhm`. The acquisition configuration is read from
`metadata.json → settings → plot_configuration`, not from the run
folder's arbitrary display name or any later `plot_presentation.json`
edits. Scans without a unique `Rext` are skipped.

The comparator searches the selected results folder recursively for
`measurements.csv` and `metadata.json`, groups matching configurations
by board and all parameters *other than Rext*, and displays a run table.
For repeated runs at one Rext, the newest is checked by default; older
runs can be selected manually. Only genuine **current sweeps** are
eligible. Select a **single voltage testpoint** (VIN, VOUT, VREF, etc.)
which is present in every run, and an **up** or **down** sweep.
It plots that signal versus the **measured input current** (mA),
with one line for each selected Rext.

Optional **linear fits** use
`V = R_slope * I + Vofs` where `I` is in amperes. Accordingly,
`R_slope` has units of ohms. The fit accepts only points inside
the **manual fit-current interval** and below an optional
**maximum voltage** (default 2 V). The tool does *not* claim
that all measurements below 2 V are automatically linear. Fits
require at least three distinct currents; failed fits are reported,
not silently discarded. It shows slope, offset, R² and point count.

Click **Save PNG/PDF + fit CSV…** to write `rext_comparison.png`,
`rext_comparison.pdf`, and (when fitting is enabled)
`rext_fit_results.csv` to a separate output folder. The companion
`rext_comparison_manifest.json` records the selected source runs, resistor
values, voltage channel, sweep direction, and fit/plot intervals for
reproducibility. Original measurement folders are never modified.

Headless alternative:

```bash
python rext_compare.py results/board1 --board board1 --signal Vin \
    --direction up --fit --fit-min-ma 20 --fit-max-ma 120 \
    --fit-max-voltage 2.0 --max-plot-ma 200 \
    --output results/rext_comparisons
```

When more than one configuration family matches, add
`--family "rref = 150kohm"`; without disambiguation the CLI
lists available families instead of mixing different configurations.
Test the discovery/fit logic with
`python -m unittest tests.test_rext_compare` (or run all tests
via `python -m unittest discover -s tests`).


### Figure 4.16: fitted slope and offset versus Rext

The **Compare Rext sweeps…** window now has two plotting tabs:
**VIN vs current · Fig. 4.15** (measured voltage versus measured input current)
and **Slope and Vofs vs Rext · Fig. 4.16**. Both use the same selected runs,
voltage testpoint, sweep direction, and adjustable current/voltage fitting
interval. The checkbox now controls only whether dashed fitted lines are
superimposed on the first tab. Parameter fits for the second tab are always
calculated, even when that checkbox is off.

The second tab shows two panels:
- `R_slope` (Ω), from the slope of `V = R_slope * I + Vofs`, against `Rext` (Ω).
- `Vofs` (V), the fitted intercept, against `Rext` (Ω).

Each successful fit contributes one data point. Repeated measurements at
the same resistor value are kept separate; failed fits remain reported in
the status panel and CSV but are not shown as points. Vertical error bars
are the **ordinary, unweighted least-squares standard errors** estimated
from fit residuals. They are *not* a complete measurement uncertainty:
correlated scan-point errors, instrument accuracy, current-meter calibration
and systematic shifts are not included. Fit range selection matters
especially in the startup transition.

**Save PNG/PDF + fit CSV…** now also exports
`rext_fit_parameters.png` and `rext_fit_parameters.pdf`, in addition to
`rext_comparison.png/.pdf`, `rext_fit_results.csv` and the source
manifest. The fit CSV includes `slope_error_ohm` and `offset_error_v`.
The CLI creates parameter figures when invoked with `--fit`.


### Compare fixed-Rext offset-voltage scans

The **Compare sweeps…** window now has a **Vary parameter** selector:
**External resistor (Rext)** (existing behavior) or
**Configured offset voltage (Voffset)**. The second option overlays one
measured voltage (such as VIN) versus measured input current while holding
the **Rext text and every other configuration parameter unchanged**.

Use consistent acquisition configuration text, for example:

```text
board #1 in SLDO mode - Rref = 150kOhm, Rext = 750 Ohm, Voffset = 0.4 V
board #1 in SLDO mode - Rref = 150kOhm, Rext = 750 Ohm, Voffset = 0.6 V
board #1 in SLDO mode - Rref = 150kOhm, Rext = 750 Ohm, Voffset = 0.8 V
```

The parser recognizes `Voffset`, `V_offset`, `Voff`, `Vofs`, and
`offset voltage`, with signed numeric values and units `V` or `mV`.
To reliably match families, prefer the exact same name, order, and formatting
for all fixed settings; vary only the numeric offset voltage. In this
comparison, **Voffset is the configured external setting**. The fitted
`Vofs` is a *different quantity*: the intercept from the linear model
`Vmeasured = Rslope * Iin + Vofs`.

The first plot overlays the selected measured-voltage curves labeled
`Voffset = ... V`; the second plot displays the **fitted slope (Ω)**
and **fitted intercept Vofs (V)** versus the configured offset voltage.
Fits use the same adjustable current interval and voltage cutoff. The
existing **Rext comparison** behavior is unchanged.

Files saved in offset mode are named
`offset_setting_comparison.png/.pdf`,
`offset_setting_fit_parameters.png/.pdf`,
`offset_setting_fit_results.csv`, and
`offset_setting_comparison_manifest.json`, separately from Rext plots.

For command-line use:

```bash
python rext_compare.py results/board1 --vary offset --board board1 \
    --signal Vin --direction up --fit --fit-min-ma 20 --fit-max-ma 100 \
    --output results/offset_comparisons
```

Use `python -m unittest tests.test_rext_compare -v` to run the parser,
grouping, fit and GUI-switch regression tests.


### Intermittent HMP4040 current-setpoint readback mismatches

When a current-sweep step is programmed, the HMP4040 scan adapter verifies
`CURR?` against the requested **programmed current limit** (not
`MEAS:CURR?`, which reads actual load current). On some scans, `CURR?`
immediately after a write may still report the previous step—for example,
requesting 1.155 A on the down sweep but observing 1.165 A.

Instead of aborting on the first mismatch, the adapter now checks again
after 120 ms. If both checks fail, it **reapplies the identical requested
setpoint once** and verifies up to two additional times. The existing
0.1% (or minimum 10 μA) acceptance tolerance is **not** relaxed. If the
readback remains wrong, the scan stops and uses the existing output shutdown
path. Transient recoveries are printed in the run log with the sequence of
readbacks. No scans are continued at a knowingly incorrect current setting.

To diagnose a persistent mismatch, check that no other software controls
the same HMP channel, inspect the instrument's channel selection and setpoint
on its front panel, and run
`python -m unittest tests.test_current_setpoint_retry -v`.
Retries are deliberately bounded; they are not a substitute for verifying
supply current, voltage compliance, and circuit safety.


### Automatically suggested sweep parameters (including Vofshalf)

**Compare sweeps… → Vary parameter** searches the original
`metadata.json → settings → plot_configuration` values and suggests the
numeric assignments it finds. For example, with

`board #1 in SLDO mode - Rref = 150kOhm, Rext = 750 Ohm, Vofshalf = 0.4 V`

the dropdown offers **Rref**, **Rext**, and **Vofshalf**, as well as the
older built-in options for compatibility. Choose **Vofshalf** to group only
runs with the *same board, Rref, Rext and other configuration text* while
varying the value of Vofshalf. The table column, overlay legends, parameter
summary x-axis and output filenames adapt to the selected parameter.

Recognized assignments have names and numeric values separated by `=` or
`:`, in the comma-separated or ` - `-separated configuration format.
For known physical units, `400 mV` and `0.4 V` are treated as the same
value; `0.75 kOhm` and `750 Ohm` are likewise normalized. The
*variable's* name and value are parsed, while the unvaried configuration
text is kept in the grouping key. Keep fixed settings consistently named,
ordered and formatted to avoid splitting otherwise equivalent families.
The fixed resistor and the measured/fit intercept **Vofs** are not inferred
from the configured **Vofshalf**.

Both GUI and CLI support the discovered parameters. For example:

```bash
python rext_compare.py results/board1 --vary vofshalf --signal Vin \
    --fit --fit-min-ma 20 --fit-max-ma 100
```

This generates `vofshalf_comparison.pdf/.png`,
`vofshalf_fit_parameters.pdf/.png`, and `vofshalf_fit_results.csv`
without changing original measurements. The original fixed-name Rext
comparisons remain available.


## Current-step startup / ramp-history test

`startup_sequence_test.py` is a separate, bounded characterization script
for checking whether a regulator starts depending on **how input current is
applied**, not merely on the final programmed current. It reuses the existing
HMP4040 current-limit driver (including strict setpoint verification) and
the existing **mapped PicoScope** voltage acquisition.

It supports:
- `direct`: output OFF, then enable at the specified target (default 25 mA).
- `staircase`: output OFF, enable at first step, then 5/10/.../80 mA.
- `both`: separate staircase and direct starts, each preceded by OFF.
- `recovery`: a staircase followed by a direct start after a full OFF interval.

Choose `--dwell` (seconds spent at each level), `--off-time`
(seconds between starts), `--repeats` and current amplitudes. Each step
records the *programmed* current limit, measured input current/voltage,
mapped Pico testpoint mean voltages, a simple `started` flag based on
Vout >= `--startup-threshold-v`, and elapsed/command times in
`startup_steps.csv`. `metadata.json` records the exact settings and
outcome. `startup_comparison.png/.pdf` shows Vout versus current
for each sequence/repetition. Threshold classification is a convenience:
inspect VIN/VOUT/VREF plots and avoid treating a voltage threshold as
proof of stable internal regulation.

**First test without energizing hardware**:

```bash
python startup_sequence_test.py --simulate --voltage-limit 2.5 \
    --max-current-ma 100 --sequence both --direct-ma 25 \
    --target-ma 80 --step-ma 5 --dwell 1 --off-time 3 --repeats 3
```

**Hardware after verifying absolute board-safe limits, local ground references,
bonding, and no other process is controlling the supply**:

```bash
python startup_sequence_test.py --arm --profile my_wiring.json \
    --port /dev/hmp4040-1 --channel 2 --voltage-limit 2.5 \
    --max-current-ma 100 --sequence both --direct-ma 25 \
    --target-ma 80 --step-ma 5 --dwell 1 --off-time 3 --repeats 3
```

The example 2.5 V is **illustrative**, not a verified safe regulator limit:
replace it with a value validated for the exact board and configuration.
The script rejects currents above your chosen `--max-current-ma`,
rejects compliance >3.5 V or >2 A maximum current as guardrails,
and refuses real-hardware operation without both `--arm` and a
verified `--profile`. It shuts down the selected HMP output on
normal completion or on errors and writes data after each step.
**Do not use an oscilloscope channel ground on a floating serial
powering node.** Standard PicoScope channel BNC grounds are common.

A Hameg command-sequence staircase does **not** directly measure a physical
current slew rate in mA/µs or a startup delay: USB/serial command timing,
the HMP current-loop dynamics and the board's capacitance all contribute.
Use an oscilloscope capture synchronized to an *actual measured current*
edge for quantitative rise-time/latency analysis; the step script is a
reproducible screen for startup success/hysteresis.

Tests: `python -m unittest tests.test_startup_sequence -v`.


## Rigol DG4162 frequency-step sweep (voltage modulation)

`dg4162_frequency_sweep.py` communicates with the DG4162 over USB/LAN
using PyVISA. Install the additional optional dependencies in your venv:
`python -m pip install pyvisa pyvisa-py`. For Linux USB-TMC, the
platform may require USB permissions/udev rules or the official VISA
driver. On the Rigol front panel select **Utility → I/O Setup → USB Dev → PC**
for USB remote control.

**Electrical warning:** DG4162 is a voltage-output generator with a nominal
50-ohm physical output impedance, NOT an isolated programmable current
source. A directly connected Shunt-LDO current-power input is **not**
necessarily a safe or meaningful drive point. Never put the Rigol output
directly in parallel with an energized Hameg output; verify the intended
injection network, common grounds, DC offsets, compliance, and which test
point is being modulated. The DG4162's High-Z load configuration changes
amplitude calibration, not the actual 50-ohm output resistance.

Start by discovering the instrument without enabling any output:

```bash
python dg4162_frequency_sweep.py --list-resources
python dg4162_frequency_sweep.py --resource 'USB0::0x1AB1::0x04B0::YOUR_SERIAL::INSTR' --identify
```

Preview a logarithmic square-wave sweep from 1 Hz to 10 kHz with no
instrument communication:

```bash
python dg4162_frequency_sweep.py --simulate --start-hz 1 --stop-hz 10000 \
  --points 25 --wave square --cycles 20
```

With a VISA resource but no enable flags, the script merely confirms the
identity and returns the planned frequencies; **it does not change the
function generator's settings**. To actually emit a waveform, you must
provide `--enable-output --confirm-safe-interface --amplitude-vpp VALUE`
and a VISA `--resource`. Those options represent user confirmation that
the electrical interface has been checked, **not** an automatic electrical
safety guarantee. The script uses the chosen channel, turns it OFF first,
configures square or sine waveform and its High-Z-calibrated voltage
amplitude/offset, then steps frequency and verifies readback. The output
is disabled in `finally` after completion or failure. Allowed programmatic
waveform excursions are limited to ±2 V by an additional *software
guardrail*, which does **not** establish a safe voltage/current for any
particular test board or back-driven instrument.

A properly reviewed connection might use:

```bash
python dg4162_frequency_sweep.py --resource 'YOUR_VISA_RESOURCE' \
  --enable-output --confirm-safe-interface --channel 1 \
  --wave square --amplitude-vpp 0.2 --offset-v 0 \
  --start-hz 1 --stop-hz 10000 --points 25 --spacing log \
  --cycles 20 --min-dwell-s 0.2 --max-dwell-s 30
```

At each frequency it holds for at least `--cycles/frequency` seconds,
bounded by the configured min/max dwell and prints the frequency and hold
time. The timestamped `frequency_steps.csv` and `metadata.json` currently
record **generator programming/readback only**, NOT DUT voltages or
startup probability. To assess startup versus frequency, separately
measure actual current waveform, VIN, VOUT and VREF synchronized with
the waveform or integrate the PicoScope mapping after reviewing the
physical connection. The signal generator's programmed square-wave
frequency is not equivalent to Hameg current slew rate.

Hardware-free tests:
`python -m unittest tests.test_dg4162_frequency_sweep -v`.


### RD53 station GUI measurement modes

The main `python gui.py` window now includes a persistent
**Measurement mode** selector and **Measurements / Analysis** menu.

- **Current / voltage sweeps** retains the existing mapped-board editor,
  Hameg/Pico/Venelin measurements, voltage/current modes, run comments,
  live plots and saved settings.
- **DG4162 frequency sweep** opens a dedicated, generator-only control
  panel with VISA resource discovery, ID verification, channel selection,
  waveform, frequency range, log/linear spacing, calibrated voltage
  amplitude, DC offset, step duration and output/result controls.
  It is explicitly marked as **generator-only** until synchronized
  PicoScope/DUT response acquisition is implemented.
- The **Analysis** menu exposes **Open old measurements…** and
  **Compare sweeps…** from either mode.
- **Startup sequences** remain available as a separate CLI tool, while
  **Load regulation** is shown as a planned future mode, not as an
  implemented acquisition.

The generator starts disabled by default. To energize it, the user must
check **Enable DG4162 output**, separately confirm the physical/electrical
interface, and accept the final confirmation dialog. An active Hameg scan
blocks navigation into the Rigol mode; an active Rigol frequency sweep
blocks navigation back into the Hameg mode. The Rigol Stop button sets
an interrupt event; the worker sends output OFF in its cleanup before
ending. Closing the main window during a Rigol run requests a stop and
defers closing until the run is finished.

The CLI `--list-resources` output was also fixed: VISA resource names are
strings, not frequency/dwell tuples. Use:

```bash
python -m pip install pyvisa pyvisa-py
python dg4162_frequency_sweep.py --list-resources
python gui.py
python -m unittest tests.test_dg4162_frequency_sweep tests.test_measurement_modes -v
```

The frequency sweep does not energize any output just by discovering
resources or previewing the sweep. **It is not yet a physical input-current
slew-rate measurement or a VIN/VOUT acquisition.** Before using the
generator output on an RD53 input, review how the 50-ohm source is coupled,
its voltage/current limits, the Hameg connection and all shared grounds.


### Rigol visible as /dev/usbtmc0 but absent from VISA resources

On Linux, the kernel USBTMC driver may expose the connected Rigol as
`/dev/usbtmc0` even when PyVISA's USB/libusb device enumeration
is empty (for example because the USB bus node is inaccessible to
libusb). The generator driver and GUI now support **direct Linux USBTMC
character-device access**, alongside the existing PyVISA TCPIP/USB
transport. No VISA library is needed for the direct device path.

```bash
ls -l /dev/usbtmc*
python dg4162_frequency_sweep.py --list-resources
python dg4162_frequency_sweep.py --resource /dev/usbtmc0 --identify
```

In the main `python gui.py` window choose **DG4162 frequency sweep**
and press **Find USBTMC / VISA resources**; `/dev/usbtmc0` should appear
even if PyVISA doesn't list a device. Select it, then press **Identify**.
The `--identify` command only issues `*IDN?`; it does **not** enable or
reconfigure the generator output.

If you receive `PermissionError: [Errno 13] Permission denied`, check
`ls -l /dev/usbtmc0` and `id -nG` to determine whether your login
user belongs to the node's group. Fix via a persistent udev rule/group
membership, not `chmod 666` or running the full bench GUI as root.
Do not have both PyVISA and direct USBTMC clients talking to the same
generator simultaneously. Unplugging can cause the device node index
to change.

USB driver visibility alone does not verify the external waveform wiring:
the generator is a voltage source, not a substitute for the programmable
Hameg current source. Keep the Rigol output disabled until the physical
interface, instrument grounds, and injection coupling are checked.

Regression: `python -m unittest tests.test_dg4162_frequency_sweep -v`.


### DG4162: root-only /dev/usbtmc0 and query timeouts

If `ls -l /dev/usbtmc0` prints `crw------- root root`,
your user cannot open the kernel device. Check `lsusb` and
`udevadm info -q property -n /dev/usbtmc0` for its IDs; confirm the
chosen user is a member of `plugdev` (`id -nG`). For the observed DG4162 USB VID:PID `1ab1:0641`, use a narrowly scoped
udev rule:

```bash
sudo tee /etc/udev/rules.d/99-rigol-usbtmc.rules >/dev/null <<'EOF'
SUBSYSTEM=="usbmisc", KERNEL=="usbtmc[0-9]*", ATTRS{idVendor}=="1ab1", ATTRS{idProduct}=="0641", MODE="0660", GROUP="plugdev"
EOF
sudo udevadm control --reload-rules
# Unplug and reconnect the instrument's USB cable.
ls -l /dev/usbtmc0
```

Adapt VID/PID or group if different on the host. Avoid launching the
entire measurement station as root or making every USB device writable.

A `TimeoutError: [Errno 110]` even when root can open the device means
the instrument did **not answer** the USBTMC query. This is separate
from file permissions. Verify the **rear-panel USB DEVICE connection**
and the DG4000 setting **Utility → I/O Setup (I/O Config) → USB Dev → PC**
(not Printer). Disconnect other applications competing for the same
device, power-cycle/reconnect the instrument if necessary, then retry
`python dg4162_frequency_sweep.py --resource /dev/usbtmc0 --identify`.
Our code now reports a more informative exception when this read times
out; identification does not enable generator output.


### DG4162 remote-interface error after USBTMC identification

An earlier version of the direct `/dev/usbtmc0` driver appended the
**literal ASCII characters backslash and n** to SCPI commands instead of
an actual line-feed byte (0x0A). A DG4162 can report a remote command
error and then time out while handling such a malformed `*IDN?` request.

The driver now terminates USBTMC commands with ASCII LF. A regression
test asserts the exact outgoing identification bytes are
`b'*IDN?\\n'` (where `\\n` means one line-feed byte).
After updating, use `--identify` first, with generator output
disabled, to confirm the instrument responds. Persistent timeouts after
this correction warrant checking USB Device = PC, exclusive device
access, USB cable, and alternate LAN/VISA control.


## Shared Setup / Measurements / Results workflow

The main `python gui.py` window now has three persistent top-level tabs:

1. **Setup boards & testpoints**: the existing board-card layout,
   testpoint editor, photo placement, Pico/Venelin input mappings,
   connection annotations and profile save/load tools.
2. **Measurements**: choose either the original Hameg
   current/voltage scan or the **DG4162 frequency sweep + PicoScope**.
   This mode choice does not hide or replace the shared board mappings.
3. **Results & plots**: existing Hameg up/down sweep figures and run log;
   old-run viewing and parameter comparison remain in the Analysis menu.

For the new Rigol/Pico measurement:
- Select **Pico** as the measurement backend in Setup and assign each
  physical Pico input channel to a board testpoint (Vin/Vout/Vref).
  PicoScope channel BNC grounds are common; do NOT reference different
  floating serial-power domains using grounded probes.
- In **Measurements → DG4162 frequency sweep**, select `/dev/usbtmc0`,
  waveform/frequency/amplitude/dwell and keep **Capture PicoScope voltages
  using shared Setup mappings** checked. Choose an appropriate
  capture window and sample rate.
- After safe interface verification, enable the generator and start the
  sweep. A PicoScope capture is taken at every frequency step. The live
  plot can show **mean**, **peak-to-peak**, or **standard deviation** of
  each mapped waveform, updated after every frequency point.
- `frequency_steps.csv` includes `<board>_<testpoint>_mean_v`,
  `_std_v` and `_vpp_v` for each mapped input. The JSON sidecar saves
  the exact mapping and generator settings, making the measurement
  reproducible. The Hameg supply is **not** modified in this mode.

**Important measurement limitation:** One finite Pico block per frequency
step is not a transfer-function or lock-in measurement. A 20 ms waveform
window at 1 Hz sees only 2% of one cycle; peak-to-peak values can
substantially underestimate modulation. Select a window encompassing
several signal cycles, respecting the two-million-sample-per-channel
limit, and/or restrict early checks to frequencies where the window
covers full periods. This initial readout does not compute gain, phase,
startup probability or physical current ripple amplitude. Frequency
response against the actual input-current modulation requires a
simultaneously measured current-sense waveform and phase-aware fitting.

Run:
```bash
git pull
python gui.py
python -m unittest tests.test_dg4162_frequency_sweep tests.test_measurement_modes -v
```


## Restored GUI layout and VIN-referenced DG4162 transfer analysis

The experimental GUI refactor that **extracted layouts and children from
the working Qt splitter** has been removed. The original board cards,
testpoint placement, Pico/Venelin mapping, Hameg scan controls, and
up/down plots stay intact in their original working arrangement.
Top-level tabs now switch **whole intact workspaces**:

- **1 · Boards / DC sweeps:** original board/wiring view and Hameg scans.
- **2 · Rigol frequency response:** generator/Pico acquisition, with
  scrollable settings beside a large live results plot.
- **3 · Analysis:** links to existing saved-run viewer and scan comparison.

The Rigol tab takes a **snapshot of the same Pico channel mappings** from
tab 1 when an acquisition starts. For transfer analysis, map **Vin** and
**Vout** on the same board to simultaneously acquired PicoScope channels;
additional voltage channels, e.g. Vref, also appear in the live plot and CSV.
Board labels are used to keep results separate.

At each frequency, the sweep samples all configured Pico channels and
fits the **fundamental component** at the DG4162's programmed frequency:

`V(t) = V_DC + A_cos cos(2πft) + A_sin sin(2πft)`.

It calculates the complex transfer ratio `H(f)=Vout_fundamental/Vin_fundamental`,
saving:

- `<board>_gain_db = 20log10(|H|)`
- `<board>_attenuation_db = -20log10(|H|)`
- `<board>_phase_deg = arg(H) × 180/π`, within ±180°.
- `<board>_vin_fundamental_vpk`, `<board>_vout_fundamental_vpk`
  and `<board>_transfer_status`.

The GUI plot selector includes **VIN→VOUT attenuation [dB]** and
**VOUT relative phase [deg]**, alongside mean, peak-to-peak and
standard deviation. A square-wave stimulus is analyzed at its
fundamental; harmonics are not included in the transfer estimate.

**Validity rules:** the capture must contain at least 1.5 waveform cycles
and at least 8 samples per cycle, and Vin must have at least a
1 mV-peak fundamental. Below a 10 µV-peak output component, phase is
reported as unavailable. Invalid points retain their ordinary waveform
statistics and store an explanatory `transfer_status` rather than
inventing gain/phase. In particular, the default 20 ms capture **cannot
produce valid phase at 1 Hz**; decrease the frequency range or adjust
the Pico window/rate to cover enough full periods.

The new attenuation metric is a measured **VIN-to-VOUT voltage transfer**.
It should not be labeled intrinsic PSRR without confirming the injection
reference, load, DC operating point, and actual VIN ripple measured on the
board. Input and output waveforms must be sampled simultaneously with
correct common grounds. The Hameg is not programmed by this frequency sweep.

Tests:
```bash
python -m unittest tests.test_frequency_response \
  tests.test_dg4162_frequency_sweep tests.test_measurement_modes -v
```

The GitHub changes were committed but not executed with the physical
instruments or the user's Linux/Qt GUI.


## GUI workflow (October 2026 usability and crash fixes)

**Latest interface (overrides earlier tab-layout descriptions in this
historical README):** `python gui.py` now has five workflow tabs:

1. **Instruments** — common connections: Hameg device/channel,
   PicoScope or Venelin backend, Rigol USBTMC/VISA resource and ID check.
   These inputs synchronize with the existing scan controls.
2. **Boards & pinning** — preserves the *original* board editor and Hameg
   scan layout intact: board cards, photo/marker coordinates, per-channel
   probe/range and input mapping, profile load/save.
3. **Measurements** — choose **Hameg current/voltage line regulation**
   or **Rigol frequency response**. A new DC panel mirrors the existing
   scan form (without duplicating underlying settings).
4. **Live output** — automatically opens on Start; shows an active mode,
   plotted testpoint data, point index, **percentage completion**, a Stop
   button and a compact run log. During Rigol settling, the current
   frequency and remaining hold time are updated periodically instead
   of showing an apparently frozen window.
5. **Analysis** — saved-run viewer and the existing comparison tooling.

Known user-reported problems addressed:
- The Rigol live plot previously crashed with `NameError: math not
  defined`. The missing import is fixed, and plotting errors are now
  caught in the UI slot rather than escaping into Qt.
- A gain/phase test erroneously used the default **Vref(A), Vout(B)**
  profile while expecting **Vin(A), Vout(B)**. The test now explicitly
  defines its physical `Vin` testpoint; the default wiring is not
  silently relabeled.
- Gain/phase on physical hardware requires correctly mapped **Vin and
  Vout on the same board**. The Rigol UI clearly validates the mapping
  before arming. Uncheck the transfer requirement if only voltage
  statistics are desired.
- The live-frequency GUI defaults to a **100 Hz** start, instead of 1 Hz,
  as its default 20 ms Pico capture includes only 2% of a 1 Hz period.
  The CLI still supports arbitrary frequencies when explicitly set.
  With transfer mode enabled, the GUI blocks a sweep if the capture
  spans <1.5 periods at the start frequency, giving an actionable
  message about Pico capture time/sample-rate settings.

No changes to the Hameg source output are performed by the DG4162
sweep; the function generator continues to modulate the externally
verified current-injection board. Scope BNC grounds share a reference.

Before testing hardware, check the regression suite:
```bash
python -m unittest tests.test_frequency_response \
  tests.test_dg4162_frequency_sweep tests.test_measurement_modes -v
python gui.py
```

These GUI changes have not been validated on the user's physical
Ubuntu/PicoScope/Rigol station yet. If a modal/Qt error occurs, retain
the full terminal traceback and take the generator output to OFF before
further debugging.

### Triggered startup waveform sweep

Under **3 · Measurements → Pico · Startup waveforms**, configure comma-separated
Hameg current limits, repeat count, trigger input and threshold, pre/post-trigger
window, sample rate, timeout, off/discharge delay, voltage compliance and maximum
current. Configure the Hameg channel and Pico mappings on the first two tabs.
Use **Simulate** first. For hardware, select Pico, start with the DUT channel off,
verify grounding and supply limits, then check the wiring confirmation. The
Hameg current setting is not a measurement of instantaneous current. Use a
calibrated current-sense probe or powered and calibrated board amplifier if a
current waveform is needed. The Hameg voltage and current limits are not
instantaneous protection against all transients.

Each run prepares the Hameg channel with output off, arms Pico rising-edge
hardware trigger with auto-trigger disabled, waits for the scope state
WAITING_FOR_TRIGGER (pre-trigger samples filled), then enables the channel.
It stops and disables the channel after capture, stop, timeout, and error.
When the Hameg master was off, all other channel selections must be off before
starting. Other channel setpoints are not changed. Wait long enough between
trials for the board to discharge; verify discharge experimentally. Scope
probe grounds are shared: do not short serial power domains.

The scope driver must export `ps6000aGetScopeState`; Pico introduced this in
newer SDK releases. The program binds it when missing from the Python wrapper,
but an older native driver fails closed before power-on. The trigger threshold
is specified at the probe tip, and results use the actual sample interval and
resolution. The trigger point is the electrical threshold crossing, not the
serial command; timestamps are sample-quantized.

Results under `results/<run>/waveform_<timestamp>` contain a metadata JSON,
raw NPZ and CSV for every capture, plus PNG/PDF overlays with one panel per
mapped channel. Interrupted runs keep completed waveforms. Use **Open saved
waveform run** to reload and inspect the overlays later. Hardware has not been
validated by the automated tests; initially verify a low-current single trial
against the PicoScope application before running a larger series.

The startup waveform sweep also accepts a comma-separated list of Hameg
voltage limits. It runs every voltage/current combination and each repetition,
with the DUT channel disabled between trials. Enter a separately verified
maximum voltage setting; all requested limits must be at or below it. Each
waveform filename, capture metadata, and plot legend records both the
programmed current and voltage limit. Existing single-voltage runs remain
readable. Hameg settings are not a measurement of the voltage/current actually
reached at the device, and the software ceiling does not eliminate overshoot.

### Correcting a probe factor after acquisition

Open a saved DC sweep or startup waveform run, then select **Correct saved
probe factors…**. Enter the actual factor per mapped Pico input. For example,
recorded ×1 → actual ×10 scales the signal by ten; recorded ×10 → actual ×1
scales it by one tenth. Repeated edits and resetting to the original factor
are supported. DC uncertainties scale with the signal and Vin−Vout is
recomputed. Hameg readings and the waveform time axis are not rescaled.

Corrections persist in `probe_corrections.json` alongside the run, leaving
original CSV, NPZ and acquisition metadata unchanged. The DC saved-run loader
and startup waveform viewer apply this sidecar on reopening. Startup overlay
PNG/PDF files are regenerated when a correction is saved; export DC plots
again with Save Plots. Directly reading the original CSV/NPZ in an external
script does not apply the sidecar. Acquisition trigger timing is unchanged:
correcting the voltage factor does not move the recorded trigger point or
recover clipped samples. This facility is available for Pico runs with saved
channel/probe mappings, not Venelin ADC scaling.

After acquisition, editing **Probe × (Pico)** directly in **Boards & pinning**
also rescales the current DC plot/live dashboard and the displayed startup
waveforms. Corrections match the original board, testpoint, and physical
channel, so remapping a signal does not relabel an existing measurement.
The original acquisition profile remains the scaling reference. Completed
runs save the correction sidecar automatically; startup overlay exports update
as well. DC plots can be exported again with Save Plots. Probe edits are
blocked during acquisition, and clipped samples cannot be recovered.

### Persistent testpoint colors and four-probe patch table

Create as many named markers as needed on each board. **Testpoint colors…**
sets each marker's persistent color, even when no channel is assigned. Common
signals start with Vin red, Vout green, Vref blue, and Vrefpre pink. Saved wiring
profiles include marker colors. Existing custom mapping colors migrate to the
marker when loading older profiles.

For Pico, the compact **Pico probe connections** table always has rows A–D.
Select the board/testpoint connected to each probe from a dropdown, or choose
Not connected. Replacing a selection disconnects that channel's previous
signal without deleting any board markers. Selecting a signal assigned to
another probe moves the assignment and frees the old channel. This only
records the physical connections; move the actual probes yourself. Channel
probe factors and input ranges survive disconnection/reassignment; colors
follow the physical testpoint instead of the channel. The advanced wiring
editor remains available with **Advanced assignments**. Venelin keeps its
existing assignment controls.

DC plots use the marker color; startup overlays use shades of that signal's
color to distinguish current/voltage combinations. The original board and
mapping profile is saved with each measurement as before.

### Overlay several saved measurements

Choose **5 · Analysis → Combine saved measurements…**, or **Compare with other
runs…** in the saved DC/startup viewers. Add metadata.json or measurements.csv
files from as many compatible runs as needed (multi-select or add repeatedly).
Rename the run labels, check/uncheck runs, filter by testpoint, or choose the
DC sweep direction. Signals retain consistent colors across runs; line styles
identify runs. Voltage/current units have separate axes. Startup records retain
their recorded trigger-relative time axes; no additional time alignment or
interpolation is applied. Current/voltage settings and repetitions appear in
startup legend entries. Probe-correction sidecars are applied automatically.

Startup waveforms, DC current sweeps and DC voltage sweeps must be compared
separately. Export creates PNG/PDF and a JSON comparison manifest. Reopen the
manifest with **Open comparison…**; source files must remain accessible at their
saved paths. The manifest stores labels, visibility and filters, not copied
measurement data. Source acquisition files are never rewritten.

Comparison plots use larger labels (14 pt), legends (11 pt) and thicker lines
by default. Adjust Label size, Legend size, Line width and Legend position in
the viewer. **Line colors…** edits each run/signal/direction or startup capture
independently; reset returns to the shared signal color. These display-only
choices are saved in the comparison JSON and restored on reopening, without
changing board marker colors or source data. Older comparison JSON files load
with the new defaults.

Comparison plots also have an optional **Title** and an editable **Legend label**
template with presets. For voltage and run only, choose `{voltage} ({run})`.
Available fields are `{run}` (editable run-table label), `{board}`, `{signal}`,
`{sweep}` (up/down), `{voltage}` / `{vmax}`, `{current}`, `{repeat}`, `{unit}`
and `{detail}` (the original full sweep/capture detail). `{run_label}`, `{label}`
and `{direction}` alias run, signal and sweep. Voltage and current include
units; unknown values show `? V`/`? mA`, and a varying DC current shows `swept`.
Voltage means the programmed supply limit, not measured Vin. Placeholders use
plain braces; literal braces can be escaped as `{{` and `}}`. Invalid templates
show an inline error and cannot be exported. **Merge identical legend entries**
removes duplicate text from the legend while preserving all plotted curves.
Title, template and merge setting persist in exported comparison JSON.

### Testboard 2: gate-controlled load regulation

Select **Measurements → Hameg · Load regulation**. Connect Hameg CH3 positive
to J1 centre (gate), negative to J1 shield/local board ground; P9 connects the
load drain path. Keep the existing DUT supply stable. Select a differential
voltage measurement across M4 and a voltage input for Vout on the same board.
The default conversion is `VM4 / 0.1` amperes for the fitted 0.1 ohm resistor.
An ordinary grounded scope probe across M4 can short the output. Use a suitable
differential probe or a compatible Venelin dV input. Do not use already
current-scaled ADC readings as VM4. Verify your actual board revision.

The sweep is open-loop gate voltage, not regulated load current. Gate current
is mainly the 50 ohm gate-ground resistor current, not MOSFET drain current.
Gate drive dissipates Vgate²/50 in that resistor. Check its fitted rating before
raising the gate ceiling; 3 V needs 0.18 W, 5 V needs 0.5 W. Default 2 V sweep,
50 mA gate limit, 0.1 W resistor budget and 50 mA/0.1 W load aborts are cautious
starting settings, not certified board ratings. Verify DC MOSFET SOA, cooling,
regulator current budget and resistor ratings. Datasheet absolute maximums are
not operating recommendations. Software limits are checked after captures,
so they are not instantaneous hardware current/power protection.

Run simulation first, then a low-current hardware trial. Supply channel and
gate channel must differ; master and DUT output must already be on, gate output
off. The program verifies settings with the gate output off, enables at 0 V,
sweeps, and attempts gate=0 plus gate output OFF on completion, stop or error.
DUT supply settings remain unchanged. Data CSV, metadata and PNG/PDF load plots
are stored in results/<name>/load_<timestamp>. The raw mapped means and formula
are retained. Simulated and shutdown-error paths have automated tests; actual
hardware must be checked experimentally.
