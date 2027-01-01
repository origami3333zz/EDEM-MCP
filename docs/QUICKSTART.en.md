# EDEM MCP 2.5.0 development quick start

EDEM MCP 2.5.0 is unfinished software. Use it for offline development and synthetic tests first. Do not use it for production decisions or a real solve without reviewing the current [feature status](STATUS.md) and validating the native installation.

## Supported development environment

The documented development baseline is Windows x64, PowerShell, Python 3.12, and [uv](https://docs.astral.sh/uv/). An EDEM installation is not required for the offline test suite. Connecting to a native project requires Altair EDEM 2024.0, its bundled Python 3.8, and EDEMpy 1.5.

## Offline setup

From PowerShell, clone the repository and create an isolated environment.

```powershell
git clone https://github.com/origami3333zz/EDEM-MCP.git
Set-Location EDEM-MCP
uv venv --python 3.12 .venv
$py = '.\.venv\Scripts\python.exe'
uv pip install --python $py -r requirements.lock -e .
uv pip install --python $py pytest==8.4.2
```

Run the offline tests. They use synthetic inputs and do not start EDEM.

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
& $py -IB -m pytest -q -m "not edem_install" -p no:cacheprovider tests
```

The small `test_local.py` smoke check can also be run with `& $py -IB test_local.py`.

## Tests that need EDEM

Tests marked `edem_install` inspect a local EDEM installation, its bundled interpreter, or native help tables. Select them explicitly after setting `EDEM_HOME` to an installation root that you have verified.

```powershell
$env:EDEM_HOME = 'D:\EDEM2024'
& $py -IB -m pytest -q -m edem_install -p no:cacheprovider tests
```

The complete suite includes both offline and installation checks. It does not prove a real engineering case, solver fidelity, GPU behavior, or native coupling. Record those assumptions separately.

## Optional native configuration

Keep the work directory separate from the installation directory. The project-root list should contain only directories that the service is allowed to inspect.

```powershell
$env:EDEM_WORK = 'D:\EDEM_MCP_Work'
$env:EDEM_PROJECT_ROOTS = 'D:\MyCases'
.\install.ps1 -NoRegister
.\doctor.cmd
```

Stop if the diagnostic output reports an unexpected version, signature, import path, or project root. Use `config.example.toml` as a template for an MCP client. Replace every placeholder path with a path on your machine.

## Read-only MCP example

A client can start the server with the environment disabled for writes and ask for read-only metadata first. The exact command shape below uses the example virtual-environment path and does not include a real project or credential.

```toml
[mcp_servers.edem-local]
command = 'D:\Tools\edem-mcp\.venv\Scripts\python.exe'
args = ['-I', '-m', 'edem_mcp']
startup_timeout_sec = 30
tool_timeout_sec = 1900
```

After the server starts, a safe first request is to call `edem_doctor` and `edem_capabilities`, then use `edem_inspect_deck` on a project copy. Ask for the first-frame time, particle count, and missing fields. Do not write files or start a solver from this quick start.

## Further reading

- [Feature status](STATUS.md)
- [Contribution guide](../CONTRIBUTING.md)
- [Installation and usage](升级使用说明_2.5.md)
- [Configuration example](../config.example.toml)
