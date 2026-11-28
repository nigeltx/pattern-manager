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
    w.updates.start()           # checks GitHub for a new version, as set in Settings or Help ▾ › Update settings
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
