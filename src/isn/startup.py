"""
Start Bluesky Data Acquisition sessions of all kinds.

Includes:

* Python script
* IPython console
* Jupyter notebook
* Bluesky queueserver
"""

# Standard Library Imports
import logging
from pathlib import Path

# Temporary hklpy2 fix, importing gi before hklpy2 and matplotlib to prevent bugs
import gi
import hklpy2

# from apsbits.core.best_effort_init import init_bec_peaks
# from apsbits.core.catalog_init import init_catalog
from apsbits.core.instrument_init import init_instrument
from apsbits.core.instrument_init import make_devices
# from apsbits.core.run_engine_init import init_RE
from apsbits.utils.baseline_setup import setup_baseline_stream

# Configuration functions
from apsbits.utils.config_loaders import load_config
from apsbits.utils.helper_functions import register_bluesky_magics
from apsbits.utils.helper_functions import running_in_queueserver
from apsbits.utils.logging_setup import configure_logging

# Utility functions
from apstools.utils.aps_data_management import dm_setup

# Core Functions
from tiled.client import from_profile

# Configuration block
# Get the path to the instrument package
# Load configuration to be used by the instrument.
instrument_path = Path(__file__).parent
iconfig_path = instrument_path / "configs" / "iconfig.yml"
iconfig = load_config(iconfig_path)



# Additional logging configuration
# only needed if using different logging setup
# from the one in the apsbits package
extra_logging_configs_path = instrument_path / "configs" / "extra_logging.yml"
configure_logging(extra_logging_configs_path=extra_logging_configs_path)

logger = logging.getLogger(__name__)
logger.info("Starting Instrument with iconfig: %s", iconfig_path)



# Load the master file config
master_file_config_path = instrument_path / "configs" / "masterFileConfig.yml"

# initialize instrument
instrument, oregistry = init_instrument("guarneri")

# Discard oregistry items loaded above.
oregistry.clear()

# Configure the session with callbacks, devices, and plans.
dm_setup(iconfig.get("DM_SETUP_FILE"))

# Command-line tools, such as %wa, %ct, ...
register_bluesky_magics()

# Bluesky initialization block
if iconfig.get("TILED_PROFILE_NAME", {}):
    profile_name = iconfig.get("TILED_PROFILE_NAME")
    tiled_client = from_profile(profile_name)



# bec, peaks = init_bec_peaks(iconfig)
# cat = init_catalog(iconfig)
# RE, sd = init_RE(iconfig, subscribers=[bec, cat])

from .utils.run_engine import RE, sd, bec, cat


#Defaulting to 0 just in case first scan is flyscan.
RE.md['scan_id'] = 0

# # # Optional Nexus callback block
# # # delete this block if not using Nexus
# if iconfig.get("NEXUS_DATA_FILES", {}).get("ENABLE", False):
#     # from .callbacks.nexus_data_file_writer import nxwriter_init
#     from mic_common.callbacks.nexus_data_file_writer import nxwriter_init

#     nxwriter = nxwriter_init(RE)

# Optional SPEC callback block
# delete this block if not using SPEC
if iconfig.get("SPEC_DATA_FILES", {}).get("ENABLE", False):
    from mic_common.callbacks.spec_data_file_writer import init_specwriter_with_RE
    from mic_common.callbacks.spec_data_file_writer import newSpecFile  # noqa: F401
    from mic_common.callbacks.spec_data_file_writer import spec_comment  # noqa: F401
    from mic_common.callbacks.spec_data_file_writer import specwriter  # noqa: F401

    init_specwriter_with_RE(RE)

# # These imports must come after the above setup.
# # Queue server block
if running_in_queueserver():
    ### To make all the standard plans available in QS, import by '*', otherwise import
    ### plan by plan.
    from apstools.plans import lineup2  # noqa: F401
    from bluesky.plans import *  # noqa: F403
else:
    # Import bluesky plans and stubs with prefixes set by common conventions.
    # The apstools plans and utils are imported by '*'.
    from apstools.utils import *  # noqa: F403
    from bluesky import plan_stubs as bps  # noqa: F401
    from bluesky import plans as bp  # noqa: F401

