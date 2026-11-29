"""Entry point for ``python -m ve_autotune`` and for PyInstaller's
onefile build (``pyinstaller --onefile ve_autotune/__main__.py``).

Delegates to :func:`ve_autotune.cli.main_entry`, the same entry point
used by the ``ve-autotune`` console script installed via
``pyproject.toml``.
"""

from ve_autotune.cli import main_entry

if __name__ == "__main__":
    main_entry()
