@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo Arret des conteneurs existants...
docker compose down

echo Reconstruction de l'image et demarrage...
docker compose up -d --build
if errorlevel 1 (
    echo.
    echo ERREUR : le demarrage Docker a echoue. Verifiez que Docker Desktop est lance.
    pause
    exit /b 1
)

echo Attente du demarrage du serveur...
timeout /t 5 /nobreak >nul

echo Ouverture du site : http://localhost:8089
start "" http://localhost:8089

echo.
echo Pour voir les logs : docker compose logs -f
pause
