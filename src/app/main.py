"""程序入口：初始化日志、主题与主窗口。

两种启动方式均可：
    python src/app/main.py
    cd src && python -m app.main
"""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


def _bootstrap_path() -> None:
    """支持直接以脚本方式运行 src/app/main.py（相对导入需要包根在 sys.path）。"""
    src_dir = Path(__file__).resolve().parents[1]
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))


_bootstrap_path()

from PySide6.QtGui import QColor, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import __version__, net  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402


def _setup_logging() -> None:
    log_path = net.app_dir() / "app.log"
    handler = RotatingFileHandler(
        log_path, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    logging.getLogger("app").info("启动豆瓣热映 v%s", __version__)

    def _hook(exc_type, exc, tb) -> None:
        logging.getLogger("app").critical(
            "未捕获异常", exc_info=(exc_type, exc, tb)
        )

    sys.excepthook = _hook


def _apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#15171b"))
    palette.setColor(QPalette.WindowText, QColor("#e8eaed"))
    palette.setColor(QPalette.Base, QColor("#1c1f24"))
    palette.setColor(QPalette.AlternateBase, QColor("#23262b"))
    palette.setColor(QPalette.Text, QColor("#e8eaed"))
    palette.setColor(QPalette.Button, QColor("#23262b"))
    palette.setColor(QPalette.ButtonText, QColor("#e8eaed"))
    palette.setColor(QPalette.Highlight, QColor("#4a90d9"))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ToolTipBase, QColor("#23262b"))
    palette.setColor(QPalette.ToolTipText, QColor("#e8eaed"))
    palette.setColor(QPalette.PlaceholderText, QColor("#7f858d"))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b7178"))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b7178"))
    app.setPalette(palette)


def main() -> int:
    _setup_logging()
    app = QApplication(sys.argv)
    app.setApplicationName("DoubanMovie")
    app.setOrganizationName("DoubanTools")
    app.setApplicationVersion(__version__)
    _apply_theme(app)

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
