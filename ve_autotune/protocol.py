import zlib

from ve_autotune.decoder import channel_width, decode_channel
from ve_autotune.ini_parser import ChannelDef


class FrameError(Exception):
    """Raised when a received frame's length prefix or CRC doesn't match."""


def build_request(command: bytes) -> bytes:
    length = len(command).to_bytes(2, "big")
    crc = zlib.crc32(command).to_bytes(4, "big")
    return length + command + crc


def parse_response(frame: bytes) -> bytes:
    if len(frame) < 6:
        raise FrameError(f"frame too short: {len(frame)} bytes")
    length = int.from_bytes(frame[0:2], "big")
    payload = frame[2 : 2 + length]
    trailing_crc = frame[2 + length : 2 + length + 4]
    if len(payload) != length or len(trailing_crc) != 4:
        raise FrameError("frame length prefix does not match frame size")
    expected_crc = zlib.crc32(payload).to_bytes(4, "big")
    if trailing_crc != expected_crc:
        raise FrameError("CRC32 mismatch")
    return payload


class TSProtocol:
    """Client for the rusEFI/TunerStudio-style serial protocol.

    `transport` only needs `write(bytes)` and `read(n) -> bytes`; a real
    pyserial.Serial instance satisfies this, as does FakeTransport in tests.
    """

    def __init__(self, transport):
        self._transport = transport

    def _read_exact(self, n: int) -> bytes:
        """Read exactly n bytes, looping over short reads like a real
        serial transport returns (pyserial's read(n) may hand back fewer
        than n bytes per call, never more)."""
        buf = bytearray()
        while len(buf) < n:
            chunk = self._transport.read(n - len(buf))
            if not chunk:
                raise FrameError(
                    f"timed out waiting for {n} bytes (got {len(buf)})"
                )
            buf += chunk
        return bytes(buf)

    def _request(self, command: bytes) -> bytes:
        self._transport.write(build_request(command))
        try:
            length_prefix = self._read_exact(2)
            length = int.from_bytes(length_prefix, "big")
            rest = self._read_exact(length + 4)
            return parse_response(length_prefix + rest)
        except FrameError:
            # Resync: discard whatever's left in the serial input buffer so
            # the next request starts cleanly, rather than reading stale
            # bytes from a dropped/corrupt frame as the next frame's header.
            reset = getattr(self._transport, "reset_input_buffer", None)
            if reset is not None:
                reset()
            raise

    def _ok_data(self, command: bytes) -> bytes:
        """Send `command` and return the reply data after its status byte.

        Verified on a real rusEFI (mre_f4, over Bluetooth): every reply
        payload starts with a status byte, 0x00 = OK; anything else (e.g.
        0x84 = out of range, 0x83 = unrecognized command) is an error.
        """
        payload = self._request(command)
        if not payload:
            raise FrameError("empty reply from ECU")
        if payload[0] != 0:
            raise FrameError(f"ECU rejected command {command[:1]!r} with status 0x{payload[0]:02x}")
        return payload[1:]

    def connect(self) -> str:
        return self._ok_data(b"S").rstrip(b"\x00").decode()

    def read_output_channels(self, channels: dict[str, ChannelDef]) -> dict[str, float]:
        # Read only as many bytes as the requested channels actually need
        # (capped at 2248, the full OutputChannels block size), rather than
        # always pulling the full block: far cheaper per sample at 115200
        # baud, and avoids exceeding the ini's blockingFactor=1024 chunk
        # size when only a handful of channels are being logged.
        offset = 0
        needed = max(
            (ch.offset + channel_width(ch) for ch in channels.values()), default=0
        )
        count = min(max(needed, 1), 2248)
        # offset/count are little-endian (the ini's `endianness = little`);
        # a real rusEFI answers big-endian ones with status 0x84.
        command = b"O" + offset.to_bytes(2, "little") + count.to_bytes(2, "little")
        block = self._ok_data(command)
        return {name: decode_channel(block, channel) for name, channel in channels.items()}

    def read_page_u32(self, page: int, offset: int) -> int:
        # mainController.ini: pageReadCommand = "R%2i%2o%2c" -- 2-byte page
        # identifier, 2-byte offset, 2-byte count, all little-endian
        # (verified against a real ECU, like the 'O' command).
        command = (
            b"R"
            + page.to_bytes(2, "little")
            + offset.to_bytes(2, "little")
            + (4).to_bytes(2, "little")
        )
        data = self._ok_data(command)
        return int.from_bytes(data[0:4], "little")
