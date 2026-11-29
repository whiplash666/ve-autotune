# VE/AFR Auto-Tune GUI — Design

## Intent & why

The tool currently only runs from a command line (`ve-autotune log ...`,
`ve-autotune tune ...`). The user works at a dyno on Windows and wants a
point-and-click interface instead of typing flags, while keeping the
existing CLI working unchanged for scripting/automation.

## Goals

- A desktop GUI window with two tabs that mirror the two existing CLI
  commands 1:1 in capability: **Logowanie** (live serial logging) and
  **Tuning** (generate corrected `.msq` from a log).
- Live readout of RPM/MAP/TPS/lambda/coolant/intake/VBatt while logging,
  and a running sample count.
- Clear, visible error messages for every failure the CLI already
  handles (bad port, missing ini channels, refused tune write, etc.) —
  no silent failures.
- A separate Windows `.exe` (windowed, no console) built by the existing
  PyInstaller pipeline, alongside the existing console `.exe`.
- All underlying logic is reused unchanged: the GUI is a presentation
  layer over the already-tested `log`/`tune` logic, not a new
  implementation of it.

## Non-goals

- No VE-table heatmap/graph view, no GUI config-preset save/load, no
  plotting. These are plausible future asks, not this pass.
- No change to the correction algorithm, file formats, or CLI flags.
- No internationalization framework — GUI labels are hardcoded Polish
  (the user's language); the `.msq` tune report text itself stays
  English, unchanged, exactly as the CLI already writes it.

## Anti-goals (things that would make this a failure even if "it runs")

- GUI freezing/becoming unresponsive during logging or tuning (both run
  on a background thread; the window stays interactive and shows a
  Stop/Cancel affordance).
- An error swallowed instead of shown to the user.
- Breaking any existing CLI test or CLI behavior.
- Tkinter widgets touched from a non-main thread (undefined behavior in
  Tk) — all cross-thread communication goes through a `queue.Queue`
  drained on the main thread via `root.after(...)`.

## Constraints

- Tkinter/`ttk` only (Python stdlib — no new dependency, smallest
  PyInstaller footprint, consistent with the project's existing minimal
  dependency list).
- Must build via `build_windows_exe.bat`, which runs natively on the
  user's own Windows machine (a Python installed there, no Wine involved
  — Wine was only used during this session's own earlier, abandoned
  attempt to cross-build; it has no role in the shipped pipeline).
  Tkinter/Tcl-Tk ship with the standard python.org Windows installer, so
  no new system package is needed there either.
- Existing 46 tests must keep passing unmodified; new code gets its own
  tests under the same TDD discipline as the rest of the project. GUI
  widget code itself (Tk event loop, actual rendering) is not unit
  tested — only the non-Tk controller/orchestration logic is, the same
  split the project already uses (`cli.py`'s thin command functions sit
  on top of fully-tested `logger.py`/`autotune.py`/`msq.py`).

## Approaches considered

1. **Tkinter (chosen).** Stdlib, zero new dependency, smallest `.exe`,
   least to go wrong in a one-click Windows build. Slightly dated look,
   acceptable for an internal dyno tool.
2. **PySimpleGUI.** Nicer API over Tkinter, but its current versions
   require a paid license — ruled out.
3. **PyQt/PySide.** Much more polished widgets, but a materially heavier
   dependency and a noticeably larger/slower-building `.exe`; overkill
   for a two-screen tool. Ruled out.

## Decisions made (the builder does not need to re-decide these)

- **One exe stays two exes.** `ve_autotune.exe` (console, existing,
  unchanged) remains for CLI/scripting use. A new `ve_autotune_gui.exe`
  (PyInstaller `--windowed`) is the point-and-click app. Rationale: a
  single exe can't be both a visible console CLI and a windowed GUI on
  Windows without losing one of the two (`--windowed` has no stdout, so
  CLI `print()` output would vanish).
