"""UI-independent repository selection API."""

from reposcrape.selection.filters import filter_files
from reposcrape.selection.index import build_index
from reposcrape.selection.manager import SelectionManager
from reposcrape.selection.models import FileMetadata, SelectionStats

__all__ = ["FileMetadata", "SelectionManager", "SelectionStats", "build_index", "filter_files"]
