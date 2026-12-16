"""
8-channel counter (synApps ``scaler`` record) for 19-ID.

PV layout assumed (standard synApps scaler + ``scaler8_calcs.db``)::

    {prefix}.CNT        Count / Done            (1 = counting, 0 = done)
    {prefix}.CONT       OneShot / AutoCount
    {prefix}.TP         Preset count time (s)
    {prefix}.T          Elapsed time (s)
    {prefix}.FREQ       Time-base clock frequency (Hz)
    {prefix}.TP1        Auto-count time (s)
    {prefix}.DLY1       Auto-count delay (s)
    {prefix}.RATE       Auto-count display rate (Hz)
    {prefix}.S{n}       Counts of channel n
    {prefix}.NM{n}      Name of channel n
    {prefix}.PR{n}      Preset counts of channel n
    {prefix}.G{n}       Gate control of channel n (N / Y)
    {prefix}_calc{n}    userCalc result for channel n  (.VAL, .CALC expression)
    {prefix}_calcEnable Enable/disable the userCalcs

YAML example (``configs/devices.yml``)::

    isn.devices.counter.Counter:
    - name: counter
      prefix: "19idXXX:scaler1"
      labels: ["detector"]
"""

import logging

from ophyd import Component as Cpt
from ophyd import Device
from ophyd import EpicsSignal
from ophyd import EpicsSignalRO
from ophyd import FormattedComponent as FCpt
from ophyd import Kind

logger = logging.getLogger(__name__)

NUM_CHANNELS = 8
ONE_SHOT = "OneShot"
AUTO_COUNT = "AutoCount"


class CounterChannel(Device):
    """One scaler channel: raw counts, calc result, name, preset and gate."""

    counts = FCpt(EpicsSignalRO, "{prefix}.S{_ch}", kind=Kind.normal)
    calc = FCpt(EpicsSignalRO, "{prefix}_calc{_ch}.VAL", kind=Kind.hinted)
    calc_expr = FCpt(EpicsSignal, "{prefix}_calc{_ch}.CALC", string=True, kind=Kind.config)
    chname = FCpt(EpicsSignal, "{prefix}.NM{_ch}", string=True, kind=Kind.config)
    preset = FCpt(EpicsSignal, "{prefix}.PR{_ch}", kind=Kind.config)
    gate = FCpt(EpicsSignal, "{prefix}.G{_ch}", string=True, kind=Kind.config)

    def __init__(self, prefix, *, ch, **kwargs):
        self._ch = int(ch)
        super().__init__(prefix, **kwargs)


def _ch(n):
    # Channel components share the parent prefix; FCpt adds ".S{n}" etc.
    return Cpt(CounterChannel, "", ch=n)


