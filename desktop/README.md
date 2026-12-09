# 节点航线 R01

免费开源本地节点采集与优选工具的桌面原型。八个页面使用示例数据演示采集、去重、真连接复测、入口优选和导出格式选择。

## 启动

Windows 便携包完整解压后，双击 `NodeRoute.exe`。运行时保留同目录的 `_internal`。

源码开发需要 Python 3.12 和 `requirements.txt` 中的依赖。

```text
python -m pip install -r requirements.txt
python main.py
```

原型使用 Qt 提供的应用数据目录保存 SQLite 数据库。开发和测试可用 `--data-dir <目录>` 指定独立目录。

## 目录

- `main.py` 启动入口、跨平台本地数据路径
- `node_route/window.py` 主窗口、页面导航和日志栏
- `node_route/dialogs.py` 导出与套用入口对话框
- `node_route/demo.py` 示例数据、可取消后台任务
- `node_route/storage.py` SQLite 任务记录与设置
- `packaging/` 三个平台的打包说明
