@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title Instalando Jarvis

echo ============================================
echo         INSTALADOR DE JARVIS
echo ============================================
echo.

rem ---- 1. Python
set "PY="
py -3.12 -c "print()" >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3 -c "print()" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "print()" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo [X] No encuentro Python. Instalalo desde https://www.python.org y vuelve a ejecutar esto.
  pause & exit /b 1
)
echo [1/5] Python encontrado.

rem ---- 2. Entorno y librerias
if not exist venv (
  %PY% -m venv venv || (echo [X] No se pudo crear el entorno. & pause & exit /b 1)
)
venv\Scripts\python -m pip install --upgrade pip -q
venv\Scripts\python -m pip install -r requirements.txt -q || (echo [X] Fallo instalando librerias. & pause & exit /b 1)
echo [2/5] Librerias instaladas.

rem ---- 3. Modelo de reconocimiento de voz (espanol, 40 MB, funciona sin internet)
if not exist modelo (
  echo [3/5] Descargando el modelo de voz en espanol...
  powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$ProgressPreference='SilentlyContinue';" ^
    "Invoke-WebRequest 'https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip' -OutFile modelo.zip;" ^
    "Expand-Archive modelo.zip -DestinationPath . -Force;" ^
    "Rename-Item 'vosk-model-small-es-0.42' 'modelo';" ^
    "Remove-Item modelo.zip" || (echo [X] Fallo descargando el modelo. & pause & exit /b 1)
)
echo [3/5] Modelo de voz listo.

rem ---- 4. Accesos directos
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$w=New-Object -ComObject WScript.Shell;" ^
  "$d=[Environment]::GetFolderPath('Desktop');" ^
  "$s=$w.CreateShortcut((Join-Path $d 'Jarvis.lnk'));" ^
  "$s.TargetPath='%~dp0venv\Scripts\pythonw.exe'; $s.Arguments='\"%~dp0jarvis.py\"';" ^
  "$s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0jarvis.ico'; $s.Description='Jarvis'; $s.Save()"
echo [4/5] Acceso directo "Jarvis" creado en el escritorio.

choice /C SN /M "     Quieres que Jarvis arranque solo al encender el ordenador"
if errorlevel 2 goto noinicio
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$w=New-Object -ComObject WScript.Shell;" ^
  "$d=[Environment]::GetFolderPath('Startup');" ^
  "$s=$w.CreateShortcut((Join-Path $d 'Jarvis.lnk'));" ^
  "$s.TargetPath='%~dp0venv\Scripts\pythonw.exe'; $s.Arguments='\"%~dp0jarvis.py\"';" ^
  "$s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0jarvis.ico'; $s.Save()"
echo      Jarvis arrancara con Windows.
:noinicio

rem ---- 5. Conversacion con IA local gratuita (Ollama)
echo.
echo [5/5] Para que Jarvis pueda CONVERSAR (gratis, en tu portatil) hace falta Ollama.
choice /C SN /M "     Instalar Ollama y el modelo de conversacion ahora"
if errorlevel 2 goto fin

set "OLL=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLL%" (
  winget install -e --id Ollama.Ollama --accept-source-agreements --accept-package-agreements
)
if not exist "%OLL%" set "OLL=ollama"

echo.
echo   Elige el cerebro de Jarvis:
echo     1 = Normal  (qwen2.5 7B, 4.7 GB, mejores respuestas)
echo     2 = Ligero  (qwen2.5 3B, 1.9 GB, mas rapido y gasta menos)
choice /C 12 /M "   Opcion"
if errorlevel 2 (
  set "MOD=qwen2.5:3b"
) else (
  set "MOD=qwen2.5:7b"
)
start "" "%OLL%" serve >nul 2>&1
timeout /t 3 >nul
"%OLL%" pull %MOD% || echo [!] No se pudo descargar el modelo. Abre Ollama y ejecuta: ollama pull %MOD%
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$c=Get-Content -Raw -Encoding UTF8 config.json | ConvertFrom-Json; $c.ollama.modelo='%MOD%'; $c.ollama.activado=$true;" ^
  "[IO.File]::WriteAllText((Join-Path (Get-Location) 'config.json'), ($c | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))"

:fin
echo.
echo ============================================
echo  LISTO. Abre "Jarvis" desde el escritorio.
echo  Di:  "Jarvis, abreme el primer tema de bases"
echo ============================================
choice /C SN /M "Abrir Jarvis ahora"
if errorlevel 2 exit /b 0
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0jarvis.py"
