import struct

from ve_autotune.ini_parser import ChannelDef

_STRUCT_FORMATS = {
    "U08": "B",
    "S08": "b",
    "U16": "H",
    "S16": "h",
    "U32": "I",
    "S32": "i",
    "F32": "f",
}


def decode_channel(raw: bytes, channel: ChannelDef) -> float:
    # mainController.ini declares `endianness = little` for the live
    # OutputChannels block, so channel values are packed little-endian.
    fmt = _STRUCT_FORMATS[channel.dtype]
    (value,) = struct.unpack_from("<" + fmt, raw, offset=channel.offset)
    return value * channel.scale


def decode_bit(raw: bytes, offset: int, bit: int) -> bool:
    (word,) = struct.unpack_from("<I", raw, offset=offset)
    return bool((word >> bit) & 1)


def channel_width(channel: ChannelDef) -> int:
    """Number of bytes `channel` occupies in the live OutputChannels block."""
    return struct.calcsize(_STRUCT_FORMATS[channel.dtype])
