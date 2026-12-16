from apsbits.core.instrument_init import oregistry
from apstools.devices import CamMixin_V34
from ophyd import ADComponent
from ophyd import Component
from ophyd import EpicsSignal
from ophyd import EpicsSignalWithRBV
from ophyd import Kind
from ophyd.areadetector import Xspress3DetectorCam
from ophyd.areadetector.plugins import HDF5Plugin
from ophyd.areadetector.plugins import ROIPlugin
from ophyd.areadetector.plugins import StatsPlugin
from ophyd.areadetector.plugins import PluginBase

from ..utils.run_engine import RE


class VortexDetectorCam(CamMixin_V34, Xspress3DetectorCam):
    trigger_mode = Component(EpicsSignalWithRBV, "TriggerMode", kind="config")
    erase_on_start = Component(EpicsSignal, "EraseOnStart", string=True, kind="config")
    soft_trigger = ADComponent(EpicsSignal, "SoftTrigger")

    # Removed
    offset = None
    num_exposures = None
    acquire_period = None


class MicHDF5(HDF5Plugin):
    def __init__(self, *args, **kwargs):
        """Initialize MicHDF5."""
        super().__init__(*args, **kwargs)

    def stage(self):
        savedata = oregistry["savedata"]

        file_path = savedata.generate_det_path(self.parent.name.upper())
        base_name = savedata.base_name.get()
        # scan_number = savedata.next_scan_number.get()
        try:
            scan_number = RE.md['scan_id']+1
        except:
            scan_number = 1
        file_name = base_name + f"{scan_number:04d}"

        # self.capture.put(0)
        self.file_template.put("%s%s_%3.5d.h5")
        self.file_path.put(file_path)
        self.file_name.put(file_name)
        self.auto_increment.put(1)
        self.file_number.put(1)
        self.file_write_mode.put(2)

        super().stage()

    def unstage(self):
        self.capture.put(0)
        super().unstage()

class MicStatsPlugin(StatsPlugin):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.total.kind = 'hinted'

    _default_read_attrs = ('total',)


class MicROIPlugin(ROIPlugin):
    """ROIPlugin that records its X/Y start (MinX/MinY) and size (SizeX/SizeY) on every read.

    Read (not configuration) signals are used because the NeXus writer only stores event
    stream data, not descriptor configuration.
    """

    _default_read_attrs = ('min_xyz', 'size')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only X and Y are relevant for 2-D camera images; drop Z from the readings.
        # (Setting dotted names in _default_read_attrs is unreliable in ophyd, hence kinds here.)
        self.min_xyz.min_z.kind = Kind.omitted
        self.size.z.kind = Kind.omitted


class MicCodecPlugin(PluginBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.codec_kind = 'config'

    def stage(self):
        super().stage()

    
