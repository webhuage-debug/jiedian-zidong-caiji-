# 本地打包

在目标系统及架构对应的 Python 3.12 环境安装运行和构建依赖。

```text
python -m pip install -r requirements.txt PyInstaller==6.19.0
python -m PyInstaller --noconfirm --windowed --onedir --name NodeRoute main.py
```

Windows x64 输出目录为 `dist/NodeRoute`。压缩时保留启动程序、`_internal`、README 和随附许可证。

同一个启动入口适用于 macOS 和 Linux 的原生 Python/Qt 环境。macOS 在本机对应架构上检查 `.app`，Linux 在目标架构和发行版上检查 Qt 平台插件及系统库。R01 仅在 Windows x64 实测。
