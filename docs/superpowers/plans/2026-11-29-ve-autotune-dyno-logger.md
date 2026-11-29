# VE/AFR Auto-Tune Dyno Logger Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A standalone Windows CLI tool that logs live telemetry directly from a rusEFI ECU (Rotax V990) over serial during a dyno ramp/sweep run, then computes and writes a corrected VE and lambda-target table into a new `.msq` tune file.

**Architecture:** A pure, hardware-independent core (ini parsing, value decoding, filtering, `.msq` table I/O, the correction math) is built and unit-tested without any serial port. A thin serial-protocol layer (framing + handshake + block/page reads) sits on top, built against a fake serial transport for unit tests and verified once against real hardware in a dedicated manual-verification task. A CLI wires `log` (record a dyno run to CSV) and `tune` (CSV + current `.msq` → corrected `.msq` + report) on top of these.

**Tech Stack:** Python 3.11+, `pyserial`, `lxml`, `pandas`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-11-29-ve-autotune-design.md`

## Global Constraints

- Default logging rate: 20 Hz, configurable via CLI flag.
- Coverage threshold: a VE/lambda table cell needs ≥3 weighted samples to be updated (configurable); below that it is left unchanged and flagged in the report.
- Smoothing: a cell's correction is pulled toward its neighbors' average only when it deviates >15% from them *and* has low coverage (configurable thresholds).
- Serial: baud rate fixed at `115200`; COM port is selected by the user from a list at runtime (Windows `COM{n}` naming — `pyserial`'s `list_ports` handles this without OS-specific code).
- `OutputChannels` block size is `2248` bytes (`ochBlockSize`), read via command `O` + 2-byte big-endian offset + 2-byte big-endian count.
- Confirmed live-channel offsets (from `mainController.ini`, firmware `rusEFI master.2026.11.06.mre_f4.425490096`): `RPMValue` u16@4 ×1, `TPSValue` s16@22 ×0.01, `MAPValue` u16@30 ×0.0333333333, `lambdaValue` u16@34 ×0.0001, `coolant` s16@14 ×0.01, `intake` s16@16 ×0.01, `VBatt` u16@36 ×0.001.
- `fuelClosedLoopCorrectionEnabled` is a *tune-page* constant (bit 1 of u32 @ offset 1436, page 0), not a live `OutputChannels` field — it is read with a page read, not the `O` command.
- `veTable`/`lambdaTable` are both 16×16, indexed by `veRpmBins`/`veLoadBins` and `lambdaRpmBins`/`lambdaLoadBins` respectively (kPa load axis).
- Exact request/response frame format (length prefix + CRC) is the standard MegaSquirt/rusEFI TunerStudio wire protocol but is unconfirmed against this specific firmware build — Task 4 includes a manual hardware-verification step before Task 5 is trusted end-to-end.
- Lambda plausibility bounds: discard any `lambdaValue` outside `0.65`–`1.3` as sensor-not-ready/fault rather than feeding it to the correction math.

## Review Focus

- Wrong or unavailable COM port selected at startup — tool must list ports and fail with a clear message, never hang silently waiting on a dead port.
- Dropped/corrupt bytes mid-stream (partial frame, bad CRC) during a long sweep — logger must resync and skip the bad sample, not crash the whole session.
- A log with zero or near-zero coverage for most cells (e.g., sweep didn't reach high load) — `tune` must refuse to silently write a `.msq` that looks "corrected" but changed almost nothing, and must say so plainly in the report.
- `.msq` table dimensions not matching the expected 16×16 (user points the tool at a tune from a different project/firmware) — must validate and fail loudly before writing, not silently misalign data.
- Lambda sensor not yet warmed up at the start of a run (implausible values near log start) — must be filtered out by the plausibility bounds, not averaged into the correction.

---

## File Structure

```
ve_autotune/
    __init__.py
    config.py        # Config dataclass + CLI arg parsing
    ini_parser.py     # parse OutputChannels + named tune constants from .ini
    decoder.py        # decode raw bytes -> float per ChannelDef
    protocol.py       # frame build/parse (CRC32) + TSProtocol client
    logger.py         # LiveLogger: sampling loop -> CSV
    filters.py        # steady-state mask + lambda lag shift + plausibility filter
    msq.py            # MsqTune: read/write named 2D tables from .msq XML
    autotune.py        # correction engine (bilinear weighting, coverage, smoothing)
    cli.py            # `ve-autotune log` / `ve-autotune tune` entry points
