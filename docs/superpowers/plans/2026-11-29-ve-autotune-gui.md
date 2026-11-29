# VE/AFR Auto-Tune GUI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Tkinter GUI (`ve_autotune_gui.exe` on Windows) that wraps the existing `log`/`tune` CLI logic unchanged, with live logging readout and a tuning report view.

**Architecture:** Extract the CLI's two command bodies into pure, Tk-free functions (`run_tune`, `prepare_log_session`) reused by both the CLI and a new `LogController`; a thin Tkinter view (`gui.py`) wires those to two tabs, with cross-thread progress carried over a `queue.Queue`.

**Tech Stack:** Python stdlib only (`tkinter`, `ttk`, `threading`, `queue`) — no new dependency.

**Spec:** `docs/superpowers/specs/2026-11-29-gui-design.md`

## Global Constraints

- Tkinter/`ttk` only; no new entry in `requirements.txt`/`pyproject.toml`.
- All 46 existing tests keep passing unmodified throughout.
- `run_tune`/`prepare_log_session`/`LogController` have no `tkinter` import (unit-testable without a display).
- `LiveLogger.run`'s new `on_sample` parameter is optional and backward compatible — every existing call site and test is unaffected if it omits the argument.
- GUI labels are hardcoded Polish; the tune report text itself is unchanged (English), per the design doc's non-goals.

## Review Focus

- A `--log`/`--in-msq`/`--out-msq` path that doesn't exist, or a `--in-msq` that isn't valid XML: `run_tune` must return a failed `TuneResult` with a readable message, never an uncaught `pandas`/`lxml` exception (design doc, "Core logic is extracted" bullet).
- Calling `prepare_log_session` with a port that vanished between listing and opening (e.g. unplugged): `serial.Serial(...)` raising `SerialException` must come back as a `LogSessionError`, not propagate raw, since the GUI calls this directly with no CLI-level try/except around it.
- Stopping logging from the GUI mid-run (Stop button) must leave the partial CSV file usable (same guarantee `_cmd_log`'s `KeyboardInterrupt` handling gives today) — `LogController`'s stop path is tested the same way.
- Two `LogController.start()` calls in a row (double-click, or Start pressed again before Stop) must not spawn two threads logging to the same file — `LogController` needs to reject/ignore a start while already running.
- `on_sample` raising an exception (a GUI callback bug) must not crash the logging thread and lose the rest of the run — `LiveLogger.run` should let a callback exception surface clearly rather than being silently absorbed by the broad `except Exception` already around the decode step (that `except` must not accidentally swallow an `on_sample` bug too).

---

### Task 1: `on_sample` callback on `LiveLogger.run`

**Files:**
- Modify: `ve_autotune/logger.py`
- Test: `tests/test_logger.py`

**Interfaces:**
- Produces: `LiveLogger.run(self, out_path, stop_event, clock=..., sleep=..., on_sample: Callable[[dict], None] | None = None) -> int`. Called with the same row dict written to the CSV (`{"timestamp": ..., **sample}`), once per successfully decoded sample, after the row is written and before `count`/`last_count` advance. Not called for a sample that raised (that path already `continue`s).

- [ ] **Step 1: Write the failing test**

```python
def test_on_sample_called_once_per_successful_sample():
    received = []
    logger = LiveLogger(fake_protocol_with_two_samples(), channels, config,
                         max_consecutive_errors=5)
    logger.run(str(tmp_path / "log.csv"), stop_event_that_stops_after(2),
               clock=fake_clock, sleep=lambda s: None,
               on_sample=lambda row: received.append(row))
    assert len(received) == 2
    assert received[0]["timestamp"] == <first timestamp>
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_logger.py -k on_sample -v`
Expected: FAIL with `TypeError: run() got an unexpected keyword argument 'on_sample'`

- [ ] **Step 3: Implement in `ve_autotune/logger.py`**

Add the parameter to `run`'s signature with its default `None`; call it right after `writer.writerow(row)` with `row` itself, inside the existing per-sample success path (not inside the `except Exception` branch). Let any exception raised by `on_sample` propagate (don't wrap it in another try/except) — Review Focus #5.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_logger.py -v`
Expected: PASS, all existing `test_logger.py` cases also still PASS (unaffected by the new optional arg).

