[CmdletBinding()]
param([switch]$Offline,[switch]$NoRegister,[string]$Python='3.12')
$ErrorActionPreference='Stop'
$oldCache=$env:UV_CACHE_DIR
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:UV_CACHE_DIR=Join-Path $PSScriptRoot '.cache'
    $venv=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $flags=@()
    if ($Offline) { $flags=@('--offline') }
    if (!(Test-Path -LiteralPath $venv)) {
        if (Test-Path -LiteralPath '.venv') { throw 'Incomplete .venv; preserve it and choose a fresh project directory.' }
        uv venv --python $Python @flags .venv
        if ($LASTEXITCODE) { throw 'uv venv failed' }
    }
    & $venv -I -c "import sys;sys.exit(sys.version_info[:2] != (3,12))"
    if ($LASTEXITCODE) {throw 'Requires CPython 3.12'}
    if ($Offline) {
        if (!(Test-Path '.wheels\mcp-1.30.0-py3-none-any.whl')) {
            & $venv -I offline.py
            if ($LASTEXITCODE) {throw 'Local uv wheel cache is incomplete; try online install.'}
        }
        $flags+=@('--no-index','--find-links','.wheels')
    }
    uv pip install --python $venv --link-mode copy @flags -r requirements.lock -e .
    if ($LASTEXITCODE) {throw 'uv pip install failed'}
    uv pip check --python $venv
    if ($LASTEXITCODE) {throw 'uv pip check failed'}
    & $venv -I -X utf8 -c "from edem_mcp.core import doctor;d=doctor();print(d);raise SystemExit(d['python_import']!='PASS')"
    if ($LASTEXITCODE) {throw 'EDEM Python probe failed; check EDEM_HOME'}
    if (!$NoRegister) {
        $ErrorActionPreference='Continue'
        $previous=codex.cmd mcp get edem-local --json 2>&1
        $ErrorActionPreference='Stop'
        if ($LASTEXITCODE -eq 0) {
            $config=($previous -join [Environment]::NewLine) | ConvertFrom-Json
            if ($config.transport.command -ne $venv -or ($config.transport.args -join ' ') -ne '-I -m edem_mcp' -or !$config.enabled) {
                throw 'Existing edem-local entry differs. No changes made to Codex.'
            }
        } elseif (($previous -join ' ') -match 'No MCP server named') {
            codex.cmd mcp add edem-local -- $venv -I -m edem_mcp
            if ($LASTEXITCODE) {throw 'Codex registration failed'}
        } else {throw 'Cannot verify existing MCP settings'}
        codex.cmd mcp get edem-local
        if ($LASTEXITCODE) {throw 'Codex verification failed'}
    }
} finally {
    $env:UV_CACHE_DIR=$oldCache
    Pop-Location
}

