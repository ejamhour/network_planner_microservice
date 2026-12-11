"""Compatibility alias; panel implementation lives in jupyter.panels.cell."""
import sys
from .panels import cell as _implementation
sys.modules[__name__] = _implementation
