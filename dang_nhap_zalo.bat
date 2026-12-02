@echo off
title Dang Nhap Zalo Web
cd /d "%~dp0"

echo ======================================================
echo       DANG NHAP ZALO WEB (LUU PHIEN TRINH DUYET)
echo ======================================================
echo.
echo Dang mo Zalo bang Playwright de tranh khoa profile trinh duyet...
echo.

python -c "from src.zalo_collector import ZaloCollector; result = ZaloCollector().launch_for_login(); print(result['message']); raise SystemExit(0 if result['success'] else 1)"

pause