- **Core logic is extracted, not duplicated — `run_tune`.**
  `cli._cmd_tune`'s body is refactored into
  `ve_autotune.tuning.run_tune(cfg: Config) -> TuneResult`
  (`TuneResult` = `dataclass(success: bool, report_text: str, report_path: str)`).
  "Pure" means **no `print()`/`sys.exit`/stderr**, NOT "no file I/O":
  `run_tune` keeps today's exact file side effects — it always writes
  `report_path` (`.report.txt`), and writes `out_msq` only when
  `success` is true — so both the CLI and the GUI leave the same files
  on disk as today. `run_tune` also absorbs ALL of `_cmd_tune`'s current
  validation (`--log`/`--in-msq`/`--out-msq` required,
  `out_msq != in_msq`) at its own top, so the GUI gets those checks too
  without re-implementing them; `cli._cmd_tune` becomes a thin wrapper
  that calls `run_tune`, prints `report_text`/the error, and returns the
  exit code. `run_tune` additionally wraps `pd.read_csv(cfg.log_path)`
  and `MsqTune(cfg.in_msq)` — currently uncaught in `_cmd_tune` — in a
  `try/except` that turns a bad/missing file into
  `TuneResult(success=False, report_text="<message>", report_path="")`
  instead of a raw exception; this is a small, in-scope hardening (not
  scope creep), required by this design's own "no error swallowed/no
  crash" anti-goal. The existing end-to-end tests
  (`test_cli_tune_end_to_end.py`) must keep passing unchanged as the
  regression check that the refactor preserved behavior.
- **Logging orchestration is extracted the same way — `prepare_log_session` +
  `LogController`.** `cli._cmd_log`'s setup (port-availability check,
  reading/parsing `--ini` and validating `REQUIRED_CHANNEL_NAMES`,
  opening `serial.Serial`) is extracted into
  `ve_autotune.logging_session.prepare_log_session(cfg: Config) ->
  LogSession | LogSessionError` (`LogSession` bundles the open
  `serial_conn`, built `TSProtocol`, and parsed `channels` dict;
  `LogSessionError` carries the user-facing message for whichever check
  failed). Both `cli._cmd_log` and the GUI's `LogController` call
  `prepare_log_session` first — this is the "reused, not duplicated"
  rule applied to logging the same way `run_tune` applies it to tuning.
  `LogController` then runs `LiveLogger.run(...)` on a background
  `threading.Thread`, owns its own `stop_event`, and reports progress via
  a `queue.Queue` of small message objects (`SampleMsg`, `ErrorMsg`,
  `DoneMsg`) that the GUI polls with `root.after(100, ...)`.
  `LiveLogger.run` itself gains an optional `on_sample: Callable[[dict],
  None] | None = None` parameter, called once per successfully-decoded
  sample with that sample's row dict (same shape as the CSV row,
  `{"timestamp": ..., **sample}`) — small, additive, fully backward
  compatible. `LogController` and `prepare_log_session` are what unit
  tests exercise (with a fake protocol/fake serial, as `test_logger.py`
  and `test_protocol.py` already do); neither has a Tk import.
- **Tab layout, Tuning tab:** file pickers for `in-msq`/`log`/`out-msq`
  (native `tkinter.filedialog`), numeric entries for `coverage-min`,
  `smoothing-pct`, `max-change-pct` pre-filled with the CLI's existing
  defaults, a checkbox for `update-lambda-targets`, a "Generuj" button
  (disabled while running), and a scrollable read-only text box showing
  `report_text` after it finishes (or the error message on failure).
- **Tab layout, Logowanie tab:** a port dropdown + "Odśwież" button
  (backed by the existing `list_available_ports()`), file pickers for
  `.ini` and output `.csv`, a Start/Stop button, a small live table of
  the 7 channel values, and a sample counter. Start disables the file/port
  controls and enables Stop; Stop sets the existing `stop_event`, same as
  Ctrl-C does for the CLI today.
- **Errors:** any exception/refusal that the CLI would print to stderr is
  shown in a `tkinter.messagebox.showerror` dialog with the same message
  text, plus logged to the Tuning/Logowanie tab's own status area.
- **Build:** `build_windows_exe.bat` is extended to also run
  `pyinstaller --windowed --onefile --name ve_autotune_gui
  ve_autotune/gui_main.py`, producing `dist\ve_autotune_gui.exe` alongside
  the existing `dist\ve_autotune.exe`.

## What's left to the builder

- Exact widget placement/padding/grid layout within each tab (any
  reasonable `ttk` layout is fine).
- The precise `queue.Queue` message dataclass field names, as long as
  they carry what's listed above.
- Whether the live channel table is a `ttk.Treeview` or a grid of
  labels — builder's call, either satisfies "live readout."
