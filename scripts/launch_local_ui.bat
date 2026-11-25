@echo off
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%ROOT%\src"
echo Starting Product Classifier V2 Local UI on http://127.0.0.1:8501 ...
start "" "http://127.0.0.1:8501"
python -m product_classifier.local_ui --host 127.0.0.1 --port 8501
endlocal
