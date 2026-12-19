@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo Arret du conteneur pz-plexdeletion...
docker compose down
echo.
pause