tests/
    test_ini_parser.py
    test_decoder.py
    test_protocol.py
    test_filters.py
    test_msq.py
    test_autotune.py
    fixtures/
        sample_output_channels.ini
        sample_tune.msq
requirements.txt
```

---

### Task 1: Project scaffolding & config

**Files:**
- Create: `requirements.txt`, `pyproject.toml`, `ve_autotune/__init__.py`, `ve_autotune/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `Config` dataclass with fields `port: str`, `baud: int = 115200`, `rate_hz: float = 20.0`, `coverage_min: int = 3`, `smoothing_pct: float = 15.0`, `lambda_lag_ms: float = 0.0`, `lambda_min: float = 0.65`, `lambda_max: float = 1.3`, `max_drpm_dt: float = 2000.0`, `max_dtps_dt: float = 50.0`; and `parse_args(argv: list[str]) -> Config`.

- [ ] **Step 1: Write the failing test**

```python
def test_parse_args_defaults():
    cfg = parse_args(["log", "--port", "COM3"])
    assert cfg.port == "COM3"
    assert cfg.baud == 115200
    assert cfg.rate_hz == 20.0
    assert cfg.coverage_min == 3

def test_parse_args_overrides():
    cfg = parse_args(["log", "--port", "COM5", "--rate-hz", "10", "--coverage-min", "5"])
    assert cfg.port == "COM5"
    assert cfg.rate_hz == 10.0
    assert cfg.coverage_min == 5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_config.py -v`
Expected: FAIL (module/function not defined)

- [ ] **Step 3: Implement `Config` and `parse_args` in `ve_autotune/config.py`**

Use `argparse` with two subcommands (`log`, `tune`) sharing the common flags above; `--port` required for `log`, not required for `tune`. Values and defaults exactly as listed in Interfaces.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_config.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add requirements.txt pyproject.toml ve_autotune/ tests/test_config.py
git commit -m "feat: project scaffolding and CLI config"
```

---

### Task 2: INI parser for OutputChannels and named constants

**Files:**
- Create: `ve_autotune/ini_parser.py`
- Test: `tests/test_ini_parser.py`
- Test fixture: `tests/fixtures/sample_output_channels.ini` (copy the `[OutputChannels]` block lines plus the `fuelClosedLoopCorrectionEnabled` line from the real `mainController.ini`, verbatim, as given in Global Constraints)

**Interfaces:**
- Produces: `@dataclass ChannelDef: name: str; dtype: str; offset: int; scale: float; page: int | None = None` (page `None` means the live `OutputChannels` block); `parse_output_channels(ini_text: str) -> dict[str, ChannelDef]`; `parse_named_constant(ini_text: str, name: str) -> ChannelDef`.

- [ ] **Step 1: Write the failing test**

```python
def test_parse_output_channels_known_fields():
    channels = parse_output_channels(FIXTURE_TEXT)
    assert channels["RPMValue"] == ChannelDef("RPMValue", "U16", 4, 1.0)
    assert channels["lambdaValue"] == ChannelDef("lambdaValue", "U16", 34, 0.0001)
    assert channels["MAPValue"].scale == pytest.approx(0.03333333333333333)

def test_parse_named_constant_closed_loop_flag():
    ch = parse_named_constant(FIXTURE_TEXT, "fuelClosedLoopCorrectionEnabled")
    assert ch.offset == 1436
    assert ch.dtype == "U32"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_ini_parser.py -v`
Expected: FAIL (module not defined)

- [ ] **Step 3: Implement `ChannelDef`, `parse_output_channels`, `parse_named_constant` in `ve_autotune/ini_parser.py`**

Parse only `name = scalar, TYPE, offset, "unit", scale, translate` lines (regex/split on `,`), skipping `bits`-type lines except when `parse_named_constant` is asked for one by name (needed for the closed-loop flag, which is a `bits` line — store its containing `U32` word's offset/dtype so the caller can mask bit 1 itself).

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_ini_parser.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ve_autotune/ini_parser.py tests/test_ini_parser.py tests/fixtures/sample_output_channels.ini
git commit -m "feat: parse OutputChannels and named tune constants from rusEFI ini"
```

