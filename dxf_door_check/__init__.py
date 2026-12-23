"""DXF door-opening expansion switch conflict checker."""

__version__ = "0.1.0"

from .core import DoorCheckError, run_check
from .demo import generate_demo_dxf

__all__ = ["DoorCheckError", "run_check", "generate_demo_dxf", "__version__"]
