@echo off
setlocal EnableExtensions EnableDelayedExpansion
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

rem --- which parts to install -------------------------------------------------
rem     install.bat all   : everything, no questions
rem     install.bat same  : the parts chosen last time, no questions
set "OPT_VIDEOIN=1"
set "OPT_VIDEO=1"
set "OPT_OCIO=1"
set "OPT_3D=1"
set "OPT_LOD=0"
set "HAVE_SAVED=0"
if exist "install_options.txt" (
    for /f "usebackq tokens=1,2 delims==" %%A in ("install_options.txt") do set "OPT_%%A=%%B"
    set "HAVE_SAVED=1"
)
if /i "%~1"=="all" (
    set "OPT_VIDEOIN=1" & set "OPT_VIDEO=1" & set "OPT_OCIO=1" & set "OPT_3D=1" & set "OPT_LOD=1"
    goto :chosen
)
if /i "%~1"=="same" goto :chosen

if "%HAVE_SAVED%"=="1" (
    echo Parts chosen last time:
    call :show_choice "Video files" !OPT_VIDEOIN!
    call :show_choice "Video export and sound" !OPT_VIDEO!
    call :show_choice "OCIO colour management" !OPT_OCIO!
    call :show_choice "3D models" !OPT_3D!
    call :show_choice "LODs for 3D models" !OPT_LOD!
    echo.
    choice /c YN /n /m "Keep these parts? [Y = yes, N = choose again] "
    if not errorlevel 2 goto :chosen
    echo.
)

echo The program itself is always installed ^(images, EXR sequences, export - about 105 MB download, 315 MB on disk^).
echo Sizes below: download / space on disk after installing. Everything together: about 770 MB on disk.
echo Choose the optional parts - press Y for yes or N for no:
echo.
choice /c YN /n /m "  Video files - open MP4 / MOV / MKV and other videos (OpenCV, 42 MB / 120 MB, shared with 3D models) [Y/N] "
if errorlevel 2 (set "OPT_VIDEOIN=0") else (set "OPT_VIDEOIN=1")
choice /c YN /n /m "  Video export and sound - export MP4 / ProRes, play sound, turntable videos (31 MB / 90 MB) [Y/N] "
if errorlevel 2 (set "OPT_VIDEO=0") else (set "OPT_VIDEO=1")
choice /c YN /n /m "  OCIO colour management - ACES and other OCIO views (4 MB / 12 MB) [Y/N] "
if errorlevel 2 (set "OPT_OCIO=0") else (set "OPT_OCIO=1")
choice /c YN /n /m "  3D models - OBJ, FBX, glTF / GLB, USD viewer, check, UV map and export (16 MB / 55 MB, plus OpenCV) [Y/N] "
if errorlevel 2 (set "OPT_3D=0") else (set "OPT_3D=1")
set "OPT_LOD=0"
if "%OPT_3D%"=="1" (
    choice /c YN /n /m "  LODs for 3D models - fewer-triangle levels for Unreal / Unity (55 MB / 180 MB) [Y/N] "
    if errorlevel 2 (set "OPT_LOD=0") else (set "OPT_LOD=1")
)

:chosen
if not "%OPT_3D%"=="1" set "OPT_LOD=0"
(
    echo VIDEOIN=%OPT_VIDEOIN%
    echo VIDEO=%OPT_VIDEO%
    echo OCIO=%OPT_OCIO%
    echo 3D=%OPT_3D%
    echo LOD=%OPT_LOD%
) > "install_options.txt"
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
set "VPY=venv\Scripts\python.exe"

echo [2/5] Downloading the program's libraries ^(about 105 MB the first time, may take a few minutes^)...
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Libraries were not installed. Copy the error text above when asking for help.
    pause
    exit /b 1
)

echo [3/5] Optional parts...
set "OPT_OPENCV=0"
if "%OPT_VIDEOIN%"=="1" set "OPT_OPENCV=1"
if "%OPT_3D%"=="1" set "OPT_OPENCV=1"
call :part OPENCV "OpenCV - for video files and 3D models" requirements-opencv.txt "opencv-python-headless opencv-python"
call :part VIDEO "Video export and sound" requirements-video.txt "imageio-ffmpeg"
call :part OCIO "OCIO colour management" requirements-ocio.txt "opencolorio"
call :part 3D "3D models" requirements-3d.txt "assimp-py usd-core xatlas pynanoinstantmeshes fast-simplification embreex"
call :part LOD "LODs for 3D models" requirements-lod.txt "pymeshlab"

echo [4/5] Creating a desktop shortcut "EXR View"...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_shortcut.ps1"

echo [5/5] Registering EXR View for .exr files...
call "%~dp0register_exr.bat" nopause

echo.
echo ===== Done =====
echo Start the program from the "EXR View" desktop shortcut or EXRView.exe.
echo You can also drag an EXR file or folder onto the shortcut.
echo To change the optional parts later, run install.bat again and choose again.
echo.
echo To open .exr files with a double-click: right-click any .exr file -
echo Open with - Choose another app - "EXR View" - Always.
echo.
pause
exit /b 0

rem --- helpers -----------------------------------------------------------------
:show_choice
if "%~2"=="1" (echo    [x] %~1) else (echo    [ ] %~1)
exit /b 0

:part
rem %1 option key, %2 name, %3 requirements file, %4 packages (to remove when not wanted)
set "WANT=!OPT_%~1!"
if "%WANT%"=="1" (
    echo   - %~2: installing...
    "%VPY%" -m pip install -r %~3
    if errorlevel 1 (
        echo.
        echo [WARNING] %~2 could not be installed for this Python version.
        echo EXR View will work without it. For it, install Python 3.14, delete the "venv" folder
        echo and run install.bat again.
        echo.
    )
) else (
    echo   - %~2: not chosen
    "%VPY%" -m pip uninstall -y %~4 >nul 2>nul
)
exit /b 0