---

### Task 3: Channel value decoder

**Files:**
- Create: `ve_autotune/decoder.py`
- Test: `tests/test_decoder.py`

**Interfaces:**
- Consumes: `ChannelDef` from Task 2.
- Produces: `decode_channel(raw: bytes, channel: ChannelDef) -> float`; `decode_bit(raw: bytes, offset: int, bit: int) -> bool`.

- [ ] **Step 1: Write the failing test**

```python
def test_decode_u16_scaled():
    raw = (2000).to_bytes(2, "big") 
    ch = ChannelDef("RPMValue", "U16", 0, 1.0)
    assert decode_channel(raw, ch) == 2000.0

def test_decode_s16_negative():
    raw = (-150).to_bytes(2, "big", signed=True)
    ch = ChannelDef("x", "S16", 0, 0.01)
    assert decode_channel(raw, ch) == pytest.approx(-1.5)

def test_decode_bit_flag():
    raw = (0b10).to_bytes(4, "big")
    assert decode_bit(raw, 0, 1) is True
    assert decode_bit(raw, 0, 0) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_decoder.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `decode_channel` and `decode_bit` in `ve_autotune/decoder.py`**

Use `struct.unpack_from` with big-endian format codes per dtype (`U08`→`B`, `S08`→`b`, `U16`→`H`, `S16`→`h`, `U32`→`I`, `S32`→`i`, `F32`→`f`), multiply by `channel.scale`; byte order is a Task-4 hardware-verification item (see Task 4) — implement big-endian now, flip to little-endian here if verification shows otherwise.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_decoder.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ve_autotune/decoder.py tests/test_decoder.py
git commit -m "feat: decode raw ECU channel bytes to scaled float values"
```

---

### Task 4: Serial frame protocol (build/parse) + hardware verification

**Files:**
- Create: `ve_autotune/protocol.py` (frame functions only in this task; `TSProtocol` client comes in Task 5)
- Test: `tests/test_protocol.py`

**Interfaces:**
- Produces: `build_request(command: bytes) -> bytes` (`[u16 BE len(command)][command][u32 BE crc32(command)]`); `parse_response(frame: bytes) -> bytes` (validates length prefix and trailing CRC32, returns the payload, raises `FrameError` on mismatch).

- [ ] **Step 1: Write the failing test**

```python
def test_build_request_frames_command():
    frame = build_request(b"S")
    assert frame[0:2] == (1).to_bytes(2, "big")
    assert frame[2:3] == b"S"
    assert len(frame) == 2 + 1 + 4

def test_parse_response_round_trip():
    payload = b"\x00" + bytes(range(10))
    frame = build_request(payload)  # reuse same framing for response in this test
    assert parse_response(frame) == payload

def test_parse_response_bad_crc_raises():
    frame = bytearray(build_request(b"S"))
    frame[-1] ^= 0xFF
    with pytest.raises(FrameError):
        parse_response(bytes(frame))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_protocol.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `build_request`, `parse_response`, `FrameError` in `ve_autotune/protocol.py`**

CRC32 via `zlib.crc32`, big-endian 2-byte length and 4-byte CRC as specified in Interfaces.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_protocol.py -v`
Expected: PASS

- [ ] **Step 5: Manual hardware verification (not automated — requires the real ECU on Windows)**

Connect over the real COM port at 115200 baud, send `build_request(b"S")`, print the raw received bytes. Compare against this frame format. If the signature string does not come back cleanly: try (a) swapping length/CRC to little-endian, (b) removing the CRC trailer, (c) checking for an extra single ACK byte before the payload. Adjust `build_request`/`parse_response` to match, add a regression test fixture from the captured real bytes, and note the final confirmed format in the spec's "Pozostaje do zweryfikowania" section.

