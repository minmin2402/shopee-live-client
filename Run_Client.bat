@echo off
chcp 65001 >nul
title MinShopee Live Studio - SDK Client
cd /d "%~dp0"
python app.py
if errorlevel 1 (
    echo.
    echo [LOI] Khong khoi chay duoc Python hoac thieu thu vien. Chay: pip install -r requirements.txt
    pause
)
