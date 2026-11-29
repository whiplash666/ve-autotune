"""Entry point for the graphical front-end.

Used for ``python -m ve_autotune.gui_main`` during development and as
the target script for PyInstaller's windowed build
(``pyinstaller --onefile --windowed ve_autotune/gui_main.py``).

Kept separate from ``ve_autotune/__main__.py`` (the console CLI entry
point) because PyInstaller's ``--console`` and ``--windowed`` modes are
mutually exclusive per executable on Windows -- this project ships two
separate .exe files, one per mode.
"""

from ve_autotune.gui import App

if __name__ == "__main__":
    App().mainloop()
