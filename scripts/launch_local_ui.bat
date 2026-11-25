@echo off
setlocal
set "ROOT=%~dp0.."
cd /d "%ROOT%"

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10+ not found on PATH. Please install Python before launching.
    pause
    exit /b 1
)

set "PYTHONPATH=%ROOT%\src"
echo Starting Product Classifier V2 Local UI on http://127.0.0.1:8501 ...
echo Close this window or press Ctrl+C to stop the application.
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8501"
python -X utf8 -m product_classifier.local_ui --host 127.0.0.1 --port 8501
if errorlevel 1 (
    echo.
    echo [ERROR] Application exited with an error. Check the message above.
    pause
    exit /b 1
)
endlocal
