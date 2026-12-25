@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
title SkyDive para Windows

echo ========================================================
echo   SkyDive para Windows - Agente de IA de Voz y Pantalla
echo ========================================================
echo.

cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] No se encontro Python en tu sistema.
    echo Instala Python 3.11 o superior desde https://www.python.org/downloads/
    echo Asegurate de marcar "Add Python to PATH" durante la instalacion.
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creando entorno virtual local (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear el entorno virtual.
        pause
        exit /b 1
    )
)

call ".venv\Scripts\activate.bat"

echo [2/3] Verificando dependencias...
python -m pip install --upgrade pip --quiet
python -m pip install -r requirements.txt --quiet
if errorlevel 1 (
    echo [ERROR] Fallo la instalacion de dependencias.
    pause
    exit /b 1
)

if not exist "assets\skydive.ico" (
    python -m assets.icon >nul 2>&1
)

echo [3/3] Iniciando SkyDive...
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m skydive
) else (
    python -m skydive
)
exit /b 0