- [ ] **Step 5: Add Review-Focus regression test and commit**

Add `test_on_sample_exception_propagates_and_stops_the_run` (an `on_sample` that raises, assert `run()` raises the same exception rather than being swallowed/logged-and-ignored).

```bash
git add ve_autotune/logger.py tests/test_logger.py
git commit -m "feat: add optional on_sample callback to LiveLogger.run"
```

---

### Task 2: Extract `prepare_log_session`

**Files:**
- Create: `ve_autotune/logging_session.py`
- Modify: `ve_autotune/cli.py:_cmd_log`
- Test: `tests/test_logging_session.py`

**Interfaces:**
- Consumes: `Config` (from `ve_autotune.config`), `parse_output_channels` (from `ve_autotune.ini_parser`), `REQUIRED_CHANNEL_NAMES` (move this constant from `cli.py` into `logging_session.py`; `cli.py` imports it back for anything that still needs it), `list_available_ports` (keep in `cli.py` — it's a thin CLI-listing helper, not session setup).
- Produces:
  - `@dataclass LogSession: serial_conn: serial.Serial; protocol: TSProtocol; channels: dict[str, ChannelDef]`
  - `@dataclass LogSessionError: message: str`
  - `prepare_log_session(cfg: Config) -> LogSession | LogSessionError` — performs, in order: port-availability check (if `cfg.port` not in `list_available_ports()`) → ini-file read → `parse_output_channels` → filter to `REQUIRED_CHANNEL_NAMES` → missing-channel check → `serial.Serial(cfg.port, cfg.baud, timeout=1)` wrapped in `try/except serial.SerialException as e` → `LogSessionError(f"Could not open {cfg.port!r}: {e}")` (this is today's `_cmd_log` behavior, Review Focus #2 — a port that disappears between listing and opening, e.g. unplugged, must come back as a `LogSessionError`, not propagate raw, since the GUI calls `prepare_log_session` directly with no surrounding try/except). Returns `LogSessionError(message=...)` for any of the above failing (mirroring today's exact `_cmd_log` messages), never raises for an expected failure (a truly unexpected error class still propagates — same as today).

- [ ] **Step 1: Write the failing test**

```python
def test_prepare_log_session_returns_error_for_missing_ini_channel(tmp_path):
    cfg = Config(command="log", port="COM3", ini_path=str(incomplete_ini_fixture))
    result = prepare_log_session(cfg)
    assert isinstance(result, LogSessionError)
    assert "missing required channel" in result.message
```

(Use the existing `tests/fixtures/sample_output_channels.ini`, or a trimmed copy, for the missing-channel case; fake/monkeypatch `list_available_ports`/`serial.Serial` as `test_logger.py`/`test_protocol.py` already do for comparable setup.)

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_logging_session.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 've_autotune.logging_session'`

- [ ] **Step 3: Implement `ve_autotune/logging_session.py`**, moving the corresponding body out of `cli._cmd_log` (lines currently between the port check and `serial.Serial(...)`, inclusive). Update `cli._cmd_log` to call `prepare_log_session(cfg)`, branch on `isinstance(result, LogSessionError)` (print `result.message` to stderr, return 1) vs. `LogSession` (use its `serial_conn`/`protocol`/`channels` where `_cmd_log` used its own local variables), keeping the rest of `_cmd_log` (the `LiveLogger`/`try/finally` block) unchanged.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_logging_session.py -v`
Expected: PASS

- [ ] **Step 5: Run full suite and commit**

Run: `python -m pytest -q`
Expected: all tests pass, `test_logger.py` and any existing `_cmd_log`-covering test unaffected (same observable behavior through `main(["log", ...])`).

```bash
git add ve_autotune/logging_session.py ve_autotune/cli.py tests/test_logging_session.py
git commit -m "refactor: extract prepare_log_session from cli._cmd_log"
```

---

### Task 3: Extract `run_tune`

**Files:**
- Create: `ve_autotune/tuning.py`
- Modify: `ve_autotune/cli.py:_cmd_tune`
- Test: `tests/test_tuning.py`

**Interfaces:**
- Consumes: `_correct_table`, `_max_change_pct`, `OVERALL_COVERAGE_FRACTION_MIN` (move all three from `cli.py` into `tuning.py` — they're tune-computation internals, not CLI-layer; `cli.py` no longer needs them directly).
- Produces:
  - `@dataclass TuneResult: success: bool; report_text: str; report_path: str`
  - `run_tune(cfg: Config) -> TuneResult` — the full body currently in `cli._cmd_tune`: validates `--log`/`--in-msq`/`--out-msq` are set and `out_msq != in_msq` (on failure, `TuneResult(success=False, report_text="<same message _cmd_tune prints today>", report_path="")`); wraps `pd.read_csv(cfg.log_path)` and `MsqTune(cfg.in_msq)` in `try/except Exception as e` → `TuneResult(success=False, report_text=f"Could not read {...}: {e}", report_path="")`; otherwise runs the existing filtering/correction/coverage/safety-rail logic unchanged, writes `report_path` (`cfg.out_msq + ".report.txt"`) exactly as today, writes `cfg.out_msq` only when there was no `refuse_reason`, and returns `TuneResult(success=refuse_reason is None, report_text=<the same text already written to report_path>, report_path=report_path)`. No `print()`, no `sys.exit`, no `file=sys.stderr`.
- `cli._cmd_tune(cfg)` becomes: `result = run_tune(cfg); if not result.success: print(result.report_text or f"Refusing to write {cfg.out_msq}", file=sys.stderr); print(f"See {result.report_path}.", file=sys.stderr) if result.report_path else None; return 1`; else `print(f"Wrote {cfg.out_msq} and {result.report_path}"); return 0`. (Match today's exact two stderr lines on refusal and the one stdout line on success — this is what `test_cli_tune_end_to_end.py` already asserts on.)

- [ ] **Step 1: Write the failing test**

```python
def test_run_tune_returns_error_result_for_unreadable_log(tmp_path):
    cfg = Config(command="tune", log_path=str(tmp_path / "missing.csv"),
                 in_msq=str(FIXTURE_MSQ), out_msq=str(tmp_path / "out.msq"))
    result = run_tune(cfg)
    assert result.success is False
    assert "missing.csv" in result.report_text
```

Add a second RED test for the already-existing happy path, e.g. adapt one scenario from `test_cli_tune_end_to_end.py` to call `run_tune` directly and assert on the returned `TuneResult` instead of `main()`'s exit code.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_tuning.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 've_autotune.tuning'`

- [ ] **Step 3: Implement `ve_autotune/tuning.py`** as specified above, moving `_correct_table`, `_max_change_pct`, `OVERALL_COVERAGE_FRACTION_MIN` into it, then update `cli.py`'s `_cmd_tune` to the thin wrapper above and remove the now-unused moved code/imports from `cli.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_tuning.py -v`
Expected: PASS

- [ ] **Step 5: Run full suite and commit**

Run: `python -m pytest -q`
Expected: all tests pass — `test_cli_tune_end_to_end.py` in particular must pass completely unmodified, proving the refactor preserved `_cmd_tune`'s observable behavior exactly (this is the regression check the design doc calls for).

```bash
git add ve_autotune/tuning.py ve_autotune/cli.py tests/test_tuning.py
git commit -m "refactor: extract run_tune from cli._cmd_tune, harden against bad log/msq input"
```

---

### Task 4: `LogController`

**Files:**
- Create: `ve_autotune/gui_controller.py`
- Test: `tests/test_gui_controller.py`

**Interfaces:**
- Consumes: `prepare_log_session`, `LogSession`, `LogSessionError` (Task 2); `LiveLogger` (Task 1's `on_sample`).
- Produces:
  - `@dataclass SampleMsg: row: dict` / `@dataclass ErrorMsg: message: str` / `@dataclass DoneMsg: count: int`
  - `class LogController:`
    - `__init__(self, cfg: Config)`
    - `start(self) -> LogSessionError | None` — calls `prepare_log_session`; if it's an error, returns it immediately without starting a thread. Otherwise spawns a background `threading.Thread` running `LiveLogger(...).run(cfg.log_path, self._stop_event, on_sample=lambda row: self._queue.put(SampleMsg(row)))`, closing `serial_conn` in a `finally` once `run` returns, then putting `DoneMsg(count)`; on any exception from `run`, puts `ErrorMsg(str(e))` instead of raising into the thread (threads don't propagate exceptions to the caller). Returns `None` on successful start.
    - `stop(self) -> None` — sets the stop event (idempotent, safe to call when not running).
    - `poll(self) -> list[SampleMsg | ErrorMsg | DoneMsg]` — drains and returns everything currently in the queue (non-blocking), for the GUI's `root.after` loop to consume.
    - `start()` called while already running (thread alive) returns an `ErrorMsg`-shaped `LogSessionError("already running")` immediately rather than starting a second thread (Review Focus #4).

- [ ] **Step 1: Write the failing test**

```python
def test_start_returns_error_without_starting_thread_when_session_prep_fails(monkeypatch):
    monkeypatch.setattr("ve_autotune.gui_controller.prepare_log_session",
                         lambda cfg: LogSessionError("bad port"))
    controller = LogController(Config(command="log", port="COM9"))
    result = controller.start()
    assert isinstance(result, LogSessionError)
    assert controller.poll() == []
```

Add a second test with a fake `LogSession`/fake protocol (reuse the fakes `test_logger.py`/`test_protocol.py` already define) asserting `SampleMsg`s then a `DoneMsg` appear via `poll()` after `stop()` is called, and a third test for the double-`start()` case (Review Focus #4).

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_gui_controller.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 've_autotune.gui_controller'`

- [ ] **Step 3: Implement `ve_autotune/gui_controller.py`** per the Interfaces block above.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_gui_controller.py -v`
Expected: PASS

- [ ] **Step 5: Run full suite and commit**

```bash
git add ve_autotune/gui_controller.py tests/test_gui_controller.py
git commit -m "feat: add LogController for thread-safe GUI logging orchestration"
```

---

### Task 5: Tkinter GUI (`gui.py`) — Tuning tab

**Files:**
- Create: `ve_autotune/gui.py`
- Test: none (Tk widget code; per Global Constraints, not unit tested — manual smoke check only, see Step 3)

**Interfaces:**
- Consumes: `run_tune`, `TuneResult` (Task 3); `Config` (for defaults: `coverage_min=3`, `smoothing_pct=15.0`, `max_change_pct=25.0`, `update_lambda_targets=False`, matching `ve_autotune.config.Config`'s own field defaults).
- Produces: `class App(tk.Tk)` with a `ttk.Notebook` holding a "Tuning" tab (built by `self._build_tuning_tab(notebook)`) and a placeholder "Logowanie" tab (Task 6 fills it in) — three file-picker rows (`tkinter.filedialog.askopenfilename`/`asksaveasfilename`), four input fields pre-filled with the defaults above, a "Generuj" button that disables itself, builds a `Config`, calls `run_tune` **on a background thread** (tuning can take a moment on a large log; keep the window responsive per the Anti-goals), and on completion re-enables the button and shows `result.report_text` in a read-only `tk.Text`, or a `messagebox.showerror` if `result.success` is false and `report_text` looks like a setup error rather than a normal refusal report (distinguish by: `result.report_path == ""` means it never got to writing a report at all → dialog; otherwise show the report text in the text box exactly as `_cmd_tune`'s refusal case does — it already explains itself).

- [ ] **Step 1: Implement `App._build_tuning_tab`** with the widgets and wiring above (use a `queue.Queue` + `self.after(100, self._poll_tune_queue)` for the background thread's result, same cross-thread pattern as `LogController`, to honor the Anti-goals' "no Tk from a non-main-thread" rule).

- [ ] **Step 2: Manual smoke check** (no display in this environment — run on the target Windows machine, or confirm `python -c "import ve_autotune.gui"` imports cleanly without raising, as the closest check available here)

Run: `python -c "import ve_autotune.gui"`
Expected: no exception (confirms no syntax/import error; real widget behavior is checked once built on Windows).

- [ ] **Step 3: Commit**

```bash
git add ve_autotune/gui.py
git commit -m "feat: add Tkinter Tuning tab wired to run_tune"
```

---

### Task 6: Tkinter GUI (`gui.py`) — Logowanie tab

**Files:**
- Modify: `ve_autotune/gui.py`

**Interfaces:**
- Consumes: `LogController`, `SampleMsg`, `ErrorMsg`, `DoneMsg` (Task 4); `list_available_ports` (from `ve_autotune.cli`).

- [ ] **Step 1: Implement `App._build_logowanie_tab`**: port dropdown (`ttk.Combobox`, values from `list_available_ports()`) + "Odśwież" button re-populating it; file pickers for `.ini` and output `.csv`; Start/Stop button pair (Stop disabled until Start pressed); a small grid of 7 `ttk.Label`s for the live channel values plus a sample-count label. Start builds a `Config` from the fields, constructs a `LogController(cfg)`, calls `start()` — on an `ErrorMsg`/`LogSessionError` return, show it via `messagebox.showerror` and leave Start enabled; otherwise disable Start, enable Stop, disable the port/file controls, and begin `self.after(100, self._poll_log_queue)`. `_poll_log_queue` calls `controller.poll()`, updates the channel labels/count for each `SampleMsg`, shows `ErrorMsg`s via the status area (not necessarily a blocking dialog, so a run can continue after a transient decode warning — matches `LiveLogger`'s own skip-and-continue behavior), and on `DoneMsg` re-enables the port/file controls and Start, disables Stop. Stop calls `controller.stop()` (the running thread will emit its own `DoneMsg` once `LiveLogger.run` returns).

- [ ] **Step 2: Manual smoke check**

Run: `python -c "import ve_autotune.gui"`
Expected: no exception.

- [ ] **Step 3: Commit**

```bash
git add ve_autotune/gui.py
git commit -m "feat: add Tkinter Logowanie tab wired to LogController"
```

---

### Task 7: GUI entry point and Windows build

**Files:**
- Create: `ve_autotune/gui_main.py`
- Modify: `build_windows_exe.bat`

**Interfaces:**
- Produces: `ve_autotune/gui_main.py` — `from ve_autotune.gui import App` / `if __name__ == "__main__": App().mainloop()` (same thin-entry-point pattern as the existing `ve_autotune/__main__.py`).

- [ ] **Step 1: Write `ve_autotune/gui_main.py`** as above.

- [ ] **Step 2: Extend `build_windows_exe.bat`** to add, after the existing console-exe `pyinstaller` call: `.venv\Scripts\pyinstaller.exe --onefile --windowed --name ve_autotune_gui ve_autotune\gui_main.py`, and update the script's final echo block to mention both `dist\ve_autotune.exe` and `dist\ve_autotune_gui.exe`.

- [ ] **Step 3: Run full suite**

Run: `python -m pytest -q`
Expected: 46+ tests pass (all tests from Tasks 1–4, none from Tasks 5–7 which have no unit tests per their own steps).

- [ ] **Step 4: Commit**

```bash
git add ve_autotune/gui_main.py build_windows_exe.bat
git commit -m "feat: add GUI entry point and extend Windows build script"
```
