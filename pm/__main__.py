"""Start the app: python -m pm"""
import logging
import sys


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":     # the clean-PC check run by the release workflow
        from pm.selftest import run
        return run(sys.argv[2])
    from pm import APP_NAME, __version__
    from pm.logs import install_excepthook, setup
    setup()
    logging.getLogger("pm").info("Starting %s %s", APP_NAME, __version__)
    install_excepthook()
    from PySide6.QtWidgets import QApplication
    from pm.settings import Settings
    from pm.ui.main_window import MainWindow
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    import os
    from PySide6.QtGui import QIcon
    from pm.selftest import data_file
    icon = os.path.join(os.path.dirname(os.path.dirname(data_file("PC01.pmset"))), "icon.png")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    w = MainWindow(Settings.load())
    w.show()
    import os
    from PySide6.QtWidgets import QMessageBox
    from pm.settings import app_dir
    moved = os.path.join(os.path.dirname(app_dir()), "StudioManager", "Patterns", "library.db")
    if os.path.exists(moved):             # 0.3.6: Studio Manager 0.5 has its own copy of this library
        QMessageBox.information(w, "Pattern Manager", "Patterns has moved into Studio Manager (its PATTERNS section)."
                                "\n\nThis Pattern Manager still works, as a fallback, on the same Drive library — but "
                                "ratings, tags and notes you set here aren't seen in Studio Manager, or the other way "
                                "round.")
    w.updates.start()           # checks GitHub for a new version, as set in Settings or Help ▾ › Update settings
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
