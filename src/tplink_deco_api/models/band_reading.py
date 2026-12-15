"""A numeric reading per Wi-Fi band, such as signal strength or link rate."""

from __future__ import annotations

from dataclasses import dataclass

from .._json import JsonObject, get_optional_int


@dataclass(frozen=True)
class BandReading:
    """One integer per radio band; ``None`` when the router did not report that band."""

    band2_4: int | None = None
    band5: int | None = None
    band5_2: int | None = None
    band6: int | None = None
    band6_2: int | None = None

    @classmethod
    def from_api(cls, data: JsonObject) -> BandReading:
        """Build ``BandReading`` from a per-band object whose values are ints or numeric strings."""
        return cls(
            band2_4=get_optional_int(data, "band2_4"),
            band5=get_optional_int(data, "band5"),
            band5_2=get_optional_int(data, "band5_2"),
            band6=get_optional_int(data, "band6"),
            band6_2=get_optional_int(data, "band6_2"),
        )