- [ ] **Step 6: Commit**

```bash
git add ve_autotune/protocol.py tests/test_protocol.py
git commit -m "feat: TunerStudio-style request/response framing with CRC32"
```

---

### Task 5: TSProtocol client (handshake, live block read, page read)

**Files:**
- Create: `ve_autotune/protocol.py` (extend — add `TSProtocol` class)
- Test: `tests/test_protocol.py` (extend, using a fake serial transport)

**Interfaces:**
- Consumes: `build_request`, `parse_response`, `FrameError` (Task 4); `ChannelDef` (Task 2); `decode_channel`, `decode_bit` (Task 3).
- Produces: `class TSProtocol: __init__(self, transport)`; `connect(self) -> str` (sends `S`, returns signature string); `read_output_channels(self, channels: dict[str, ChannelDef]) -> dict[str, float]` (sends `O` + offset 0 + count 2248, decodes all given channels from the block); `read_page_u32(self, page: int, offset: int) -> int` (page-read command, returns raw u32 for bit-flag checks like the closed-loop flag).

- [ ] **Step 1: Write the failing test**

```python
class FakeTransport:
    def __init__(self, responses: list[bytes]):
        self._responses = list(responses)
        self.sent = []
    def write(self, data: bytes): self.sent.append(data)
    def read(self, n: int) -> bytes: return self._responses.pop(0)

def test_connect_returns_signature():
    sig = b"rusEFI master.2026.11.06.mre_f4.425490096"
    transport = FakeTransport([build_request(sig)])
    proto = TSProtocol(transport)
    assert proto.connect() == sig.decode()

def test_read_output_channels_decodes_known_fields():
    block = bytearray(2248)
    block[4:6] = (3500).to_bytes(2, "big")  # RPMValue
    transport = FakeTransport([build_request(bytes(block))])
    proto = TSProtocol(transport)
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    assert proto.read_output_channels(channels) == {"RPMValue": 3500.0}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_protocol.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `TSProtocol` in `ve_autotune/protocol.py`**

`connect`/`read_output_channels`/`read_page_u32` each: build the appropriate command bytes (`b"S"`, `b"O" + offset.to_bytes(2,"big") + count.to_bytes(2,"big")`, a page-read command analogous to `O` but against the tune page), write via `transport.write(build_request(...))`, read raw bytes via `transport.read(...)`, unwrap with `parse_response`, then decode. Exact page-read command byte and whether a length needs to be read before the frame is part of the Task 4 Step 5 hardware verification — implement against the same assumed framing and flag it there if wrong.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_protocol.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ve_autotune/protocol.py tests/test_protocol.py
git commit -m "feat: TSProtocol client for handshake, live channels, and page reads"
```

---

### Task 6: Live logger loop (CSV output)

**Files:**
- Create: `ve_autotune/logger.py`
- Test: `tests/test_logger.py`

**Interfaces:**
- Consumes: `TSProtocol.read_output_channels` (Task 5); `Config` (Task 1).
- Produces: `class LiveLogger: __init__(self, protocol: TSProtocol, channels: dict[str, ChannelDef], config: Config)`; `run(self, out_path: str, stop_event, clock=time.monotonic, sleep=time.sleep) -> int` (returns row count written; loops at `1/config.rate_hz` interval until `stop_event.is_set()`, writes a CSV row per sample with `timestamp` + one column per channel name).

- [ ] **Step 1: Write the failing test**

```python
def test_run_writes_expected_rows(tmp_path):
    protocol = FakeProtocolThatReturnsFixedSamples([{"RPMValue": 1000.0}, {"RPMValue": 1010.0}])
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    cfg = Config(port="COM3", rate_hz=20.0)
    stop_event = threading.Event()
    logger = LiveLogger(protocol, channels, cfg)
    # fake clock/sleep that stops after 2 samples
    ...
    count = logger.run(str(tmp_path / "log.csv"), stop_event, clock=fake_clock, sleep=fake_sleep)
    assert count == 2
    rows = list(csv.DictReader(open(tmp_path / "log.csv")))
    assert rows[0]["RPMValue"] == "1000.0"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_logger.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `LiveLogger` in `ve_autotune/logger.py`**

On a `FrameError` from a single read, log a warning and skip that sample (continue the loop) rather than crashing — this is the dropped-byte/resync case from Review Focus.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_logger.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ve_autotune/logger.py tests/test_logger.py
git commit -m "feat: live logging loop writing timestamped CSV"
```

