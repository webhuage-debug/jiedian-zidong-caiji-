# 桌面版构建

在目标系统及架构对应的 Python 3.12 环境执行。目标为 `windows-x64`、`macos-arm64`、`macos-x64` 或 `linux-x64`。

```text
python -m pip install -r desktop/requirements.txt PyInstaller==6.19.0
python -m unittest discover -s desktop/tests -v
python desktop/packaging/build.py windows-x64
```

结果保存在 `desktop-dist/`。Windows 为 ZIP，macOS 和 Linux 为保留应用权限的 TAR.GZ。每个平台的打包步骤都用临时数据库验证程序能启动、创建窗口并退出。

`codex/node-route` 的更新会触发 GitHub Actions。测试产物位于 Actions 运行记录，发行版可在签名与平台验收后发布到 GitHub Releases。
