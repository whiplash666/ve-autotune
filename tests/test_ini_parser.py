from pathlib import Path

import pytest

from ve_autotune.ini_parser import ChannelDef, parse_named_constant, parse_output_channels

FIXTURE_TEXT = Path(__file__).parent.joinpath("fixtures/sample_output_channels.ini").read_text()


def test_parse_output_channels_known_fields():
    channels = parse_output_channels(FIXTURE_TEXT)
    assert channels["RPMValue"] == ChannelDef("RPMValue", "U16", 4, 1.0)
    assert channels["lambdaValue"] == ChannelDef("lambdaValue", "U16", 34, 0.0001)
    assert channels["MAPValue"].scale == pytest.approx(0.03333333333333333)


def test_parse_named_constant_closed_loop_flag():
    ch = parse_named_constant(FIXTURE_TEXT, "fuelClosedLoopCorrectionEnabled")
    assert ch.offset == 1436
    assert ch.dtype == "U32"


def test_parse_output_channels_ignores_fields_outside_the_section():
    # A real mainController.ini has thousands of `name = scalar, ...` lines
    # outside [OutputChannels] (Constants-page fields with large offsets
    # into a different memory page). Only lines inside the [OutputChannels]
    # section are live-channel fields decodable from the 'O' command block;
    # anything else must be ignored, or decode_channel will be asked to
    # read offsets far past the live block and raise struct.error.
    text = (
        "[Constants]\n"
        'notAnOutputChannel = scalar, U32, 16940, "m2", 0.01,\n'
        "[OutputChannels]\n"
        'RPMValue = scalar, U16, 4, "RPM", 1,\n'
        "[PcVariables]\n"
        'alsoNotAnOutputChannel = scalar, U16, 99999, "", 1,\n'
    )
    channels = parse_output_channels(text)
    assert "RPMValue" in channels
    assert "notAnOutputChannel" not in channels
    assert "alsoNotAnOutputChannel" not in channels