---

### Task 7: Filters — steady-state mask, lambda lag shift, plausibility bounds

**Files:**
- Create: `ve_autotune/filters.py`
- Test: `tests/test_filters.py`

**Interfaces:**
- Consumes: `Config` fields `max_drpm_dt`, `max_dtps_dt`, `lambda_lag_ms`, `lambda_min`, `lambda_max` (Task 1).
- Produces: `steady_state_mask(df: pandas.DataFrame, max_drpm_dt: float, max_dtps_dt: float) -> pandas.Series[bool]`; `shift_lambda(df: pandas.DataFrame, lag_ms: float) -> pandas.DataFrame` (returns a copy with `lambdaValue` time-shifted by `lag_ms` against `timestamp`); `plausible_lambda_mask(df: pandas.DataFrame, lambda_min: float, lambda_max: float) -> pandas.Series[bool]`.

- [ ] **Step 1: Write the failing test**

```python
def test_steady_state_mask_flags_rapid_rpm_change():
    df = pd.DataFrame({"timestamp": [0.0, 0.05, 0.10], "RPMValue": [3000, 3010, 4000], "TPSValue": [50, 50, 50]})
    mask = steady_state_mask(df, max_drpm_dt=2000.0, max_dtps_dt=50.0)
    assert list(mask) == [True, True, False]  # 990 RPM jump in 0.05s = 19800 RPM/s > threshold

def test_shift_lambda_moves_values_earlier():
    df = pd.DataFrame({"timestamp": [0.0, 0.1, 0.2], "lambdaValue": [1.0, 0.9, 0.95]})
    shifted = shift_lambda(df, lag_ms=100)
    assert shifted["lambdaValue"].iloc[0] == pytest.approx(0.9)

def test_plausible_lambda_mask_rejects_out_of_range():
    df = pd.DataFrame({"lambdaValue": [0.5, 0.9, 1.5]})
    mask = plausible_lambda_mask(df, lambda_min=0.65, lambda_max=1.3)
    assert list(mask) == [False, True, False]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_filters.py -v`
Expected: FAIL

- [ ] **Step 3: Implement the three functions in `ve_autotune/filters.py`**

`steady_state_mask`: compute per-row `d/dt` via `diff()/diff(timestamp)`, mark `False` where either absolute rate exceeds its threshold. `shift_lambda`: interpolate `lambdaValue` at `timestamp - lag_ms/1000` (use `numpy.interp` against the original series). `plausible_lambda_mask`: simple range check.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_filters.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ve_autotune/filters.py tests/test_filters.py
git commit -m "feat: steady-state, lambda-lag, and plausibility filters"
```

---

### Task 8: MSQ table reader/writer

**Files:**
- Create: `ve_autotune/msq.py`
- Test: `tests/test_msq.py`
- Test fixture: `tests/fixtures/sample_tune.msq` (minimal valid `.msq` XML with a 16×16 `veTable`/`veRpmBins`/`veLoadBins` and `lambdaTable`/`lambdaRpmBins`/`lambdaLoadBins`, trimmed from the real file structure)

**Interfaces:**
- Produces: `class MsqTune: __init__(self, path: str)`; `get_table(self, table_name: str) -> tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]` (returns `(values[16][16], rpm_bins[16], load_bins[16])`, raises `ValueError` if shape isn't 16×16); `set_table(self, table_name: str, values: numpy.ndarray) -> None` (validates shape, updates the in-memory XML tree); `save(self, path: str) -> None`.

- [ ] **Step 1: Write the failing test**

```python
def test_get_table_reads_ve_table():
    tune = MsqTune(FIXTURE_PATH)
    values, rpm_bins, load_bins = tune.get_table("veTable")
    assert values.shape == (16, 16)
    assert rpm_bins.shape == (16,)

