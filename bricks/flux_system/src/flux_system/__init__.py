"""flux_system: the app's housekeeping (disk usage from the pipeline index, the manuals, the uninstall cleanup).

Public names are re-exported here; the layers below are the brick's own business.
"""

from flux_system.core.pipeline_index import INDEX_NAME, FileRow, IndexData, parse_index
from flux_system.core.ports import DccDriver, DccTools, ExePathOf, HoudiniDriver, OptionalDir, ProjectsDir, ShelfTools
from flux_system.infrastructure.index_files import PipelineIndexes
from flux_system.services.disk_usage import DiskUsage
from flux_system.services.flows_manual import FlowsManual
from flux_system.services.manual_shelf import FLOWS_FILENAME, MANUAL_FILENAME, ManualShelf, ensure_manual
from flux_system.services.uninstaller import Uninstaller

__all__ = [
    "FLOWS_FILENAME",
    "INDEX_NAME",
    "MANUAL_FILENAME",
    "DccDriver",
    "DccTools",
    "DiskUsage",
    "ExePathOf",
    "FileRow",
    "FlowsManual",
    "HoudiniDriver",
    "IndexData",
    "ManualShelf",
    "OptionalDir",
    "PipelineIndexes",
    "ProjectsDir",
    "ShelfTools",
    "Uninstaller",
    "ensure_manual",
    "parse_index",
]
