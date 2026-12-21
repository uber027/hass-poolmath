"""Validated, non-identifying pool configuration from the Pool Math API."""

from dataclasses import dataclass
from math import isfinite
from typing import Any, Mapping


def _number(value: Any, *, positive: bool = False) -> float | None:
    """Accept finite nonnegative JSON numbers, excluding booleans."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    if not isfinite(number) or number < 0 or (positive and number == 0):
        return None
    return number


def _enum(value: Any) -> int | None:
    """Preserve integer codes without assuming undocumented meanings."""
    return value if type(value) is int and value >= 0 else None


@dataclass(frozen=True, slots=True)
class PoolConfiguration:
    """Pool settings, excluding account and pool identifiers."""

    pool_type: str | None
    build_type_code: int | None
    chemistry_type_code: int | None
    volume: float | None
    volume_unit_code: int | None
    temperature_unit_code: int | None
    swg_lbs_per_day: float | None
    fc_target_override: float | None
    normal_pressure: float | None

    @classmethod
    def from_api(cls, pool: Mapping[str, Any]) -> "PoolConfiguration":
        """Parse optional settings without rejecting valid chemistry data."""
        pool_type = pool.get("type")
        return cls(
            pool_type=pool_type if pool_type in ("pool", "spa") else None,
            build_type_code=_enum(pool.get("buildType")),
            chemistry_type_code=_enum(pool.get("chemType")),
            volume=_number(pool.get("volume"), positive=True),
            volume_unit_code=_enum(pool.get("poolVolumeUnit")),
            temperature_unit_code=_enum(pool.get("waterTempUnitDefault")),
            swg_lbs_per_day=_number(pool.get("swgLbsPerDay"), positive=True),
            fc_target_override=_number(pool.get("overrideFCTarget"), positive=True),
            normal_pressure=_number(pool.get("normalPressure")),
        )
