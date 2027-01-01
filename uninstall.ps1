$ErrorActionPreference='Stop'
$venv=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$entry=codex.cmd mcp get edem-local --json
if ($LASTEXITCODE) {throw 'Cannot confirm registration; leaving it untouched.'}
$config=($entry -join [Environment]::NewLine) | ConvertFrom-Json
if ($config.transport.command -ne $venv -or ($config.transport.args -join ' ') -ne '-I -m edem_mcp') {throw 'Registration belongs to another installation.'}
codex.cmd mcp remove edem-local
if ($LASTEXITCODE) {throw 'Codex deregistration failed'}
Write-Output 'Unregistered edem-local. Local source, venv, cases and evidence retained.'

