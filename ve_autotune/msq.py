import numpy
from lxml import etree


def _find_constant(root, name: str):
    for element in root.iter("{*}constant"):
        if element.get("name") == name:
            return element
    raise KeyError(f"constant {name!r} not found in .msq file")


def _parse_floats(element) -> numpy.ndarray:
    return numpy.array([float(tok) for tok in element.text.split()])


def _format_value(value: float, digits: int) -> str:
    return f"{value:.{digits}f}"


class MsqTune:
    def __init__(self, path: str):
        self._path = path
        self._tree = etree.parse(path)
        self._root = self._tree.getroot()

    def get_table(
        self, table_name: str
    ) -> tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]:
        table_el = _find_constant(self._root, table_name)
        rows = int(table_el.get("rows"))
        cols = int(table_el.get("cols"))
        if rows != 16 or cols != 16:
            raise ValueError(
                f"table {table_name!r} is {rows}x{cols}, expected 16x16"
            )
        flat = _parse_floats(table_el)
        values = flat.reshape((rows, cols))

        rpm_bins_el = _find_constant(self._root, f"{table_name[:-5]}RpmBins")
        load_bins_el = _find_constant(self._root, f"{table_name[:-5]}LoadBins")
        rpm_bins = _parse_floats(rpm_bins_el)
        load_bins = _parse_floats(load_bins_el)
        if len(rpm_bins) != 16 or len(load_bins) != 16:
            raise ValueError(
                f"table {table_name!r} declares 16x16 but its bins are "
                f"{len(rpm_bins)} RPM x {len(load_bins)} Load -- "
                "mismatched or corrupted tune file"
            )
        return values, rpm_bins, load_bins

    def get_lambda_mode(self) -> bool:
        """True if lambdaTable stores lambda values, False if it stores AFR.

        Read from the tune's own `useLambdaOnInterface` setting ("Lambda"
        or "AFR") -- this must be checked per-file rather than assumed,
        since it determines the units of every lambdaTable value and of
        any target computed from it.
        """
        element = _find_constant(self._root, "useLambdaOnInterface")
        text = (element.text or "").strip().strip('"')
        return text.lower() == "lambda"

    def get_stoich_ratio(self) -> float:
        """The tune's configured stoichiometric A/F ratio (e.g. 14.7 for
        gasoline), used to convert between AFR and lambda units."""
        element = _find_constant(self._root, "stoichRatioPrimary")
        return float((element.text or "").strip())

    def get_closed_loop_enabled(self) -> bool | None:
        """Whether `fuelClosedLoopCorrectionEnabled` looks enabled in this
        tune, or None if the tune doesn't declare that constant at all.

        Spec requires warning the user if this looks enabled, since the
        dyno auto-tune session assumes closed-loop correction is off.
        """
        try:
            element = _find_constant(self._root, "fuelClosedLoopCorrectionEnabled")
        except KeyError:
            return None
        text = (element.text or "").strip().strip('"').lower()
        return text == "enabled"

    def set_table(self, table_name: str, values: numpy.ndarray) -> None:
        if values.shape != (16, 16):
            raise ValueError(
                f"table {table_name!r} must be 16x16, got shape {values.shape}"
            )
        table_el = _find_constant(self._root, table_name)
        digits = int(table_el.get("digits", "1"))
        lines = []
        for row in values:
            lines.append(" ".join(_format_value(v, digits) for v in row) + " ")
        table_el.text = "\n         " + "\n         ".join(lines) + "\n      "

    def save(self, path: str) -> None:
        self._tree.write(path, xml_declaration=True, encoding="ISO-8859-1")
