@echo off
rem Opens Ultron in its own window, after a startup checklist.
rem (tray icon near the clock + floating orb; right-click either for options).
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('Ultron non risulta installato completamente: manca .venv. Apri PowerShell in questa cartella ed esegui: uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser','Avvio di Ultron')"
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m ultron.startup_check --open
