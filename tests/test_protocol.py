import pytest

from ve_autotune.ini_parser import ChannelDef
from ve_autotune.protocol import FrameError, TSProtocol, build_request, parse_response


class FakeTransport:
    """Simulates a real serial transport: read(n) returns at most n bytes
    from a single incoming byte stream, never a whole frame at once."""

    def __init__(self, responses: list[bytes]):
        self._buffer = b"".join(responses)
        self.sent = []
        self.reset_calls = 0

    def write(self, data: bytes):
        self.sent.append(data)

    def read(self, n: int) -> bytes:
        chunk, self._buffer = self._buffer[:n], self._buffer[n:]
        return chunk

    def reset_input_buffer(self):
        self.reset_calls += 1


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


def test_connect_returns_signature():
    sig = b"rusEFI master.2026.11.06.mre_f4.425490096"
    transport = FakeTransport([build_request(sig)])
    proto = TSProtocol(transport)
    assert proto.connect() == sig.decode()


def test_read_output_channels_decodes_known_fields():
    block = bytearray(2248)
    block[4:6] = (3500).to_bytes(2, "little")  # RPMValue, little-endian per ini
    transport = FakeTransport([build_request(bytes(block))])
    proto = TSProtocol(transport)
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    assert proto.read_output_channels(channels) == {"RPMValue": 3500.0}


def test_read_page_u32_returns_raw_value():
    payload = (0b10).to_bytes(4, "big")
    transport = FakeTransport([build_request(payload)])
    proto = TSProtocol(transport)
    assert proto.read_page_u32(page=0, offset=1436) == 0b10


def test_request_reads_incrementally_across_short_reads():
    """A real transport may return fewer bytes than requested per read()
    call; _request must loop until it has the full length prefix and
    payload+CRC rather than assuming one read() returns everything."""

    class OneByteAtATimeTransport:
        def __init__(self, response: bytes):
            self._buffer = response
            self.sent = []

        def write(self, data: bytes):
            self.sent.append(data)

        def read(self, n: int) -> bytes:
            chunk, self._buffer = self._buffer[:1], self._buffer[1:]
            return chunk

    sig = b"rusEFI"
    transport = OneByteAtATimeTransport(build_request(sig))
    proto = TSProtocol(transport)
    assert proto.connect() == sig.decode()


def test_request_resyncs_transport_on_frame_error():
    transport = FakeTransport([b"\x00\x01", b"\xff", b"\x00\x00\x00\x00"])
    proto = TSProtocol(transport)
    with pytest.raises(FrameError):
        proto.connect()
    assert transport.reset_calls == 1
