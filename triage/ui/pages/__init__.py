from .battery import BatteryPage
from .checkup import CheckupPage
from .cpu import CpuPage
from .findings import FindingsPage
from .gpu import GpuPage
from .history import HistoryPage
from .logs import LogsPage
from .memory import MemoryPage
from .network import NetworkPage
from .overview import Overview
from .processes import ProcessPage
from .report import ReportPage
from .settings import SettingsPage
from .storage import StoragePage
from .tests import TestsPage

PAGES = (
    CheckupPage, Overview,
    CpuPage, MemoryPage, GpuPage, StoragePage, BatteryPage, NetworkPage, ProcessPage,
    FindingsPage, TestsPage, LogsPage, HistoryPage,
    ReportPage, SettingsPage,
)
