"""Appearance options for the NetDeploy Console workspace."""

from dataclasses import dataclass

from PySide6.QtGui import QColor


@dataclass(frozen=True)
class Appearance:
    names: tuple[str, str]
    paper: str
    surface: str
    ink: str
    accent: str
    header: str
    terminal: str
    order: tuple[str, ...] = ("summary", "console", "workflow", "output")
    rail_width: int = 258
    rail_right: bool = False
    compact: bool = False
    radius: int = 8
    dark: bool = False
    inventory_first: bool = False
    checks_first: bool = False
    light_log: bool = False


APPEARANCES = {
    "rack": Appearance(
        ("Tủ rack", "Rack"), "#eff3f0", "#ffffff", "#142e32", "#1d635a", "#12373b", "#0e2c30",
    ),
    "deploy": Appearance(
        ("Triển khai", "Deployment"), "#eaf1fb", "#ffffff", "#172c47", "#245aa5", "#18365d", "#11213c",
        order=("summary", "workflow", "console", "output"), rail_width=262, radius=5,
    ),
    "console": Appearance(
        ("Console", "Console"), "#141c2a", "#202d40", "#eef5ff", "#8ebdf4", "#172335", "#0c1420",
        order=("console", "output", "summary", "workflow"), rail_width=244,
        rail_right=True, compact=True, radius=3, dark=True,
    ),
    "bench": Appearance(
        ("Lắp ráp", "Workbench"), "#f6f0e4", "#fffdf8", "#382a19", "#8a4e14", "#573d23", "#33291d",
        order=("console", "summary", "workflow", "output"), rail_width=240, radius=12,
    ),
    "review": Appearance(
        ("Nghiệm thu", "Handover"), "#f3edf8", "#fffafe", "#302145", "#69418f", "#432c60", "#251638",
        order=("summary", "workflow", "output", "console"), rail_width=262,
        rail_right=True, radius=7, checks_first=True,
    ),
    "compact": Appearance(
        ("Gọn", "Compact"), "#eceef0", "#fcfcfd", "#24292e", "#344b64", "#29333e", "#1d252c",
        rail_width=232, compact=True, radius=3,
    ),
    "inventory": Appearance(
        ("Inventory", "Inventory"), "#e7f3f7", "#fcfeff", "#123343", "#116078", "#174e64", "#123846",
        rail_width=274, inventory_first=True,
    ),
    "identity": Appearance(
        ("Kiểm tra thiết bị", "Device check"), "#eef1e5", "#fdfef7", "#26311e", "#4a6325", "#334626", "#232e21",
        order=("summary", "console", "output", "workflow"), rail_right=True, radius=6,
    ),
    "daylight": Appearance(
        ("Ánh sáng", "Daylight"), "#f5f7fa", "#ffffff", "#10233c", "#233e72", "#2c466e", "#edf3fb",
        order=("summary", "output", "console", "workflow"), light_log=True,
    ),
    "incident": Appearance(
        ("Xử lý lỗi", "Troubleshooting"), "#261c27", "#352839", "#f8eef8", "#f2aecc", "#382740", "#201723",
        order=("output", "console", "summary", "workflow"), rail_width=240, compact=True, radius=4, dark=True,
    ),
    "recovery": Appearance(
        ("Khôi phục", "Recovery"), "#222634", "#303646", "#f8f1e2", "#f3cb7d", "#2a3143", "#161a24",
        order=("console", "workflow", "summary", "output"), rail_width=244, rail_right=True,
        compact=True, radius=5, dark=True, checks_first=True,
    ),
}


def blend(background: str, foreground: str, weight: float) -> str:
    start, end = QColor(background), QColor(foreground)
    channels = [
        round(a + (b - a) * weight)
        for a, b in zip(start.getRgb()[:3], end.getRgb()[:3])
    ]
    return QColor(*channels).name()


def colors(appearance: Appearance) -> dict[str, str]:
    paper, surface, ink = appearance.paper, appearance.surface, appearance.ink
    accent, header, terminal = appearance.accent, appearance.header, appearance.terminal
    white = "#ffffff"
    quiet = blend(surface, ink, 0.76)
    border = blend(surface, ink, 0.25)
    selected = blend(surface, accent, 0.16)
    log_ink = ink if appearance.light_log else white
    accent_shade = header if appearance.light_log else terminal
    return {
        "PAPER": paper, "SURFACE": surface, "INK": ink, "ACCENT": accent,
        "HEADER": header, "TERMINAL": terminal, "ON_HEADER": white,
        "HEADER_LABEL": blend(header, white, 0.80),
        "HEADER_EDGE": blend(header, white, 0.35),
        "HEADER_HOVER": blend(header, white, 0.18),
        "PANEL_BORDER": blend(surface, ink, 0.19), "FIELD_BORDER": border,
        "QUIET": quiet, "SOFT": blend(surface, ink, 0.08), "SELECTED": selected,
        "HOVER": blend(surface, accent, 0.09),
        "SUMMARY": blend(paper, accent, 0.10),
        "ON_ACCENT": appearance.terminal if appearance.dark else white,
        "ACCENT_HOVER": blend(accent, accent_shade, 0.15 if appearance.dark else 0.25),
        "ACCENT_PRESSED": blend(accent, accent_shade, 0.20 if appearance.dark else 0.36),
        "LOG_TEXT": blend(terminal, log_ink, 0.91), "LOG_MUTED": blend(terminal, log_ink, 0.72),
        "LOG_BORDER": blend(terminal, log_ink, 0.30), "SCROLL": blend(surface, ink, 0.46),
        "FOCUS": "#f6b767" if appearance.dark else "#a35117",
        "CAUTION": "#f6b767" if appearance.dark else "#79421a",
        "CHECKED": "#aee2ce" if appearance.dark else "#21564a",
        "CHECKED_BG": "#25443f" if appearance.dark else "#d8eee3",
        "LOCKED": "#ffddb2" if appearance.dark else "#744214",
        "LOCKED_BG": "#543f2c" if appearance.dark else "#f6e6d2",
        "WARNING": "#f6b767" if appearance.dark else "#a35117",
        "DETECTED": "#86d6ba" if appearance.dark else "#23756c",
        "RADIUS": str(appearance.radius),
        "BUTTON_Y": "4" if appearance.compact else "6",
        "ITEM_Y": "5" if appearance.compact else "8",
    }
