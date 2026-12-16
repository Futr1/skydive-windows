# skydive-windows版

用中文语音或文字操作 Windows 桌面。你可以说“用计算器计算 3 加 2”，也可以让助手打开音乐软件、搜索歌曲并播放。助手通过 Windows 辅助功能接口读取标准控件，遇到自绘界面时，结合截图和千问模型规划点击、输入及后续操作。

**启动前请收起敏感窗口。** 默认启动后进入自动值守，监听默认麦克风并检查整个主屏。按两次 Esc 可中止当前操作。要结束值守，请在面板暂停或从系统托盘退出。最小化后仍会运行。

[操作指南](clients/windows/desktop/README.md) · [桌面端源码](clients/windows/desktop/) · [MIT 许可证](LICENSE)

## 运行方式

| 功能 | 如何使用 |
| --- | --- |
| 智能操作 | 输入完整任务，按 Ctrl + Enter 提交。目标应用尽量放在主屏。 |
| 语音值守 | 本地 Vosk 识别中文语音。说“暂停值守”可以暂停。 |
| 实时对话 | 在面板选择实时对话并确认分享，用语音询问当前画面。 |
| 只读或限定应用 | 在高级设置中选择范围和操作模式。 |

任务遇到遮挡、窗口移动或短暂失焦时会重新检查画面。请留意授权提示，只有在理解任务范围时才允许接管键鼠。受保护窗口、管理员权限、会员限制和高速游戏场景都可能影响结果。

## 从源码安装

建议使用 Windows 11 x64、Conda 和 Python 3.13。以下命令在 PowerShell 中运行。需要 Git 和支持 Tk 的 Python 环境。

~~~powershell
git clone https://github.com/Futr1/skydive-windows.git
Set-Location skydive-windows
conda create -n skydive -c conda-forge python=3.13 pip tk -y
conda activate skydive
python -m pip install . sounddevice==0.5.3 vosk==0.3.45 uiautomation==2.0.29 comtypes==1.5.0
~~~

安装本地中文语音识别模型。解压后模型目录应为 skydive 环境下的 models/vosk-model-small-cn-0.22。

~~~powershell
$modelDir = Join-Path $env:CONDA_PREFIX 'models'
New-Item -ItemType Directory -Force $modelDir | Out-Null
$zip = Join-Path $env:TEMP 'vosk-model-small-cn-0.22.zip'
Invoke-WebRequest 'https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip' -OutFile $zip
Expand-Archive $zip -DestinationPath $modelDir -Force
~~~

后台操作和原生客户端模式还需要 Rust 1.85 或更高版本、Visual Studio C++ 构建工具以及 Windows SDK。在项目根目录运行以下命令。

~~~powershell
cargo install --locked --path clients/windows --bin freefall-windows --root "$env:CONDA_PREFIX\skydive-native"
Copy-Item "$env:CONDA_PREFIX\skydive-native\bin\freefall-windows.exe" "$env:CONDA_PREFIX\Scripts\freefall-windows.exe"
~~~

## 配置百炼并启动

使用阿里云百炼中国内地接入点。主模型为 Qwen3.5-Flash，语音转写和实时对话还需要相应模型的访问权限。下面的输入仅在本次终端会话及其启动的进程中生效。

~~~powershell
$secret = Read-Host '百炼 API Key' -AsSecureString
$env:DASHSCOPE_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
.\skydive-windows.cmd --smoke
.\skydive-windows.cmd
~~~

首次建议打开空白记事本，输入“在记事本里写入今天的测试”，观察窗口是否出现预期文字。以后打开新终端时先激活 skydive 环境并配置密钥。旧版用户仍可沿用环境上一级目录的 api-key.txt。密钥不要放入仓库。

## 数据与费用

- 自动值守在本机比较画面，明显变化时才向百炼提交截图做主动分析，常规检查间隔约一分钟。执行具体任务时可能连续上传多帧画面、任务文字及可访问控件信息。
- 持续监听使用本地识别。按住说话转写和实时对话会发送音频。云端调用可能产生费用。
- 最近任务的阶段日志位于 skydive 环境下的 var/freefall/last-task.log。遇到问题时，请先确认焦点、窗口遮挡、模型权限和网络状态，分享日志前请检查隐私信息。

## 项目来源

本项目基于 [Freefall](https://github.com/walidboulanouar/freefall) 开发，保留上游 MIT 许可和贡献者版权声明。Windows 桌面端新增了中文面板、百炼接入、语音值守和任务恢复。底层 Python 包与原生客户端继续使用上游名称，便于兼容现有组件。其他平台的说明见[上游 README](README.upstream.md)。

