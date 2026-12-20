"""Easy Clean confirmation prompt (process 17 / sub-process 30)."""

from __future__ import annotations

from custom_components.melitta_barista.brands.melitta import MelittaProfile
from custom_components.melitta_barista.const import (
    PROMPT_MANIPULATIONS,
    SOFT_AUTO_CONFIRM_MANIPULATIONS,
    MachineProcess,
    Manipulation,
)
from custom_components.melitta_barista.lifecycle import (
    EVENT_PROMPT_CLEARED,
    EVENT_PROMPT_RAISED,
    LifecycleDetector,
)
from custom_components.melitta_barista.protocol import MachineStatus
from custom_components.melitta_barista.sensor import MANIPULATION_LABELS


def _parse(hexstr):
    return MelittaProfile().parse_status("barista_ts", bytes.fromhex(hexstr))


def test_easy_clean_sub30_is_prompt():
    s = _parse("0011001e00000000")
    assert s.process == MachineProcess.EASY_CLEAN
    assert s.manipulation == Manipulation.EASY_CLEAN_CONFIRM


def test_easy_clean_sub31_is_no_prompt():
    assert _parse("0011001f00000000").manipulation == Manipulation.NONE


def test_wire_manipulation_wins():
    assert _parse("0011001e00040000").manipulation == Manipulation.FILL_WATER


def test_sub30_outside_easy_clean_is_no_prompt():
    assert _parse("0002001e00000000").manipulation == Manipulation.NONE


def test_short_payload_is_safe():
    assert _parse("0011").manipulation == Manipulation.NONE


def test_prompt_lists():
    assert Manipulation.EASY_CLEAN_CONFIRM in PROMPT_MANIPULATIONS
    assert Manipulation.EASY_CLEAN_CONFIRM not in SOFT_AUTO_CONFIRM_MANIPULATIONS


def test_every_manipulation_has_a_sensor_label():
    assert set(MANIPULATION_LABELS) == set(Manipulation)
    assert MANIPULATION_LABELS[Manipulation.EASY_CLEAN_CONFIRM] == "Easy Clean Confirmation"


def test_repeated_prompt_raises_and_clears_once():
    detector = LifecycleDetector()
    events = []
    for status, now in [
        (MachineStatus(process=MachineProcess.READY), 100.0),
        (MachineStatus(process=MachineProcess.EASY_CLEAN, manipulation=Manipulation.EASY_CLEAN_CONFIRM), 101.0),
        (MachineStatus(process=MachineProcess.EASY_CLEAN, manipulation=Manipulation.EASY_CLEAN_CONFIRM), 102.0),
        (MachineStatus(process=MachineProcess.EASY_CLEAN), 103.0),
    ]:
        events += detector.feed(status, now=now)
    prompt_types = [e.type for e in events if e.type in (EVENT_PROMPT_RAISED, EVENT_PROMPT_CLEARED)]
    assert prompt_types == [EVENT_PROMPT_RAISED, EVENT_PROMPT_CLEARED]
