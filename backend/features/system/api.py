"""Public door of system: the only module other code imports from features.system.

System is the app's housekeeping: the user manual copied next to the projects, the pipeline
index a project keeps of its files, and the uninstall cleanup run from the installer.
"""

from __future__ import annotations

from features.system.manual import ensure_manual_in_flux_root, ensure_manual_in_root
from features.system.pipeline_index import load as load_pipeline_index
from features.system.uninstall import run_cleanup_cli

__all__ = ["ensure_manual_in_flux_root", "ensure_manual_in_root", "load_pipeline_index", "run_cleanup_cli"]
