"""IG-OSINT-ENGINE - Modular Instagram OSINT intelligence engine."""

__version__ = "1.3.0"

from .harvester import HarvestError, InstagramHarvester
from .analyzer import GraphAnalyzer, TemporalProfiler
from .media_handler import EXIFExtractor, MediaDownloader
from .monitor import ChangeDetector
from .recon import run_full_recon
from .guardian import SessionGuardian
from .shell import InteractiveShell

__all__ = [
    "HarvestError", "InstagramHarvester",
    "GraphAnalyzer", "TemporalProfiler",
    "MediaDownloader", "EXIFExtractor",
    "ChangeDetector", "run_full_recon",
    "SessionGuardian", "InteractiveShell",
]
