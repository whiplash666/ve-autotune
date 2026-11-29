import pytest

from ve_autotune.decoder import decode_bit, decode_channel
from ve_autotune.ini_parser import ChannelDef


def test_decode_u16_scaled():
    # rusEFI's mainController.ini declares `endianness = little` for the
    # live OutputChannels block, so values are packed little-endian.
    raw = (2000).to_bytes(2, "little")
    ch = ChannelDef("RPMValue", "U16", 0, 1.0)
    assert decode_channel(raw, ch) == 2000.0


def test_decode_s16_negative():
    raw = (-150).to_bytes(2, "little", signed=True)
    ch = ChannelDef("x", "S16", 0, 0.01)
    assert decode_channel(raw, ch) == pytest.approx(-1.5)


def test_decode_bit_flag():
    raw = (0b10).to_bytes(4, "little")
    assert decode_bit(raw, 0, 1) is True
    assert decode_bit(raw, 0, 0) is False
