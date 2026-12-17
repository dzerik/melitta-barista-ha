"""Incoming status semantics, independent of outgoing process-start codes."""

import struct

from ...coffee_platform.domain import InfoMessage, MachineProcess, MachineStatus, Manipulation, SubProcess
from ._catalog import FAMILY_STATUS_PROFILES, PROFILES, StatusProfile

_NICR795_CARE = {
    "FROTHER_RINSE": ("Frother Rinse", 1),
    "CLEANING": ("Brewing Unit Cleaning", 2),
    "INTENSIVE_CLEAN": ("Frother Cleaning", 2),
    "DESCALING": ("Descaling", 2),
}
_ACTIONS = {
    "bu_removed": Manipulation.BU_REMOVED,
    "trays_missing": Manipulation.TRAYS_MISSING,
    "empty_trays": Manipulation.EMPTY_TRAYS,
    "fill_water": Manipulation.FILL_WATER,
    "fill_powder": Manipulation.FILL_POWDER,
    "close_powder_lid": Manipulation.CLOSE_POWDER_LID,
    "confirm_rinse": Manipulation.FLUSH_REQUIRED,
}


def parse_status(
    family_key: str | None, data: bytes, *, status_profile_key: str | None = None,
    draft: StatusProfile | None = None,
) -> MachineStatus:
    """Decode HX with a stock profile or an isolated display-only draft."""
    profile = status_profile_key or FAMILY_STATUS_PROFILES.get(family_key or "", "unknown")
    if len(data) < 8:
        return MachineStatus(
            status_profile_key=profile, brew_blocked=True, prompt_confirmable=False,
        )
    raw_process, raw_sub, message, raw_progress = struct.unpack(">hhhh", data[:8])
    table = draft or PROFILES.get(profile)
    if table is None:
        return MachineStatus(
            raw_process=raw_process, raw_sub_process=raw_sub, raw_message=message,
            progress=raw_progress, raw_progress=raw_progress, status_profile_key=profile,
            message_key="none" if message == 0 else "unknown",
            brew_blocked=True, prompt_confirmable=False,
        )
    job = table.processes.get(raw_process)
    process = MachineProcess.__members__.get(job)
    phase = table.phases.get(raw_sub)
    nivo8 = profile in ("ef1040", "ef1040-nitro", "ef1187")
    if process != MachineProcess.PRODUCT and (nivo8 or (profile == "ef698" and raw_sub == 8)):
        phase = None

    maintenance_label = None
    process_label_key = None
    maintenance_phases = 1
    maintenance_raw_progress_max = None
    progress = raw_progress
    if job == "BREW_UNIT_RINSE":
        process = MachineProcess.EASY_CLEAN
        maintenance_label = "Brewing Unit Rinse"
        process_label_key = "actions.easy_clean.description"
    elif job == "FROTHER_RINSE":
        process = MachineProcess.EASY_CLEAN
        maintenance_label = "Frother Rinse"

    is_nicr795 = family_key == "79x" and profile == "ef253-795"
    if is_nicr795 and job in _NICR795_CARE:
        maintenance_label, maintenance_phases = _NICR795_CARE[job]
        maintenance_raw_progress_max = 1000
        progress = min(max(raw_progress, 0), maintenance_raw_progress_max) // 10

    key = "none" if message == 0 else table.messages.get(message, "unknown")
    return MachineStatus(
        process=process,
        sub_process=SubProcess.__members__.get(phase),
        reports_brew_cancellation=nivo8,
        info_messages=InfoMessage.PREPARATION_CANCELLED if nivo8 and key == "process_aborted" else InfoMessage(0),
        manipulation=_ACTIONS.get(key, Manipulation.NONE),
        progress=progress,
        raw_process=raw_process, raw_sub_process=raw_sub, raw_message=message,
        message_key=key, status_profile_key=profile,
        brew_blocked=family_key is None or message != 0,
        prompt_confirmable=(
            draft is None and key == "confirm_rinse" and process in (MachineProcess.READY, MachineProcess.PRODUCT)
        ),
        raw_progress=raw_progress,
        maintenance_raw_progress_max=maintenance_raw_progress_max,
        is_frother_rinse=job == "FROTHER_RINSE",
        report_process_activity=nivo8 and process in (MachineProcess.PRODUCT, MachineProcess.BUSY),
        process_label_key=process_label_key,
        maintenance_label=maintenance_label, maintenance_phases=maintenance_phases,
        maintenance_transition_after=(
            MachineProcess.DESCALING if is_nicr795 and raw_process == 99 and message == 0 else None
        ),
    )
