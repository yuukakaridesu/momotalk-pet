# -*- coding: utf-8 -*-
"""Bridge to the persona prompt, which lives at core/persona.py.

The prompt builder sits at `core/persona.py` (one level above this package)
because tools/s3/*.py import it directly by path. This module exposes it under
the package namespace so M1 code has one obvious entry point, and so a future
move of the prompt file only has to change one import.

ASCII-only source.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE = os.path.dirname(_HERE)
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)

from persona import (  # noqa: E402
    EMOTIONS, MOTIONS, GAZES, OUTPUT_SCHEMA, REGISTER_FRAGMENTS,
    build_system_prompt,
)


def system_prompt(extra_note=None):
    """The L0 persona system prompt."""
    return build_system_prompt(extra_note) if extra_note else build_system_prompt()


__all__ = ["system_prompt", "EMOTIONS", "MOTIONS", "GAZES",
           "OUTPUT_SCHEMA", "REGISTER_FRAGMENTS"]
