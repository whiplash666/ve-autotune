@echo off
REM Buduje ve_autotune.exe pod Windows za pomoca PyInstaller.
REM Uruchom ten plik z poziomu glownego folderu projektu (tam, gdzie jest ten .bat).
REM Wymaga zainstalowanego Pythona 3.11+ z https://www.python.org/downloads/
REM   (przy instalacji zaznacz "Add python.exe to PATH").

setlocal

where py >nul 2>nul
if %errorlevel%==0 (
    set PY=py -3
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set PY=python
    ) else (
        echo [BLAD] Nie znaleziono Pythona. Zainstaluj Python 3.11+ z https://www.python.org/downloads/
        echo         i zaznacz "Add python.exe to PATH" podczas instalacji, a potem uruchom ten plik ponownie.
        pause
        exit /b 1
    )
)

echo [1/4] Tworze srodowisko wirtualne (.venv)...
%PY% -m venv .venv
if errorlevel 1 goto :error

echo [2/4] Instaluje zaleznosci projektu + PyInstaller...
.venv\Scripts\python.exe -m pip install --upgrade pip >nul
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :error

echo [3/4] Buduje ve_autotune.exe (to moze potrwac minute lub dwie)...
.venv\Scripts\pyinstaller.exe --onefile --console --name ve_autotune ve_autotune\__main__.py
if errorlevel 1 goto :error

echo [4/4] Buduje ve_autotune_gui.exe (wersja z okienkiem graficznym)...
.venv\Scripts\pyinstaller.exe --onefile --windowed --name ve_autotune_gui ve_autotune\gui_main.py
if errorlevel 1 goto :error

echo Gotowe!
echo.
echo Pliki wykonywalne:
echo   dist\ve_autotune.exe      - wersja konsolowa (log / tune, jak ponizej)
echo   dist\ve_autotune_gui.exe  - wersja z okienkiem graficznym (dwuklik, bez konsoli)
echo.
echo Przyklady uzycia wersji konsolowej:
echo   dist\ve_autotune.exe log --port COM3 --ini mainController.ini --out log.csv
echo   dist\ve_autotune.exe tune --in-msq CurrentTune.msq --out-msq NewTune.msq --log log.csv --ini mainController.ini
echo.
pause
exit /b 0

:error
echo.
echo [BLAD] Budowanie nie powiodlo sie - zobacz komunikat powyzej.
pause
exit /b 1
