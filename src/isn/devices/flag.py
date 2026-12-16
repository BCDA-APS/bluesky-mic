import functools
import operator

from bluesky.plan_stubs import mv
from .mic_ad_mixins import MicHDF5
from ophyd import EpicsMotor
from ophyd import FormattedComponent
from ophyd.areadetector import CamBase
from ophyd.areadetector import DetectorBase
from ophyd.areadetector import TIFFPlugin
from ophyd.areadetector import TransformPlugin
from ophyd.status import SubscriptionStatus

from isn.devices.mic_ad_mixins import MicROIPlugin
from isn.devices.mic_ad_mixins import MicStatsPlugin


class Flag(DetectorBase):

    _default_read_attrs = ('stats1', 'roi1', 'roi2', 'roi3', 'roi4')
    _default_configuration_attrs = ('motor', )

    # Stats plugins whose ArrayCounter trigger() waits on (only those in read_attrs).
    _stats_attrs = ('stats1', 'stats2', 'stats3', 'stats4')
    # Seconds added to AcquireTime for the trigger status timeout.
    _trigger_timeout_margin = 10.0
    # Seconds added to AcquireTime to set AcquirePeriod at stage. With AcquirePeriod equal to
    # AcquireTime, flag_c / flag_dcm Stats readings jumped between two levels.
    # Adjustable per device, e.g. flag_c.acquire_period_margin = 0.1
    acquire_period_margin = 0.1

    motor = FormattedComponent(EpicsMotor, "{motor_prefix}", labels=["baseline", "motor",])
    cam = FormattedComponent(CamBase, "{flag_prefix}" + "cam1:")
    hdf1 = FormattedComponent(MicHDF5, "{flag_prefix}" + "HDF1:")
    tiff1 = FormattedComponent(TIFFPlugin, "{flag_prefix}" + "TIFF1:")

    roi1 = FormattedComponent(MicROIPlugin, "{flag_prefix}" + "ROI1:")
    roi2 = FormattedComponent(MicROIPlugin, "{flag_prefix}" + "ROI2:")
    roi3 = FormattedComponent(MicROIPlugin, "{flag_prefix}" + "ROI3:")
    roi4 = FormattedComponent(MicROIPlugin, "{flag_prefix}" + "ROI4:")

    stats1 = FormattedComponent(MicStatsPlugin, "{flag_prefix}" + "Stats1:")
    stats2 = FormattedComponent(MicStatsPlugin, "{flag_prefix}" + "Stats2:")
    stats3 = FormattedComponent(MicStatsPlugin, "{flag_prefix}" + "Stats3:")
    stats4 = FormattedComponent(MicStatsPlugin, "{flag_prefix}" + "Stats4:")

    trans1 = FormattedComponent(TransformPlugin, "{flag_prefix}" + "Trans1:")

    def __init__(
        self, flag_prefix, motor_prefix, in_position, out_position, *args, **kwargs
    ):
        self.flag_prefix = flag_prefix
        self.motor_prefix = motor_prefix
        self._in_position = in_position
        self._out_position = out_position
        # Optional extra delay (s) after the frame is processed before trigger() reports done.
        self.settle_time = 0.0
        super().__init__(*args, **kwargs)
        self.cam.stage_sigs["acquire"] = 0
        self.cam.stage_sigs["image_mode"] = 0
        self.cam.stage_sigs["num_images"] = 1

    def on(self):
        self.cam.acquire.put(1)

    def off(self):
        self.cam.acquire.put(0)

    def move_in(self):
        yield from mv(self.motor, self._in_position)

    def move_out(self):
        yield from mv(self.motor, self._out_position)

    def set_in_position(self, new_in_position=None):
        if not new_in_position:
            new_in_position = self.motor.user_readback.get()
        self._in_position = new_in_position

    def set_out_position(self, new_out_position=None):
        if not new_out_position:
            new_out_position = self.motor.user_readback.get()
        self._out_position = new_out_position

    def save_tiff_images_on(self):
        self.tiff1.stage_sigs["enable"] = 1
        self.tiff1.stage_sigs["auto_save"] = 1

    def save_tiff_images_off(self):
        self.tiff1.stage_sigs["enable"] = 0
        self.tiff1.stage_sigs["auto_save"] = 0

    def save_images_on(self):
        self.hdf1.stage_sigs["enable"] = 1
        self.hdf1.stage_sigs["auto_save"] = 1
        self.hdf1.stage_sigs["capture"] = 1

    def save_images_off(self):
            self.hdf1.stage_sigs["enable"] = 0
            self.hdf1.stage_sigs["auto_save"] = 0

    def stage(self):
        # AcquirePeriod must be longer than AcquireTime; when they are equal the Stats values
        # jump between two levels. Computed here (not in __init__) so it follows the
        # AcquireTime set at the moment of staging. The original period is restored on unstage.
        self.cam.stage_sigs["acquire_period"] = (
            self.cam.acquire_time.get() + self.acquire_period_margin
        )
        # self.cam.acquire.put(0)     # stop any running acquisition before stage_sigs are applied
        return super().stage()      # applies stage_sigs, saves originals for restore on unstage

    def trigger(self):
        """Acquire one frame and finish only after the Stats plugins have processed it.

        The status finishes when both conditions hold:

        * the camera reports a non-Idle -> Idle transition (driver finished), and
        * every Stats plugin in ``read_attrs`` has incremented its ArrayCounter, i.e. it
          has processed the new frame. Plugins run asynchronously after the driver goes
          Idle, so without this check the readings can come from the previous frame.

        ``self.settle_time`` (seconds, default 0) adds an optional extra delay before the
        status reports done. If a Stats plugin has callbacks disabled, its counter never
        increments and the status fails with a timeout instead of returning stale data.
        """
        def detector_idle(value, old_value, **kwargs):
            # DetectorState_RBV: 0 = Idle — wait for a non-Idle → Idle transition
            return old_value != 0 and value == 0

        timeout = self.cam.acquire_time.get() + self._trigger_timeout_margin
        status_kwargs = dict(timeout=timeout, settle_time=self.settle_time)

        # Build every status BEFORE pressing Acquire so no transition can be missed.
        statuses = [
            SubscriptionStatus(
                self.cam.detector_state, detector_idle, run=False, **status_kwargs
            )
        ]
        for attr in self._stats_attrs:
            if attr not in self.read_attrs:
                continue
            counter = getattr(self, attr).array_counter
            target = counter.get() + 1

            def frame_processed(value, target=target, **kwargs):
                return value >= target

            statuses.append(
                SubscriptionStatus(counter, frame_processed, run=True, **status_kwargs)
            )

        self.cam.acquire.put(1)
        return functools.reduce(operator.and_, statuses)
