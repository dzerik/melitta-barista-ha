"""Incoming status semantics, independent of outgoing process-start codes."""

import struct

from ...coffee_platform.domain import InfoMessage, MachineProcess, MachineStatus, Manipulation, SubProcess


_NIVO_8XXX_PROCESSES = {
    3: MachineProcess.READY, 4: MachineProcess.PRODUCT,
    5: MachineProcess.EASY_CLEAN, 99: MachineProcess.BUSY,
}

FAMILY_STATUS_PROFILES = {
    "600": "legacy-600", "700": "ef573", "79x": "ef253",
    "900": "legacy", "900-light": "ef698",
    "1030": "ef568", "1040": "ef568", "8000": "ef1040", "9101": "ef1109",
}

_COMMON_MESSAGES = {
    1: "bu_removed", 2: "trays_missing", 3: "empty_trays", 4: "fill_water",
}
_NIVO_8XXX_MESSAGES = {
    **_COMMON_MESSAGES, 5: "fill_powder", 6: "fill_beans", 255: "recipe_not_valid",
}
_EF1040_MESSAGES = {**_NIVO_8XXX_MESSAGES, 254: "process_aborted"}
_EF253_MESSAGES = {
    **_COMMON_MESSAGES, 5: "fill_powder", 6: "fill_beans",
    20: "wait", 40: "process_aborted",
}
_NIVO_8XXX_BOARD_MESSAGES = {
    "ef1040": _EF1040_MESSAGES,
    "ef1040-nitro": _EF1040_MESSAGES,
    "ef1187": {**_NIVO_8XXX_MESSAGES, 40: "process_aborted"},
}
_LEGACY_600_MESSAGES = {2: "trays_missing", 4: "fill_water"}
_NICR795_CARE = {
    13: (MachineProcess.EASY_CLEAN, "Frother Rinse", 1),
    14: (MachineProcess.CLEANING, "Brewing Unit Cleaning", 2),
    15: (MachineProcess.INTENSIVE_CLEAN, "Frother Cleaning", 2),
    16: (MachineProcess.DESCALING, "Descaling", 2),
}
_MESSAGES = {
    "legacy-600": _LEGACY_600_MESSAGES,
    "legacy-660": {**_LEGACY_600_MESSAGES, 3: "empty_trays"},
    "ef1109": {**_COMMON_MESSAGES, 5:"close_powder_lid", 6:"fill_beans",
               7:"fill_powder", 8:"wait", 9:"other", 254:"process_aborted", 255:"recipe_not_valid"},
    "ef573": {
        **_COMMON_MESSAGES,
        **dict.fromkeys((5, 6, 8, 9, 10, 11, 12, 13, 14), "other"),
        7: "fill_powder", 16: "wait", 20: "confirm_rinse",
    },
    "ef253": _EF253_MESSAGES,
    "ef253-795": _EF253_MESSAGES,
    "ef698": {
        **_COMMON_MESSAGES, 5: "close_powder_lid", 10: "fill_beans",
        11: "recipe_not_valid", 20: "confirm_rinse", 40: "process_aborted",
    },
    "ef568": {**_COMMON_MESSAGES, 5: "close_powder_lid", 6: "fill_beans"},
    **_NIVO_8XXX_BOARD_MESSAGES,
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
_LEGACY_SUBPROCESS = {
    1: SubProcess.GRINDING, 2: SubProcess.COFFEE,
    3: SubProcess.STEAM, 4: SubProcess.WATER,
}
_SUBPROCESSES = {
    "ef1109": {2:SubProcess.GRINDING, 5:SubProcess.COFFEE, 7:SubProcess.STEAM,
               8:SubProcess.STEAM, 9:SubProcess.WATER},
    "ef573": _LEGACY_SUBPROCESS, "ef698": _LEGACY_SUBPROCESS,
    "ef568": _LEGACY_SUBPROCESS,
}
_NIVO_8XXX_PRODUCT_PHASES = {
    1: SubProcess.GRINDING, 2: SubProcess.COFFEE, 4: SubProcess.STEAM, 8: SubProcess.WATER,
}


def parse_status(
    family_key: str | None, data: bytes, *, status_profile_key: str | None = None,
) -> MachineStatus:
    """Decode HX with family-specific messages and observed process states.

    Nonzero messages block brewing, including those without a known action.
    NICR 795 care programs report per-mille progress for the current phase.
    """
    profile = status_profile_key or FAMILY_STATUS_PROFILES.get(family_key or "", "unknown")
    if len(data) < 8:
        return MachineStatus(
            status_profile_key=profile, brew_blocked=True, prompt_confirmable=False,
        )
    raw_process, raw_sub, message, raw_progress = struct.unpack(">hhhh", data[:8])
    process = None
    sub_process = None
    maintenance_label = None
    process_label_key = None
    nivo8 = profile in _NIVO_8XXX_BOARD_MESSAGES
    if nivo8:
        process = _NIVO_8XXX_PROCESSES.get(raw_process)
        if process == MachineProcess.PRODUCT:
            sub_process = _NIVO_8XXX_PRODUCT_PHASES.get(raw_sub)
        elif process == MachineProcess.EASY_CLEAN:
            maintenance_label = "Brewing Unit Rinse"
            process_label_key = "actions.easy_clean.description"
    elif family_key in FAMILY_STATUS_PROFILES:
        ready, product = (3, 4) if family_key in ("8000", "9101") else (8, 11)
        process = {ready: MachineProcess.READY, product: MachineProcess.PRODUCT}.get(raw_process)
        sub_process = _SUBPROCESSES.get(profile, {}).get(raw_sub)
    if family_key == "9101" and raw_process == -1:
        process = MachineProcess.READY
    progress = raw_progress
    maintenance_raw_progress_max = None
    maintenance_phases = 1
    is_nicr795 = family_key == "79x" and profile == "ef253-795"
    care = _NICR795_CARE.get(raw_process) if is_nicr795 else None
    if care is not None:
        process, maintenance_label, maintenance_phases = care
        maintenance_raw_progress_max = 1000
        progress = min(max(raw_progress, 0), maintenance_raw_progress_max) // 10

    if profile == "ef698" and process == MachineProcess.PRODUCT and raw_sub == 8:
        # Americano bypass water is part of the same whole-drink progress.
        sub_process = SubProcess.WATER

    key = "none" if message == 0 else _MESSAGES.get(profile, {}).get(message, "unknown")
    return MachineStatus(
        process=process,
        sub_process=sub_process,
        reports_brew_cancellation=nivo8,
        info_messages=InfoMessage.PREPARATION_CANCELLED if nivo8 and key == "process_aborted" else InfoMessage(0),
        manipulation=_ACTIONS.get(key, Manipulation.NONE),
        progress=progress,
        raw_process=raw_process, raw_sub_process=raw_sub, raw_message=message,
        message_key=key, status_profile_key=profile,
        brew_blocked=family_key is None or message != 0,
        prompt_confirmable=(
            key == "confirm_rinse" and process in (MachineProcess.READY, MachineProcess.PRODUCT)
        ),
        raw_progress=raw_progress,
        maintenance_raw_progress_max=maintenance_raw_progress_max,
        is_frother_rinse=is_nicr795 and process == MachineProcess.EASY_CLEAN,
        report_process_activity=(
            nivo8 and process in (MachineProcess.PRODUCT, MachineProcess.BUSY)
        ),
        process_label_key=process_label_key,
        maintenance_label=maintenance_label, maintenance_phases=maintenance_phases,
        maintenance_transition_after=(
            MachineProcess.DESCALING if is_nicr795 and raw_process == 99 and message == 0 else None
        ),
    )
