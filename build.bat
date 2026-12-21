@echo off
REM Builds dist\Focus.exe (one file, no console window).
python -m pip install -r requirements.txt pyinstaller==6.11.1 pytest || exit /b 1
python -m pytest -q tests || exit /b 1
python -m PyInstaller --noconfirm --onefile --noconsole --name Focus --icon focus.ico ^
  --hidden-import pystray._win32 --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 ^
  run_focus.py || exit /b 1
echo.
echo Done: dist\Focus.exe
