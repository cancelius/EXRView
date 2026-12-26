@echo off
cd /d "%~dp0"
echo.
echo ===== EXR View - installation =====
echo.

rem --- find a supported Python (3.10 - 3.14 preferred, newest first) ---
set "PY="
for %%V in (3.14 3.13 3.12 3.11 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
    )
)
if not defined PY (
    where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo [ERROR] Python was not found.
    echo Install Python 3.14 from https://www.python.org/downloads/ and run this file again.
    echo In the installer, tick "Add python.exe to PATH".
    pause
    exit /b 1
)
%PY% -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is needed. Found:
    %PY% --version
    echo Install Python 3.14 from https://www.python.org/downloads/ and run this file again.
    pause
    exit /b 1
)

echo Using Python:
%PY% --version
echo.

if not exist "venv\Scripts\python.exe" (
    echo [1/5] Creating a separate Python environment ^(venv^)...
    %PY% -m venv venv
    if errorlevel 1 (
        echo [ERROR] Could not create the venv.
        pause
        exit /b 1
    )
) else (
    echo [1/5] venv already exists - reusing it.
)

echo [2/5] Downloading libraries ^(about 250 MB, may take a few minutes^)...
"venv\Scripts\python.exe" -m pip install --upgrade pip
"venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Libraries were not installed. Copy the error text above when asking for help.
    pause
    exit /b 1
)

echo [3/5] Installing OpenColorIO ^(optional, for the OCIO view^)...
"venv\Scripts\python.exe" -m pip install -r requirements-ocio.txt
if errorlevel 1 (
    echo.
    echo [WARNING] OpenColorIO could not be installed for this Python version.
    echo EXR View will work, but without the OCIO view mode.
    echo For OCIO, install Python 3.14, delete the "venv" folder and run install.bat again.
    echo.
)

echo [3b] Installing the 3D model libraries ^(optional, for OBJ / FBX / GLB / USD^)...
"venv\Scripts\python.exe" -m pip install -r requirements-3d.txt
if errorlevel 1 (
    echo.
    echo [WARNING] The 3D model libraries could not be installed for this Python version.
    echo EXR View will work, but without the 3D model viewer.
    echo For 3D models, install Python 3.14, delete the "venv" folder and run install.bat again.
    echo.
)

echo [4/5] Creating a desktop shortcut "EXR View"...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_shortcut.ps1"

echo [5/5] Registering EXR View for .exr files...
call "%~dp0register_exr.bat" nopause

echo.
echo ===== Done! =====
echo Start the program from the "EXR View" desktop shortcut or EXRView.exe.
echo You can also drag an EXR file or folder onto the shortcut.
echo.
echo To open .exr files with a double-click: right-click any .exr file -
echo Open with - Choose another app - "EXR View" - Always.
echo.
pause
