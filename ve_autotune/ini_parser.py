import re
from dataclasses import dataclass


@dataclass
class ChannelDef:
    name: str
    dtype: str
    offset: int
    scale: float
    page: int | None = None


_SCALAR_RE = re.compile(
    r"^\s*(?P<name>\w+)\s*=\s*scalar\s*,\s*(?P<dtype>\w+)\s*,\s*(?P<offset>\d+)\s*,"
    r"\s*\"[^\"]*\"\s*,\s*(?P<scale>[0-9eE.+-]+)\s*,"
)

_BITS_RE = re.compile(
    r"^\s*(?P<name>\w+)\s*=\s*bits\s*,\s*(?P<dtype>\w+)\s*,\s*(?P<offset>\d+)\s*,"
)


_SECTION_HEADER_RE = re.compile(r"^\s*\[(?P<name>\w+)\]\s*$")


def _extract_section(ini_text: str, section_name: str) -> str:
    """Return only the lines between `[section_name]` and the next
    `[...]` header (or end of file). A real mainController.ini declares
    the same field names (and even reuses offsets) in other sections such
    as [Constants], so scoping to the section is required, not optional:
    an unscoped scan picks up Constants-page fields whose offsets index a
    different memory page than the live OutputChannels block the 'O'
    command reads, and decode_channel then reads past the end of that
    block.
    """
    lines = ini_text.splitlines()
    in_section = False
    collected: list[str] = []
    for line in lines:
        header = _SECTION_HEADER_RE.match(line)
        if header:
            in_section = header["name"] == section_name
            continue
        if in_section:
            collected.append(line)
    return "\n".join(collected)


def parse_output_channels(ini_text: str) -> dict[str, ChannelDef]:
    """Parse the scalar fields of a rusEFI/TunerStudio [OutputChannels] block.

    Only `name = scalar, TYPE, offset, "unit", scale, translate` lines
    inside the `[OutputChannels]` section are kept; `bits`-type lines
    (status flags) are skipped here, and fields declared in any other
    section (e.g. Constants-page fields with offsets into a different
    memory page) are ignored.
    """
    section_text = _extract_section(ini_text, "OutputChannels")
    channels: dict[str, ChannelDef] = {}
    for line in section_text.splitlines():
        match = _SCALAR_RE.match(line)
        if not match:
            continue
        channels[match["name"]] = ChannelDef(
            name=match["name"],
            dtype=match["dtype"],
            offset=int(match["offset"]),
            scale=float(match["scale"]),
        )
    return channels


def parse_named_constant(ini_text: str, name: str) -> ChannelDef:
    """Find a single named constant (scalar or bits) anywhere in the ini text.

    For a `bits` line, the returned ChannelDef describes the containing word
    (dtype/offset of the u32/etc. the bit lives in) so the caller can mask
    the specific bit itself.
    """
    for line in ini_text.splitlines():
        if not line.strip().startswith(name):
            continue
        match = _SCALAR_RE.match(line)
        if match and match["name"] == name:
            return ChannelDef(
                name=match["name"],
                dtype=match["dtype"],
                offset=int(match["offset"]),
                scale=float(match["scale"]),
            )
        match = _BITS_RE.match(line)
        if match and match["name"] == name:
            return ChannelDef(
                name=match["name"],
                dtype=match["dtype"],
                offset=int(match["offset"]),
                scale=1.0,
            )
    raise KeyError(f"constant {name!r} not found in ini text")
