@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0.."
cd /d "%ROOT%"

python --version >nul 2>&1
if errorlevel 1 (
    echo [LOI] Khong tim thay Python 3.10+ trong PATH. Vui long cai dat Python truoc khi khoi chay.
    pause
    exit /b 1
)

set "PYTHONPATH=%ROOT%\src"
echo Dang khoi dong Ung dung Phan loai San pham V2 tai http://127.0.0.1:8501 ...
echo Dong cua so nay hoac nhan Ctrl+C de dung ung dung.
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8501"
python -X utf8 -m product_classifier.local_ui --host 127.0.0.1 --port 8501
if errorlevel 1 (
    echo.
    echo [LOI] Ung dung dung dot ngot. Vui long kiem tra thong bao loi ben tren.
    pause
    exit /b 1
)
endlocal
