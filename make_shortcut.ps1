$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$ws = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath('Desktop')
$lnk = $ws.CreateShortcut((Join-Path $desk 'EXR View.lnk'))
$lnk.TargetPath = Join-Path $here 'EXRView.exe'
$lnk.Arguments = ''
$lnk.WorkingDirectory = $here
$lnk.IconLocation = (Join-Path $here 'EXRView.exe') + ',0'
$lnk.Description = 'EXR View - fast EXR sequence viewer'
$lnk.Save()
Write-Host "Shortcut created: $desk\EXR View.lnk"
