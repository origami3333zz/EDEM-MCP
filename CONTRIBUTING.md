# 参与 EDEM MCP 开发

从 [功能状态](docs/STATUS.md) 找到相关编号，再查看 [现有 Issue](https://github.com/origami3333zz/EDEM-MCP/issues)。如果准备修改接口或工程写入行为，请先说明输入、预期输出和验证方法。小型文档修正可直接提交 PR。

## 不依赖 EDEM 的开发环境

在 Windows x64 上准备 Git、uv 和 CPython 3.12。从项目根目录运行以下 PowerShell 命令。项目使用 Windows API，即使只测试离线计算，也请在 Windows 环境运行。

```powershell
uv venv --python 3.12 .venv
$py = '.\.venv\Scripts\python.exe'
uv pip install --python $py -r requirements.lock -e .
uv pip install --python $py pytest==8.4.2
$env:EDEM_WORK = Join-Path $env:TEMP ('edem-test-' + [guid]::NewGuid())
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
& $py -IB -m pytest -q -m "not edem_install" -p no:cacheprovider tests
```

只改分箱逻辑时，可先跑 `& $py -IB -m pytest -q tests/test_b6_bins.py`。请保留涉及空数据、边界、单位和非有限值的测试。涉及数值算法时，给出能手算或独立推导的期望值及容差。

## 有 EDEM 安装时

将 `EDEM_HOME` 指向已核实的安装根目录。带 `edem_install` 标记的测试会读取本地帮助表，或检查随附解释器并验证超时处理。完整测试命令如下。

```powershell
& $py -IB -m pytest -q -p no:cacheprovider tests
```

完整测试不等于真实工况验证。原生界面、实际求解、CPU/GPU 对照及耦合测试请单独记录前提和结果。严禁把授权检查、数字签名检查或工程副本保护改成默认放行。

## 目录和配置

- `edem_mcp/server.py` 注册 MCP 工具。`core.py` 处理路径、工作目录和解释器通信。`safety.py` 管理签名与执行前检查。
- `edem_mcp/stock.py` 和 `sensors.py` 处理粒群与传感器统计。`tests/` 含合成输入、接口契约和回归用例。
- `EDEM_LAB_ROOT` 默认为当前用户目录下的 `EDEM_Lab`。教学脚本从 `Seed/Lab.dem` 读取自备空模板。`EDEM_LAB_GEOMETRY` 可显式指定教学几何数据，默认取该目录的 `Seed/Geometry_data/0.h5`。
- 历史报告工具从教学目录的 `Reports/1.5/01_Mixer` 或 `Reports/1.6/主工况` 读取相应格式的数据。公开版不包含这些私有输入。

## 提交前

1. Fork 后创建独立分支。一次 PR 集中解决一个问题，注明关联 Issue 和功能编号。
2. 提供最小复现用例、测试命令、实际结果和未验证范围。区分离线推导、文件回读与原生实测。
3. 检查差异，移除许可证、令牌、个人路径、真实工程、厂商文件、未脱敏日志和截图。不要提交虚拟环境或依赖二进制。
4. 提交 PR 并说明是否改变已有参数、单位、默认行为或输出格式。仅提交自己有权公开并允许纳入本项目的内容。

仓库尚未选择开源许可证。如对代码使用范围有疑问，请先联系维护者。发现敏感数据泄露时，请勿在公开 Issue 中粘贴原文。