# Experiment specific logic, device and plan loading. # Create the devices.
make_devices(clear=False, file="config_devices.yml", device_manager=instrument)
# Assign softglue detector key map
det_keymap = iconfig.get("SOFTGLUE_OUTPUTS")
det_keymap2 = iconfig.get("SOFTGLUE2_OUTPUTS")
try:
    softglue = oregistry.find("softglue")
    softglue.det_keymap = det_keymap
    softglue2 = oregistry.find("softglue2")
    softglue2.det_keymap = det_keymap2
except:
    logger.info("Softglue keymaps not found, detector key map not generated.")


make_devices(clear=False, file="devices.yml", device_manager=instrument)
make_devices(clear=False, file="derived_devices.yml", device_manager=instrument)

# Assign shared-mount storage roots for Windows-hosted detector IOCs (e.g. Andor).
win_storage = iconfig.get("WINDOWS_STORAGE", {})
try:
    from mic_common.devices.andor_fileplugin import WindowsHDF5
    WindowsHDF5.linux_root = win_storage.get("LINUX_ROOT", "")
    WindowsHDF5.windows_root = win_storage.get("WINDOWS_ROOT", "")
except Exception:
    logger.info("WINDOWS_STORAGE not configured; WindowsHDF5 roots left unset.")


# Diffractometer utilities:
# import hklpy2 # noqa: F401
sim_psic = hklpy2.creator(
    name="sim_psic", solver="hkl_soleil", geometry="E6C",
    reals="mu eta chi phi yaw pitch".split(),
)
sim_psic.core.mode="lifting_detector_mu"
sim_psic._ophyd_labels_.discard("diffractometer") # fixes labeling issue that affects wa magic

psic = oregistry['psic']
psic.wait_for_connection()
psic.core.mode = "lifting_detector_mu"

# if host_on_aps_subnet():
#     RE(make_devices(clear=False, file="devices_aps_only.yml"))
#     RE(make_devices(clear=False, file="devices_aps_only.yml"))

# Setup baseline stream with connect=False is default
# Devices with the label 'baseline' will be added to the baseline stream.
setup_baseline_stream(sd, oregistry, connect=False)


# # Optional Nexus callback block
# # delete this block if not using Nexus
if iconfig.get("NEXUS_DATA_FILES", {}).get("ENABLE", False):
    # from .callbacks.nexus_data_file_writer import nxwriter_init
    from isn.callbacks.nexus_data_file_writer import nxwriter_init

    nxwriter = nxwriter_init(RE)
    nxwriter.savedata = oregistry['savedata']
    nxwriter.micdata_mountpath = ""



# from isn.plans.old_plans.sim_plans import *

from .plans import *

# from mic_common.utils.dm_utils import *


# ## QServer functions
# def get_save_data_path():
#     savedata = oregistry.find("savedata", allow_none=True)
#     if savedata is None:
#         return None
#     return savedata.file_system.get()


## Suspenders and preprocessors


from isn.suspenders.suspender import suspender, e_suspender
# Suspender for Front End Shutter
RE.install_suspender(suspender)
# # Suspender for End Station Shutter
# RE.install_suspender(e_suspender)
logger.info('Suspenders installed. Remove if necessary.')

from isn.utils.fast_shutter import fast_shutter_control
RE.preprocessors.append(fast_shutter_control)
logger.info('Fast Shutter enabled. Disable if necessary.')

## Mictools functionality for simple integration with data processing

from .utils.experiment_utils import load_experiment
from .utils.acquire_time import set_acquire_time
from .utils.hutch_light import light_switch
from .utils.wax import wax

# # redefining logger to fix the issues that arise when we use the DM
# logger = logging.getLogger(__name__)
# logger.setLevel(logging.DEBUG)
logging.getLogger().setLevel(logging.BSDEV)


from mictools.load_data import *
from mictools.process_data import *
from mictools.config import *
from mictools.plot_data import *
from mictools.roi_utils import Roi

logger.info('Startup done.')

logger.info('Loading last used experiment. Load new experiment if needed.')

load_experiment()