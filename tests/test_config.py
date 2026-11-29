from ve_autotune.config import parse_args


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


def test_log_command_allows_omitting_port_to_list_available_ports():
    # Review Focus #1: the tool must list available ports when the user
    # doesn't know which one to pick, rather than forcing --port up front.
    cfg = parse_args(["log"])
    assert cfg.port == ""


def test_parse_args_max_change_pct_default_and_override():
    cfg = parse_args(["tune"])
    assert cfg.max_change_pct == 25.0
    cfg = parse_args(["tune", "--max-change-pct", "10"])
    assert cfg.max_change_pct == 10.0


def test_update_lambda_targets_defaults_to_off():
    # Rewriting lambdaTable to the achieved mixture and correcting veTable
    # to the true VE in the same pass can interact in ways the user needs
    # to consciously opt into (see cli.py's _cmd_tune docstring) -- default
    # to the conservative choice of leaving lambdaTable untouched.
    cfg = parse_args(["tune"])
    assert cfg.update_lambda_targets is False
    cfg = parse_args(["tune", "--update-lambda-targets"])
    assert cfg.update_lambda_targets is True