def test_set_table_rejects_wrong_shape():
    tune = MsqTune(FIXTURE_PATH)
    with pytest.raises(ValueError):
        tune.set_table("veTable", numpy.zeros((8, 8)))

def test_save_round_trips_modified_values(tmp_path):
    tune = MsqTune(FIXTURE_PATH)
    values, rpm_bins, load_bins = tune.get_table("veTable")
    values[0][0] = 55.5
    tune.set_table("veTable", values)
    out_path = tmp_path / "out.msq"
    tune.save(str(out_path))
    reloaded = MsqTune(str(out_path))
    new_values, _, _ = reloaded.get_table("veTable")
    assert new_values[0][0] == pytest.approx(55.5)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_msq.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `MsqTune` in `ve_autotune/msq.py`**

Use `lxml.etree` to parse `<constant cols="16" rows="16" name="veTable">` (whitespace/newline-separated float rows) and the matching `*RpmBins`/`*LoadBins` 1-D constants; `set_table` re-serializes the matrix back into the element's text in the same format (same digit count as the `digits` attribute) before `save` writes the tree to disk.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_msq.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ve_autotune/msq.py tests/test_msq.py tests/fixtures/sample_tune.msq
git commit -m "feat: read/write 16x16 named tables in .msq tune files"
```

---

### Task 9: VE/AFR correction engine

**Files:**
- Create: `ve_autotune/autotune.py`
- Test: `tests/test_autotune.py`

**Interfaces:**
- Consumes: `MsqTune.get_table` output shape (Task 8); filtered log as a `pandas.DataFrame` with columns `RPMValue, MAPValue, lambdaValue` (post-Task-7 filtering, already restricted to plausible+steady rows) and a lambda-target lookup (the current table's own values, for `veTable` correction, or a user-supplied target series for `lambdaTable` correction — see Step 3).
- Produces: `@dataclass CellReport: rpm_bin: int; load_bin: int; samples: float; old_value: float; new_value: float; updated: bool`; `compute_correction(log_df: pandas.DataFrame, rpm_bins: numpy.ndarray, load_bins: numpy.ndarray, old_values: numpy.ndarray, target_lookup: Callable[[float, float], float], coverage_min: int, smoothing_pct: float) -> tuple[numpy.ndarray, list[CellReport]]`.

- [ ] **Step 1: Write the failing test**

```python
def test_compute_correction_updates_well_covered_cell():
    rpm_bins = numpy.array([3000, 4000])
    load_bins = numpy.array([50, 100])
    old_values = numpy.array([[80.0, 85.0], [82.0, 88.0]])
    log_df = pd.DataFrame({
        "RPMValue": [3000]*5,
        "MAPValue": [50]*5,
        "lambdaValue": [0.9]*5,  # richer than target 1.0 -> VE should increase
    })
    target = lambda rpm, load: 1.0
    new_values, reports = compute_correction(log_df, rpm_bins, load_bins, old_values, target, coverage_min=3, smoothing_pct=15.0)
    assert new_values[0][0] > old_values[0][0]
    assert reports[0].updated is True

def test_compute_correction_leaves_uncovered_cell_unchanged():
    rpm_bins = numpy.array([3000, 4000])
    load_bins = numpy.array([50, 100])
    old_values = numpy.array([[80.0, 85.0], [82.0, 88.0]])
    log_df = pd.DataFrame({"RPMValue": [], "MAPValue": [], "lambdaValue": []})
    new_values, reports = compute_correction(log_df, rpm_bins, load_bins, old_values, lambda r, l: 1.0, coverage_min=3, smoothing_pct=15.0)
    assert (new_values == old_values).all()
    assert all(not r.updated for r in reports)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_autotune.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `compute_correction` in `ve_autotune/autotune.py`**