class Counter(Device):
    """
    Standard 8-channel EPICS scaler.

    * ``trigger()`` performs a single OneShot count of ``preset_time`` seconds and
      returns a Status that finishes when the scaler reports Done.
    * ``stage()`` forces OneShot mode (and an optional preset time, see
      :meth:`set_scan_count_time`); ``unstage()`` restores the previous mode/time,
      so a scaler that was in AutoCount returns to AutoCount after the scan.
    """

    # --- Acquisition control -------------------------------------------------
    count = Cpt(EpicsSignal, ".CNT", kind=Kind.omitted, put_complete=True)
    count_mode = Cpt(EpicsSignal, ".CONT", string=True, kind=Kind.config)
    preset_time = Cpt(EpicsSignal, ".TP", kind=Kind.config)
    elapsed_time = Cpt(EpicsSignalRO, ".T", kind=Kind.normal)
    freq = Cpt(EpicsSignal, ".FREQ", kind=Kind.config)

    # --- AutoCount parameters ------------------------------------------------
    auto_count_time = Cpt(EpicsSignal, ".TP1", kind=Kind.config)
    auto_count_delay = Cpt(EpicsSignal, ".DLY1", kind=Kind.config)
    display_rate = Cpt(EpicsSignal, ".RATE", kind=Kind.omitted)

    calc_enable = Cpt(EpicsSignal, "_calcEnable", string=True, kind=Kind.config)

    # --- Channels ------------------------------------------------------------
    ch1 = _ch(1)
    ch2 = _ch(2)
    ch3 = _ch(3)
    ch4 = _ch(4)
    ch5 = _ch(5)
    ch6 = _ch(6)
    ch7 = _ch(7)
    ch8 = _ch(8)

    # Extra time allowed beyond preset_time before trigger() is declared failed.
    trigger_timeout_margin = 5.0

    def __init__(self, prefix, *args, **kwargs):
        super().__init__(prefix, *args, **kwargs)
        self.stage_sigs["count_mode"] = ONE_SHOT
        self.plot_channels([2])

    # ------------------------------------------------------------------------
    @property
    def channels(self):
        """List of the 8 channel sub-devices, in order."""
        return [getattr(self, f"ch{n}") for n in range(1, NUM_CHANNELS + 1)]

    # --- Mode helpers (plan stubs: use with ``yield from``) -----------------
    def one_shot(self):
        """Plan stub: switch to OneShot mode."""
        yield from self._mv(self.count_mode, ONE_SHOT)

    def auto_count(self):
        """Plan stub: switch to AutoCount mode (background counting)."""
        yield from self._mv(self.count_mode, AUTO_COUNT)

    def set_count_time(self, seconds):
        """Plan stub: set the OneShot preset count time (seconds)."""
        yield from self._mv(self.preset_time, float(seconds))

    @staticmethod
    def _mv(signal, value):
        from bluesky.plan_stubs import mv

        yield from mv(signal, value)

    def set_scan_count_time(self, seconds=None):
        """
        Make ``stage()`` apply ``seconds`` as preset time (restored on unstage).

        Pass ``None`` to stop overriding the preset time during staging.
        """
        if seconds is None:
            self.stage_sigs.pop("preset_time", None)
        else:
            self.stage_sigs["preset_time"] = float(seconds)

    def match_names(self):
        """Rename each channel's data keys after its EPICS ``NMn`` field."""
        for chan in self.channels:
            label = chan.chname.get().strip()
            if label:
                chan.counts.name = label
                chan.calc.name = f"{label}_calc"

    def plot_channels(self, channels):
        """
        Choose which channels' calc (normalized) results are live-plotted.

        The ``calc`` signal of channels in ``channels`` (1-based integers, e.g.
        ``[1, 3]``) is marked ``hinted`` (plotted by BestEffortCallback); all
        other calcs, and all raw counts, are ``normal``: recorded, not plotted.
        """
        if isinstance(channels, int):
            channels = [channels]
        selected = {int(n) for n in channels}
        invalid = sorted(n for n in selected if not 1 <= n <= NUM_CHANNELS)
        if invalid:
            raise ValueError(
                f"Invalid channel(s) {invalid}; valid range is 1-{NUM_CHANNELS}."
            )

        for n, chan in enumerate(self.channels, start=1):
            chan.calc.kind = Kind.hinted if n in selected else Kind.normal
            chan.counts.kind = Kind.normal

    # --- Bluesky interface ---------------------------------------------------
    def stage(self):
        """
        Stop any ongoing count, apply stage_sigs, and force OneShot mode.

        OneShot is enforced explicitly (not only via ``stage_sigs``) so it holds
        even if someone edits/removes ``stage_sigs["count_mode"]``.  The
        ``stage_sigs`` entry is still what lets ``unstage()`` restore AutoCount.
        """
        # A running AutoCount cycle would otherwise race the first trigger.
        if self.count.get() != 0:
            self.count.put(0, use_complete=False)

        # Re-add the entry if it was removed, so the prior mode is recorded
        # (and restored on unstage) before we change it.
        self.stage_sigs.setdefault("count_mode", ONE_SHOT)
        staged = super().stage()

        if self.count_mode.get(as_string=True) != ONE_SHOT:
            self.count_mode.set(ONE_SHOT).wait(timeout=5)
        return staged

    def trigger(self):
        """Start a OneShot count; Status completes when CNT returns to Done."""
        if self.count_mode.get(as_string=True) != ONE_SHOT:
            logger.warning(
                "%s triggered while in %s mode; the scaler will interrupt the "
                "auto-count and do one preset count. Stage the device first.",
                self.name,
                self.count_mode.get(as_string=True),
            )

        timeout = float(self.preset_time.get()) + self.trigger_timeout_margin
        # put_complete=True on .CNT: the CA put callback fires when the record
        # finishes counting and has posted the final S1..S8 values.
        status = self.count.set(1, timeout=timeout)
        return status

    def unstage(self):
        """Stop counting and restore the pre-stage mode / preset time."""
        try:
            if self.count.get() != 0:
                self.count.put(0, use_complete=False)
        except Exception as exc:  # never block restoring stage_sigs
            logger.warning("%s: could not stop count on unstage: %s", self.name, exc)
        return super().unstage()

    def stop(self, *, success=False):
        """Abort an ongoing count (called by the RunEngine on abort/stop)."""
        self.count.put(0, use_complete=False)
        super().stop(success=success)


__all__ = ["Counter", "CounterChannel"]
