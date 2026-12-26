@echo off
reg delete "HKCU\Software\Classes\Applications\EXRView.exe" /f >nul 2>nul
reg delete "HKCU\Software\Classes\EXRView.exr" /f >nul 2>nul
reg delete "HKCU\Software\Classes\.exr\OpenWithProgids" /v "EXRView.exr" /f >nul 2>nul
reg delete "HKCU\Software\Classes\EXRView.session" /f >nul 2>nul
reg delete "HKCU\Software\Classes\.exrv" /f >nul 2>nul
reg delete "HKCU\Software\Classes\EXRView.look" /f >nul 2>nul
reg delete "HKCU\Software\Classes\.exrlook" /f >nul 2>nul
ie4uinit.exe -show >nul 2>nul
echo EXR View file registration removed.
pause
