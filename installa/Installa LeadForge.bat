@echo off
chcp 65001 >nul
title Installa LeadForge
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/rufoemanuele30/leadforge/main/installa/installa.ps1 | iex"
echo.
pause
