@echo off
title Auto Phong Tro
cd /d "%~dp0"

echo ======================================================
echo           HE THONG AUTO PHONG TRO
echo ======================================================
echo.

python -c "import streamlit, playwright, gspread" >nul 2>&1
if %errorlevel% neq 0 (
    echo [1/2] Dang cai dat thu vien lan dau...
    python -m pip install -r requirements.txt
    echo [2/2] Dang cai dat trinh duyet Chromium...
    python -m playwright install chromium
)

echo Dang khoi dong Giao dien Web Dashboard...
echo Trinh duyet se tu dong mo tai: http://localhost:8501
echo.
python -m streamlit run app.py --server.headless false --browser.gatherUsageStats false

pause
