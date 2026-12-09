# 节点航线

节点航线是一款免费的本地桌面节点采集工具。用户可以通过图形界面从公开 GitHub 来源采集节点，自动解析和去重，并将结果保存在本机。

## 开发说明

- **桌面程序**使用 Python、PySide6（Qt Widgets）和 SQLite。界面、采集任务和本地数据库分开维护。
- **采集流程**从已启用的公开 GitHub 仓库读取候选文件。节点链接保存在本机，任务日志记录来源、进度和结果。
- **构建与发布**由 GitHub Actions 构建 Windows x64、macOS Apple Silicon、macOS Intel 和 Linux x64。维护者确认版本后，将四个平台的包放到同一条 GitHub Release，并把最新确认版标记为 Latest。 [桌面版开发说明](desktop/README.md) · [构建说明](desktop/packaging/README.md)

## 开发日志

### 2.1.1 · 入口延迟排序

- 点击「入口延迟」表头可切换从低到高和从高到低。没有延迟的节点排在末尾。
- 采集后的自动检测轮次会显示代理确认状态。

### 2.1.0 · 本机入口检测

- 采集完成后自动检测 TCP 入口并记录延迟，已有候选可以直接检测或选中复测。
- 检测前识别系统代理或代理环境变量，允许继续或稍后再测。

### 2.0.0 · 桌面发行版

- 桌面版开始沿用语义化版本号。软件内版本、构建包和 GitHub Release 统一使用 2.0.0。 [发布记录](https://github.com/webhuage-debug/jiedian-zidong-caiji-/releases/tag/v2.0.0)

### R02 · 真实采集与跨平台打包

- 接入内置和自定义公开 GitHub 来源，支持启用、停用和删除来源。
- 解析节点链接、Base64 列表和结构化配置。用指纹去重，结果写入本机 SQLite。
- 验证了真实采集链路和四个平台的打包启动检查。现阶段节点标为「待检测」。 [R02 发布记录](https://github.com/webhuage-debug/jiedian-zidong-caiji-/releases/tag/node-route-r02)

### R01 · Windows 桌面原型

- 建立八个功能页面、常驻可折叠日志和运行中的任务取消。
- 使用示例数据验证多格式导出选择、优选 IP 表格和套用节点的交互，并在 Windows 实测窗口缩放、退出和重启。
