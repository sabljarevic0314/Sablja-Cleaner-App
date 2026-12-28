# Build dist\SabljaCleaner\SabljaCleaner.exe (a folder, not one file, so it never unpacks itself into Temp),
# dist\SabljaCleaner-Portable.zip (that folder) and dist\SabljaCleaner-Setup.exe (installer).
#   .\build.ps1
# Needs: pip install -r requirements.txt pyinstaller flet-cli==1.1.2   and Inno Setup 6 (ISCC.exe).
param([string]$Out = "dist\SabljaCleaner")      # -Out dist\Other: build next to a copy that is open
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$ver = (Select-String -Path cleaner\__init__.py -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
if (Get-Process SabljaCleaner -ErrorAction SilentlyContinue | Where-Object Path -like "$PSScriptRoot\$Out\*") {
    throw "Sablja Cleaner is open. Close it first, then build again."
}
Write-Host "Building Sablja Cleaner $ver"
$py = if (Test-Path .venv\Scripts\python.exe) { ".venv\Scripts\python.exe" } else { "python" }
& $py -m flet_cli.cli pack main.py -y -D --name SabljaCleaner --icon assets\icon.ico --distpath build\app `
    --add-data "assets;assets" --product-name "Sablja Cleaner" --file-description "Sablja Cleaner" `
    --company-name "Sablja" --product-version $ver --file-version "$ver.0" --copyright "Sablja" `
    -- --exclude-module flet_web --exclude-module PIL
if ($LASTEXITCODE -ne 0) { throw "flet pack failed" }
Remove-Item SabljaCleaner.spec -ErrorAction SilentlyContinue

# Flet would unpack its window engine into ~\.flet\client at first start; put it next to the exe instead (see main.py).
$app = "build\app\SabljaCleaner"
$zip = "$app\_internal\flet_desktop\app\flet-windows.zip"
Expand-Archive $zip -DestinationPath "$app\unzipped" -Force
Move-Item "$app\unzipped\flet" "$app\client"
Remove-Item "$app\unzipped", $zip, "$zip.sha256" -Recurse

if (Test-Path $Out) { Remove-Item $Out -Recurse }
New-Item -ItemType Directory -Force -Path (Split-Path $Out) | Out-Null
Move-Item $app $Out
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found" }
# the installer and the zip only read $Out, so make them at the same time
$setup = Start-Process $iscc "/Qp /DAppVersion=$ver `"/DAppDir=$PSScriptRoot\$Out`" installer\setup.iss" -PassThru -NoNewWindow
$null = $setup.Handle                            # without this Windows PowerShell loses the exit code
Compress-Archive $Out dist\SabljaCleaner-Portable.zip -Force
$setup.WaitForExit()
if ($setup.ExitCode -ne 0) { throw "ISCC failed" }
Write-Host "Done: $Out, dist\SabljaCleaner-Portable.zip and dist\SabljaCleaner-Setup.exe" -ForegroundColor Green
