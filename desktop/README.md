# 节点航线 R02

节点航线是本地节点采集与优选工具。R02 已接入公开 GitHub 来源采集。第一次启动可以直接使用内置来源，采集后会去重、保存到本机，并在「节点管理」显示为待检测。真实节点验证、正式导出和 Cloudflare 优选留待后续接入。

## 启动

- Windows 解压便携包并启动 `NodeRoute.exe`，保留同目录的 `_internal`。
- macOS 解压并打开 `NodeRoute.app`。本构建用于测试，分发签名和公证另行验收。
- Linux 解压后运行 `NodeRoute`，保留同目录的 `_internal`。在桌面环境需要系统 Qt 平台插件所依赖的 X11/Wayland 库。

从仓库根目录启动源码需要 Python 3.12。

```text
python -m pip install -r desktop/requirements.txt
python desktop/main.py
```

程序使用应用数据目录存放本机 SQLite。开发测试可指定 `--data-dir <目录>`。

## 网络与本机数据

只在用户启动采集后，读取已启用公开仓库在 `api.github.com` 的版本和目录信息，以及 `raw.githubusercontent.com` 上筛选后的文件。单个来源最多读取四个候选文件，单份文件不超过 2 MiB。节点 URI 只写入本机数据库，采集日志显示来源和数量。

## 构建

GitHub Actions 的 **NodeRoute Desktop** 为 Windows x64、macOS Apple Silicon、macOS Intel 和 Linux x64 生成构建产物。每个作业运行测试并启动一次打包后的程序。
