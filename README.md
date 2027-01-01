# EDEM MCP 2.5.0 · 开发未完成

**A local Model Context Protocol server for Altair EDEM 2024.0 on Windows. Work in progress. Issues and pull requests are welcome.**

> [!WARNING]
> **当前为开发未完成版，原开发工作已暂停，欢迎参与。** 79 项功能中仍有 42 项未通过完整验收。请先在独立副本上验证，勿直接用于生产求解或工程决策。

通过 `edem-local`，支持 MCP 的客户端可以检查已保存的 EDEM 工程、预览几何运动、修改工程副本，或分析已有仿真帧。适合希望用自然语言检查离散元模型、复核颗粒数据或扩展 Python 工具的开发者。

[功能状态与待办](docs/STATUS.md) · [English quick start](docs/QUICKSTART.en.md) · [安装与使用](docs/升级使用说明_2.5.md) · [教学示例](examples/scene_pack/README.md) · [参与开发](CONTRIBUTING.md) · [查看 Issues](https://github.com/origami3333zz/EDEM-MCP/issues)

## 可以用它做什么

| 场景 | 可以尝试的操作 | 需要留意 |
| --- | --- | --- |
| 工程检查 | 核对材料、粒形、几何 ID、工厂和保存时刻 | 从磁盘读取，无法得知界面里尚未保存的修改 |
| 建模与运动 | 预览配方和轴线，重放装配位姿，在独立副本上回读结果 | 离线预览无法证明原生求解响应 |
| 颗粒后处理 | 计算混合度、穿越量、载荷与停留时间 | 保存帧之间的事件可能缺失，空记录不能直接按零处理 |
| 教学与测试 | 使用自备空模板预览转鼓、料斗、混合机等五种场景 | 示例物性和尺寸仅供演示，未经设备标定 |

## 开发进度

下表取自 2026 年 12 月 30 日的验收记录。2.5.0 是开发版本号。工具注册数、测试用例数和通过验收的功能数分别统计。

| 状态 | 项数 | 含义 |
| --- | ---: | --- |
| 已通过 | 37 | 满足该项当时的验收条件 |
| 部分实现 | 40 | 部分步骤可用，仍缺原生写回、实际工况或对照验证 |
| 受阻 | 2 | A21 暂停与续算连续性、A45 自定义模型 SDK 编译与装载仍待验证 |

公开版在 Windows x64、CPython 3.12 下可列出 109 个 MCP 工具。不依赖 EDEM 安装的 710 项测试已通过。加入 10 项本地帮助和解释器检查后，共 720 项通过。本次没有启动求解器，也没有验证真实工况。

从 [79 项功能清单](docs/STATUS.md) 找一个编号，或从 [适合首次贡献的任务](https://github.com/origami3333zz/EDEM-MCP/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) 开始。没有 EDEM 安装也能参与文档、合成数据和离线测试工作。

## 快速开始

开发基线为 Windows x64、独立 CPython 3.12 和 uv。连接工程还需要可用的 Altair EDEM 2024.0、随附 Python 3.8 和 EDEMpy 1.5。先在 PowerShell 中克隆项目。

```powershell
git clone https://github.com/origami3333zz/EDEM-MCP.git
Set-Location EDEM-MCP
```

**仅参与开发**可直接按 [贡献指南](CONTRIBUTING.md) 创建环境并运行离线测试，无需注册 MCP 服务。

**连接本机 EDEM** 时，请先把示例路径换成自己电脑上的实际路径。安装根目录下应同时有 `EDEM` 和 `common`。工作目录要独立于安装目录。

```powershell
$env:EDEM_HOME = 'D:\EDEM2024'
$env:EDEM_WORK = 'D:\EDEM_MCP_Work'
$env:EDEM_PROJECT_ROOTS = 'D:\MyCases'
.\install.ps1 -NoRegister
.\doctor.cmd
```

核对诊断结果中的安装位置、版本、数字签名和 `python_import`。签名异常时请停止原生操作，核实安装来源。检查通过后，按 [配置示例](config.example.toml) 为客户端指定虚拟环境解释器和允许访问的工程目录。重启客户端后先尝试只读请求。

> 调用 edem_doctor 和 edem_capabilities 核对本机版本，再用 edem_inspect_deck 检查我指定的示例工程。列出首帧时刻、颗粒数和缺失字段。不要写入或启动求解。

写入请使用独立副本。启动求解、联机、加载外部组件和清理数据均需单独确认。不要把服务直接暴露给不受信任的客户端。

## 公开版范围

包含服务源码、合成测试、示例参数、教学脚本和功能状态表。个人工程、历史仿真帧、验收机日志、离线依赖包、许可证及厂商软件均不随仓库分发。公开版将教学目录和历史报告路径改为可配置位置，见 [贡献指南](CONTRIBUTING.md)。

本项目为独立开发，未指定开源许可证。欢迎通过 Issue 报告问题、讨论方案或提交 Pull Request。请只提交有权公开的内容。
