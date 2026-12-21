@echo off
rem Opens Ultron in its own window, after a startup checklist.
rem (tray icon near the clock + floating orb; right-click either for options).
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('Ultron non risulta installato completamente: manca .venv. Apri PowerShell in questa cartella ed esegui: uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser','Avvio di Ultron')"
  exit /b 1
)
if not exist "%USERPROFILE%\.openjarvis" mkdir "%USERPROFILE%\.openjarvis"
".venv\Scripts\python.exe" -c "import ultron.startup_check" 2> "%USERPROFILE%\.openjarvis\startup-import-error.log"
if errorlevel 1 (
  powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('Ultron non puo partire: l installazione e incompleta o rotta. Dettagli nel file startup-import-error.log nella cartella .openjarvis del tuo utente. Apri PowerShell in questa cartella ed esegui: uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser','Avvio di Ultron')"
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m ultron.startup_check --open
