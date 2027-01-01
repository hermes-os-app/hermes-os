@echo off
rem Les raccourcis du menu Demarrer passent par ici : les outils livres d'abord, puis la commande demandee.
chcp 65001 >nul
setlocal
cd /d "%~dp0..\.."
set "PATH=%CD%\outils\node;%CD%\outils\git\cmd;%PATH%"
set PYTHONUTF8=1
rem Ouvert depuis PowerShell 7, le PowerShell de Windows heritait de ses dossiers de modules et perdait ses propres commandes.
set "PSModulePath="
if /i "%~1"=="ouvrir" (
  start "" "outils\python\pythonw.exe" -m installer.fenetre
  exit /b 0
)
if /i "%~1"=="studio" (
  schtasks /run /tn "\HermesOS\comfyui" >nul 2>&1
  if errorlevel 1 (
    powershell -NoProfile -Command "if ((Get-UICulture).TwoLetterISOLanguageName -eq 'fr') { 'Le Studio n''est pas installe : dans Hermes OS, Garde, Services, Etat de l''installation.' } else { 'The Studio is not installed: in Hermes OS, Guard, Services, Install status.' }"
    pause
    exit /b 1
  )
  start "" "outils\python\pythonw.exe" -m installer.fenetre
  exit /b 0
)
if /i "%~1"=="installer-studio" (
  ".venv\Scripts\python.exe" -m installer.studio_windows
) else if /i "%~1"=="atelier" (
  ".venv\Scripts\python.exe" "packaging\windows\atelier_docker.py"
) else if /i "%~1"=="qwen4" (
  ".venv\Scripts\python.exe" "packaging\windows\strata_qwen4.py" preparer
) else if /i "%~1"=="rapport" (
  if exist "%TEMP%\hermes-os-rapport.txt" del "%TEMP%\hermes-os-rapport.txt"
  if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -m backend.diagnostic --rapport "%TEMP%\hermes-os-rapport.txt"
  "outils\python\python.exe" -X utf8 -m installer.rapport "%TEMP%\hermes-os-rapport.txt"
  powershell -NoProfile -Command "Move-Item -Force \"$env:TEMP\hermes-os-rapport.txt\" (Join-Path ([Environment]::GetFolderPath('Desktop')) 'hermes-os-rapport.txt')"
) else if /i "%~1"=="reparer" (
  "outils\python\python.exe" -m installer.paquet
) else (
  ".venv\Scripts\python.exe" -m installer %*
)
echo.
pause
