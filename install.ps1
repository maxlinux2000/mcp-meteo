# SPDX-License-Identifier: GPL-3.0-or-later
# install.ps1 -Target <carpeta> [-NoService | -Service] [-Uninstall]
param([string]$Target = "", [switch]$NoService, [switch]$Service, [switch]$Uninstall, [switch]$Y)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = $env:KASAII_PYTHON
if (-not $py) { $cmd = Get-Command python -ErrorAction SilentlyContinue; if ($cmd) { $py = $cmd.Source } }
if (-not $py) { Write-Error "Python 3.9+ not found / No se encuentra Python 3.9 o posterior"; exit 1 }
$a = @("-X", "utf8", "install.py", "-y")
if ($Target) { $a += @("--home", $Target) }
if ($Service) { $a += "--service" } else { $a += "--no-service" }
if ($Uninstall) { $a += "--uninstall" }
& $py @a
exit $LASTEXITCODE
