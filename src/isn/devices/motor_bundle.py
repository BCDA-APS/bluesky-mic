"""Custom motor bundle module.

``ophyd.MotorBundle`` is a plain ``Device`` subclass: its motors are Components
defined at *class* level, so every instance of a class has the same motors.
To get bundles with a different number of motors, either write one subclass per
layout or use :func:`make_motor_bundle`, which builds the class on the fly.

Example ``devices.yml`` entry::

    isn.devices.my_motor_bundle.make_motor_bundle:
    - name: xz_motor
      prefix: 19idBLUE
      motors: {x: m1, z: m3}   # attr -> PV suffix; a list [m1, m3] also works
      labels: ["motors"]
"""

from ophyd import Component as Cpt
from ophyd import EpicsMotor
from ophyd import MotorBundle
from ophyd.device import create_device_from_components


class MyMotorBundle(MotorBundle):
    """Base class for ISN motor bundles (motors are added by the factory)."""


def make_motor_bundle(name, prefix, motors, labels=None, **kwargs):
    """Create a MotorBundle instance with an arbitrary set of EpicsMotors.

    Parameters
    ----------
    name : str
        Device name (also used to name the generated class).
    prefix : str
        PV prefix shared by all motors, e.g. ``"19idBLUE"``.
    motors : dict or list
        ``{attr: suffix}`` mapping (e.g. ``{"x": "m1", "z": "m3"}``) or a list of
        suffixes (``["m1", "m3"]``), in which case the attribute name equals the
        suffix. Each motor PV is ``f"{prefix}:{suffix}"``.
    labels : list, optional
        ophyd labels for the device.
    **kwargs
        Passed through to the device constructor.
    """
    if isinstance(motors, dict):
        mapping = dict(motors)
    else:
        mapping = {str(m): str(m) for m in motors}
    if not mapping:
        raise ValueError("make_motor_bundle requires at least one motor")
    for attr, suffix in mapping.items():
        if not str(attr).isidentifier() or suffix is None:
            raise ValueError(
                f"{name}: invalid motor entry {attr!r}: {suffix!r}. Expected "
                "'attr: suffix' with a Python identifier as attr (in YAML, put a "
                "space after the colon, e.g. {x: m1, y: m3})."
            )

    components = {
        attr: Cpt(EpicsMotor, f":{str(suffix).lstrip(':')}")
        for attr, suffix in mapping.items()
    }
    cls = create_device_from_components(
        f"MotorBundle_{name}",
        docstring=f"Motor bundle '{name}' ({', '.join(mapping)})",
        base_class=MyMotorBundle,
        **components,
    )
    return cls(prefix, name=name, labels=labels, **kwargs)
