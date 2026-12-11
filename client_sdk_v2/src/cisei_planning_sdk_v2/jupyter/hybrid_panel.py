"""Compatibility alias; panel implementation lives in jupyter.panels.hybrid."""
import sys
from .panels import hybrid as _implementation
sys.modules[__name__] = _implementation
