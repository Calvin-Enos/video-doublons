@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

rem  Installation de DOUBLONS VIDÉO : vérifie Python et ffmpeg, crée .venv, installe les paquets.
rem  setup.bat              : double-clic, la fenêtre reste ouverte à la fin
rem  setup.bat --no-pause   : utilisé par run.bat

set "PAUSE_FIN=1"
if /i "%~1"=="--no-pause" set "PAUSE_FIN="
set "RC=0"
set "PYEXE="

echo.
echo   ==== Installation de DOUBLONS VIDÉO ====
echo.

rem ---- 1. Python 3.10 ou plus récent ----
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PYEXE=py -3"
if defined PYEXE goto :python_ok
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PYEXE=python"
if defined PYEXE goto :python_ok
python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PYEXE=python3"
if defined PYEXE goto :python_ok

echo   [ERREUR] Python 3.10 ou plus récent est introuvable, ou la version installée est trop ancienne.
echo            Installe-le avec :   winget install Python.Python.3.13
echo            ou depuis https://www.python.org/downloads/  -  coche « Add python.exe to PATH »
echo            puis ferme cette fenêtre et relance setup.bat.
set "RC=1"
goto :fin

:python_ok
set "PYVER="
for /f "delims=" %%V in ('%PYEXE% -c "import sys; print(sys.version.split()[0])"') do set "PYVER=%%V"
echo   [OK] Python %PYVER%  -  commande : %PYEXE%

rem ---- 2. ffmpeg et ffprobe : simple avertissement, l'installation continue ----
set "FFMPEG_MANQUE="
where ffmpeg >nul 2>&1 || set "FFMPEG_MANQUE=1"
where ffprobe >nul 2>&1 || set "FFMPEG_MANQUE=1"
if defined FFMPEG_MANQUE goto :ffmpeg_absent
echo   [OK] ffmpeg et ffprobe trouvés
ffmpeg -hide_banner -muxers 2>nul | findstr /i /c:"chromaprint" >nul
if errorlevel 1 echo   [ATTENTION] Ce ffmpeg ne gère pas Chromaprint : comparaison sur l'image seulement. Version complète : winget install Gyan.FFmpeg
goto :venv

:ffmpeg_absent
echo   [ATTENTION] ffmpeg ou ffprobe est introuvable : le script en a besoin pour analyser les vidéos.
echo               Installe-le avec :   winget install Gyan.FFmpeg
echo               puis rouvre le terminal. L'installation de Python continue quand même.

:venv
rem ---- 3. Environnement .venv : créé s'il manque, recréé s'il est cassé ----
if not exist ".venv\Scripts\python.exe" goto :creer_venv
".venv\Scripts\python.exe" -c "import sys" >nul 2>&1 && goto :venv_ok
echo   [INFO] .venv est abîmé : il est recréé.
rmdir /s /q ".venv"

:creer_venv
if exist ".venv" rmdir /s /q ".venv"
echo   [...] Création de l'environnement .venv
%PYEXE% -m venv ".venv"
if errorlevel 1 goto :venv_echec
if not exist ".venv\Scripts\python.exe" goto :venv_echec

:venv_ok
echo   [OK] Environnement .venv prêt

rem ---- 4. Paquets Python ----
echo   [...] Installation des paquets : numpy, wcwidth
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :pip_echec
".venv\Scripts\python.exe" -c "import numpy, wcwidth" >nul 2>&1
if errorlevel 1 goto :pip_echec
echo   [OK] Paquets installés
echo.
echo   Installation terminée. Lance run.bat - double-clic, ou glisse un dossier dessus.
goto :fin

:venv_echec
echo   [ERREUR] Impossible de créer l'environnement .venv. Vérifie que le dossier n'est pas en lecture seule.
set "RC=1"
goto :fin

:pip_echec
echo   [ERREUR] L'installation des paquets a échoué. Vérifie la connexion Internet puis relance setup.bat.
set "RC=1"
goto :fin

:fin
echo.
if defined PAUSE_FIN pause
exit /b %RC%
