"""Verified setting masks and raw-value domains."""

from ...coffee_platform.domain import MachineCapabilities
from ._options import nivona_number_range


def can_read_setting(caps: MachineCapabilities | None, setting_id: int) -> bool:
    """Keep generic registers separate from the model-specific setting namespace."""
    if setting_id < 100:
        return setting_id != 15 and (caps is None or setting_id not in caps.unsupported_generic_setting_ids)
    return caps is not None and any(
        s.setting_id == setting_id and s.is_verified for s in caps.settings
    )


def validate_setting(caps: MachineCapabilities | None, setting_id: int, value: object) -> int:
    """Reject unsupported settings, ambiguous codes and fractional input before HW."""
    if not can_read_setting(caps, setting_id):
        raise ValueError(f"Setting {setting_id} is unsupported or unverified for this machine")
    if not isinstance(value, (int, float)):
        raise ValueError(f"Setting {setting_id} must be an integer")
    try:
        number = int(value)
    except (ValueError, OverflowError) as err:
        raise ValueError(f"Setting {setting_id} must be a finite integer") from err
    if number != value or not -2147483648 <= number <= 2147483647:
        raise ValueError(f"Setting {setting_id} must be a signed 32-bit integer")
    if setting_id >= 100:
        setting = next(s for s in caps.settings if s.setting_id == setting_id)
        if not setting.is_writable:
            raise ValueError(f"Setting {setting_id} is read-only")
        if setting.options:
            if number not in dict(setting.options):
                raise ValueError(f"Invalid value {number} for setting {setting_id}")
        else:
            minimum, maximum, _ = nivona_number_range(setting)
            if not minimum <= number <= maximum:
                raise ValueError(f"Setting {setting_id} must be between {minimum} and {maximum}")
    return number
