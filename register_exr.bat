@echo off
cd /d "%~dp0"
set "EXE=%~dp0EXRView.exe"
if not exist "%EXE%" (
    echo [ERROR] EXRView.exe was not found in this folder.
    if not "%~1"=="nopause" pause
    exit /b 1
)
echo Registering EXR View for the current user (no admin rights needed)...

reg add "HKCU\Software\Classes\Applications\EXRView.exe" /v FriendlyAppName /d "EXR View" /f >nul
reg add "HKCU\Software\Classes\Applications\EXRView.exe\DefaultIcon" /ve /d "\"%EXE%\",1" /f >nul
reg add "HKCU\Software\Classes\Applications\EXRView.exe\shell\open\command" /ve /d "\"%EXE%\" \"%%1\"" /f >nul
reg add "HKCU\Software\Classes\Applications\EXRView.exe\SupportedTypes" /v ".exr" /d "" /f >nul

reg add "HKCU\Software\Classes\EXRView.exr" /ve /d "OpenEXR image" /f >nul
reg add "HKCU\Software\Classes\EXRView.exr" /v FriendlyTypeName /d "OpenEXR image" /f >nul
reg add "HKCU\Software\Classes\EXRView.exr\DefaultIcon" /ve /d "\"%EXE%\",1" /f >nul
reg add "HKCU\Software\Classes\EXRView.exr\shell\open" /v FriendlyAppName /d "EXR View" /f >nul
reg add "HKCU\Software\Classes\EXRView.exr\shell\open\command" /ve /d "\"%EXE%\" \"%%1\"" /f >nul
reg add "HKCU\Software\Classes\.exr\OpenWithProgids" /v "EXRView.exr" /t REG_NONE /f >nul

rem EXR View session files (.exrv) open with EXR View on a double-click
reg add "HKCU\Software\Classes\Applications\EXRView.exe\SupportedTypes" /v ".exrv" /d "" /f >nul
reg add "HKCU\Software\Classes\EXRView.session" /ve /d "EXR View session" /f >nul
reg add "HKCU\Software\Classes\EXRView.session" /v FriendlyTypeName /d "EXR View session" /f >nul
reg add "HKCU\Software\Classes\EXRView.session\DefaultIcon" /ve /d "\"%EXE%\",0" /f >nul
reg add "HKCU\Software\Classes\EXRView.session\shell\open\command" /ve /d "\"%EXE%\" \"%%1\"" /f >nul
reg add "HKCU\Software\Classes\.exrv" /ve /d "EXRView.session" /f >nul
reg add "HKCU\Software\Classes\.exrv\OpenWithProgids" /v "EXRView.session" /t REG_NONE /f >nul
rem EXR View look files (.exrlook): double-click applies the look to what is open
reg add "HKCU\Software\Classes\Applications\EXRView.exe\SupportedTypes" /v ".exrlook" /d "" /f >nul
reg add "HKCU\Software\Classes\EXRView.look" /ve /d "EXR View look" /f >nul
reg add "HKCU\Software\Classes\EXRView.look" /v FriendlyTypeName /d "EXR View look" /f >nul
reg add "HKCU\Software\Classes\EXRView.look\DefaultIcon" /ve /d "\"%EXE%\",0" /f >nul
reg add "HKCU\Software\Classes\EXRView.look\shell\open\command" /ve /d "\"%EXE%\" \"%%1\"" /f >nul
reg add "HKCU\Software\Classes\.exrlook" /ve /d "EXRView.look" /f >nul
reg add "HKCU\Software\Classes\.exrlook\OpenWithProgids" /v "EXRView.look" /t REG_NONE /f >nul

ie4uinit.exe -show >nul 2>nul
echo Registered. To make it the default: right-click an .exr file - Open with -
echo Choose another app - "EXR View" - Always.
if not "%~1"=="nopause" pause
