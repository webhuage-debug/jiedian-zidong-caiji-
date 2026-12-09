# 节点航线

节点航线是一款免费的本地桌面节点采集工具。打开软件就能从推荐的公开 GitHub 来源采集节点，自动解析、去重，并把结果保存在本机。

**[下载 R02 测试预发布](https://github.com/webhuage-debug/jiedian-zidong-caiji-/releases/tag/node-route-r02)**

## 下载安装

| 系统 | 下载文件 |
| --- | --- |
| Windows x64 | `NodeRoute-R02-windows-x64.zip` |
| macOS Apple Silicon | `NodeRoute-R02-macos-arm64.tar.gz` |
| macOS Intel | `NodeRoute-R02-macos-x64.tar.gz` |
| Linux x64 | `NodeRoute-R02-linux-x64.tar.gz` |

Windows 用户完整解压后双击 `NodeRoute.exe`。macOS 包供测试使用，分发签名和公证尚待完成。各系统启动说明见 [桌面版文档](desktop/README.md)。

## R02 功能

- 使用推荐来源开始采集，也可添加自己的公开 GitHub 仓库。
- 自动解析节点链接、Base64 列表和结构化配置，去重后写入本地 SQLite。
- 在节点管理里查看候选节点，并从任务记录回看采集日志。

采集结果目前标为「待检测」。真连接检测、Cloudflare 优选和正式导出将逐步接入。

## 源码与构建

[桌面版源码](desktop/) · [构建说明](desktop/packaging/README.md) · [GitHub Actions](https://github.com/webhuage-debug/jiedian-zidong-caiji-/actions)
