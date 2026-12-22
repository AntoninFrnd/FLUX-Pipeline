@echo off
REM Double-clic = build l'installeur FLUX a jour (NSIS .exe).
REM Enchaine : frontend (vite) + backend (pyinstaller) + electron + electron-builder.
REM Version x.x.xxx incrementee a chaque build (questions mineure/majeure) : packaging\build.cjs.
REM Sortie : out\installers\FLUX-Setup-<version>.exe
setlocal
cd /d "%~dp0.."

echo ============================================
echo   FLUX Pipeline - BUILD INSTALLEUR
echo   frontend + backend + electron + nsis
echo ============================================

if not exist "node_modules" (
    echo [setup] premiere fois : npm install...
    call npm install
    if errorlevel 1 goto :fail
)

echo.
echo [build] npm run build ...
call npm run build
if errorlevel 1 goto :fail

echo.
echo ============================================
echo   Build termine. Installeur dans : out\installers\
echo ============================================
if exist "out\installers" start "" "out\installers"
echo.
echo Appuie sur une touche pour fermer.
pause >nul
exit /b 0

:fail
echo.
echo [ERREUR] Le build a echoue. Voir les messages ci-dessus.
echo Appuie sur une touche pour fermer.
pause >nul
exit /b 1
