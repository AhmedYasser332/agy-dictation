param([switch]$SkipDependencies)
$ErrorActionPreference = 'Stop'
$target = Join-Path $env:LOCALAPPDATA 'AgyDictation'
if (!(Test-Path "$env:LOCALAPPDATA\agy\bin\agy.exe")) { throw 'Install Antigravity CLI and sign in first.' }
$pythonw = (Get-Command pythonw.exe).Source
New-Item -ItemType Directory -Force $target | Out-Null
if (!$SkipDependencies) {
    python -m pip install --target "$target\deps" --upgrade -r "$PSScriptRoot\requirements.txt"
    if ($LASTEXITCODE) { throw 'Dependency installation failed' }
}
foreach ($name in 'dictate.py','microphone.py','overlay.py','transcript.py','tray.py','wave.ico','busy.ico') {
    Copy-Item -LiteralPath "$PSScriptRoot\$name" -Destination $target -Force
}
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Antigravity Dictation.lnk'))
$link.TargetPath = $pythonw
$link.WorkingDirectory = $target
$link.Arguments = '-X utf8 dictate.py'
$link.IconLocation = "$target\wave.ico,0"
$link.Save()
