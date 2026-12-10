# 节点航线桌面版

节点航线是本地节点采集与优选工具。第一次启动可以直接使用内置的公开 GitHub 来源，也可以添加 HTTPS 订阅或粘贴分享内容。采集结束后，程序去重入库并从本机检测节点入口。可以在工作台开启自动真连精选，也可以在「节点管理」手动检测。勾选真连通过的节点后，可导出节点链接、Base64 列表或相应客户端支持的 Mihomo、sing-box、Xray 配置。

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

源码运行的真连精选需要将与平台匹配的官方 Xray 可执行文件置于 `desktop/node-route-core`。打包程序在构建阶段校验并随包携带该核心。

## 网络与本机数据

用户启动采集后，程序读取已启用公开仓库在 `api.github.com` 的版本和目录信息，以及 `raw.githubusercontent.com` 上筛选后的文件。单个来源最多读取四个候选文件，单份文件不超过 2 MiB。节点 URI 只写入本机数据库，采集日志显示来源和数量。

启用 HTTPS 订阅后，程序读取用户填写的公网 HTTPS 文件，单份响应不超过 2 MiB。读取时可使用系统配置的 HTTP CONNECT 代理。来源地址保存在本机数据库，列表和日志只显示域名和来源编号。粘贴导入直接解析文本。定时采集默认关闭，开启后在软件运行期间使用上述网络请求。

入口检测仅向候选节点的公网地址及端口尝试 TCP 连接。基本 Hysteria2 使用 UDP，可直接进入真连精选。程序在读取到系统代理或代理环境变量时，会在检测前提示继续或稍后检测。TUN 和 VPN 仍可能影响本机线路。

手动开始真连精选或用户开启采集后自动真连时，程序临时启动绑定到回环地址的 Xray 进程，经候选节点请求 `https://www.gstatic.com/generate_204`。HTTPS 返回 204 时记为通过。开启出口识别后，会经已通过的节点访问 `https://www.cloudflare.com/cdn-cgi/trace`，读取出口公网 IP 和国家或地区。测试配置走进程标准输入，结束后退出进程。支持 VLESS、VMess、Trojan、无插件的 Shadowsocks、SOCKS 和不启用混淆的单端口 Hysteria2，部分传输和配置有限制。导出文件含节点凭据。

点击「检查更新」时，仅访问 GitHub API 查询项目当前正式版本。下载入口打开 GitHub Releases。

Cloudflare 优选使用官方代理网段的本地快照，支持手动导入网段和分线路候选。本机测速对每个候选尝试三次 TCP 连接，记录失败比例和成功连接耗时的中位数。前五个候选使用保留域名校验的 HTTPS 请求从 `speed.cloudflare.com` 各下载 1 MB 样本，通过 CF-Ray 记录本轮处理请求的机房。每轮最多测试 48 个 IP。

节点对照复测只使用 Cloudflare 代理网段内的入口。原节点和优化副本交替测试三次，保留域名、TLS 和原有传输配置。优化版至少通过两次，且通过次数增加，或通过次数相同且耗时中位数至少下降 15 ms 和 10%，才提供优化副本导出。结果保存在本机。

## 构建

GitHub Actions 的 **NodeRoute Desktop** 为 Windows x64、macOS Apple Silicon、macOS Intel 和 Linux x64 生成构建产物。每个作业运行测试并启动一次打包后的程序。