For each log row, find the 4 nearest `(rpm_bin, load_bin)` grid points, compute inverse-distance weights, and accumulate `(weight, weight * lambdaValue)` into each cell's accumulators plus a plain sample counter. For each cell with `samples >= coverage_min`: `measured = weighted_sum / weight_sum`; `new = old_values[cell] * (measured / target_lookup(rpm_bins[cell], load_bins[cell]))`; if `abs(new - neighbor_avg) / neighbor_avg * 100 > smoothing_pct` and `samples < 2 * coverage_min`, blend `new` 50/50 with `neighbor_avg` instead. Cells below threshold keep `old_values[cell]` and get `updated=False` in the report. `target_lookup` lets the same function correct `veTable` (target = the existing `lambdaTable`'s value at that cell) and `lambdaTable` (target = a caller-supplied constant-1.0 "match what was measured" function, per the "tak" decision to also update lambda targets from achieved values) without duplicating the loop.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_autotune.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ve_autotune/autotune.py tests/test_autotune.py
git commit -m "feat: bilinear-weighted VE/lambda correction engine with coverage and smoothing"
```

---

### Task 10: CLI wiring and end-to-end smoke test

**Files:**
- Create: `ve_autotune/cli.py`
- Modify: `pyproject.toml:entry-points` (Task 1's file) to add a `ve-autotune` console script
- Test: `tests/test_cli_tune_end_to_end.py`

**Interfaces:**
- Consumes: everything from Tasks 1–9.
- Produces: `main(argv: list[str]) -> int`; `list_available_ports() -> list[str]` (wraps `serial.tools.list_ports.comports()`); subcommand `log` (if `--port` is omitted, prints `list_available_ports()` and exits asking the user to pick one rather than guessing; if `--port` is given but not in `list_available_ports()`, prints a clear error and exits non-zero instead of attempting to open it — the "wrong/unavailable COM port" Review Focus item; otherwise opens the serial port via `pyserial`, runs `LiveLogger` until Ctrl+C, writes CSV); subcommand `tune` (reads a CSV log + an input `.msq`, applies Task 7 filters, runs Task 9 `compute_correction` for `veTable` then `lambdaTable`, writes an output `.msq` via Task 8, and writes a human-readable coverage/change report as `<output>.report.txt`). If, after filtering, total weighted samples across all cells fall below a configurable overall minimum (default: 10% of cells meeting `coverage_min`), `tune` must refuse to write the `.msq`, print a clear error, and exit non-zero (the "near-zero coverage" Review Focus item) — still write the report so the user can see why.

- [ ] **Step 1: Write the failing test**

```python
def test_tune_command_end_to_end(tmp_path):
    log_csv = write_synthetic_log(tmp_path, n_rows=200, well_covered=True)
    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"
    rc = main(["tune", "--log", str(log_csv), "--in-msq", str(input_msq), "--out-msq", str(output_msq)])
    assert rc == 0
    assert output_msq.exists()
    assert (tmp_path / "out.msq.report.txt").exists()

def test_tune_command_refuses_on_near_zero_coverage(tmp_path):
    log_csv = write_synthetic_log(tmp_path, n_rows=3, well_covered=False)
    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"
    rc = main(["tune", "--log", str(log_csv), "--in-msq", str(input_msq), "--out-msq", str(output_msq)])
    assert rc != 0
    assert not output_msq.exists()

def test_log_command_rejects_unavailable_port(monkeypatch):
    monkeypatch.setattr("ve_autotune.cli.list_available_ports", lambda: ["COM3"])
    rc = main(["log", "--port", "COM9"])
    assert rc != 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_cli_tune_end_to_end.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `main` and both subcommands in `ve_autotune/cli.py`**

Wire `Config` (Task 1) → `ini_parser`/`decoder`/`protocol` (Tasks 2–5, `log` only) → `filters` (Task 7) → `autotune.compute_correction` (Task 9, called twice: once per table) → `msq.MsqTune` (Task 8) → report text file listing, per table, each `CellReport`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_cli_tune_end_to_end.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add ve_autotune/cli.py pyproject.toml tests/test_cli_tune_end_to_end.py
git commit -m "feat: wire log/tune CLI subcommands end to end"
```
