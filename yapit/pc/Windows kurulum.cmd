@echo off
rem Tank Haritasi: masaustune ve Baslat menusune kisayol ekler, sonra uygulamayi acar.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uygulama\windows\kurulum.ps1"
if errorlevel 1 pause
timeout /t 4 >nul
