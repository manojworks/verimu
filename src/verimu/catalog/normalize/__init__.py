"""Normalization and comparison keys (design §6, steps 1 to 5).

The comparison key is used only for matching and is never shown as a value (FR-20).
"""

from verimu.catalog.normalize.keys import KEY_VERSION, comparison_key, similarity, variant_distance
from verimu.catalog.normalize.script import Script, detect_script

__all__ = [
    "KEY_VERSION", "Script", "comparison_key", "detect_script", "similarity", "variant_distance",
]
