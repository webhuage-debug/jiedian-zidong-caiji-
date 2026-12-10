# 桌面版构建

在目标系统及架构对应的 Python 3.12 环境执行。目标为 `windows-x64`、`macos-arm64`、`macos-x64` 或 `linux-x64`。

```text
python -m pip install -r desktop/requirements.txt PyInstaller==6.19.0
python -m unittest discover -s desktop/tests -v
python desktop/packaging/build.py windows-x64
```

结果保存在 `desktop-dist/`。Windows 为 ZIP，macOS 和 Linux 为保留应用权限的 TAR.GZ。每个平台的打包步骤都用临时数据库验证程序能启动、创建窗口、初始化 TLS 并退出。请使用标准 CPython 构建，确保随包分发的解释器和 TLS 运行库可独立运行。

打包时从固定版本获取 Noto Sans SC 和许可证并校验 SHA-256。也可以将已获取的 `NotoSansSC.ttf` 和 `NotoSansSC-OFL.txt` 放到同一目录，通过 `--font-assets <目录>` 构建。发行包启动时从本地加载字体。

`codex/node-route` 的更新会触发 GitHub Actions。程序版本定义在 [`node_route/__init__.py`](../node_route/__init__.py)，产物名称采用 `NodeRoute-<版本号>-<平台>`，GitHub Release 标签采用 `v<版本号>`。

维护者确认版本后，使用同一提交的四个平台产物创建发布草稿。手动运行 **Attach verified NodeRoute packages** 将构建包核对并附到草稿，验收后发布为普通 GitHub Release 并设为 Latest。各平台的安装、签名和公证状态写入发布说明。
