"""Public door of publisher: the only module other code imports from features.publisher.

The publisher copies a work file into the flat publish layout (LAST + vNNN), writes its note in
modif_logs.json, and conforms textures to mipped .tx files. The DCC plugins, the actions and the
Flows nodes all publish through these functions; they move behind a rewritten brick at step 7.
"""

from __future__ import annotations

from features.publisher.publish_core import copy_publish, finalize_publish, publish_file
from features.publisher.publish_note import file_log, publish_notes
from features.publisher.texture_conform import (
    DEFAULT_COLOR_IN,
    DEFAULT_COLOR_OUT,
    conform_set,
    expand_inputs,
    is_texture_source,
)

__all__ = [
    "DEFAULT_COLOR_IN",
    "DEFAULT_COLOR_OUT",
    "conform_set",
    "copy_publish",
    "expand_inputs",
    "file_log",
    "finalize_publish",
    "is_texture_source",
    "publish_file",
    "publish_notes",
]
