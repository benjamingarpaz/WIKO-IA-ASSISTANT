@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Actualizando el asistente
echo ============================================
echo   Reconocimiento de voz de alta precision
echo   (Whisper grande en tu grafica NVIDIA, gratis)
echo ============================================
echo.
echo Cerrando el asistente si esta abierto...
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*jarvis.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1

echo [1/3] Instalando librerias...
venv\Scripts\python -m pip install -q -r requirements.txt || (echo [X] Fallo instalando librerias. & pause & exit /b 1)

echo [2/3] Instalando el soporte de la grafica NVIDIA (unos 1,2 GB)...
venv\Scripts\python -m pip install -q "nvidia-cublas-cu12" "nvidia-cudnn-cu12==9.*" || echo [!] No se pudo instalar el soporte de la grafica: usara el procesador.

echo [3/3] Descargando el modelo de voz y probandolo (1,6 GB la primera vez, paciencia)...
venv\Scripts\python -c "import json,jarvis; t=jarvis.Transcriptor(json.load(open('config.json',encoding='utf-8-sig'))); d=getattr(t,'dispositivo',''); print(); print('  RESULTADO: modelo', getattr(t,'nombre_modelo','?'), 'en la GRAFICA (maxima precision)' if d=='cuda' else 'en el PROCESADOR' if d else 'NO FUNCIONA, mira jarvis.log')"

echo.
echo LISTO. Abriendo el asistente...
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0jarvis.py"
timeout /t 8 >nul
