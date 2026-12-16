# 浏览器访问和部署边界

本机启动即可使用全部计算功能。服务监听 127.0.0.1，界面与 API 同源，单线程队列逐个执行任务。项目依赖 Linux 的文件锁。下载的 ZIP 可包含路径、坐标、船舶参数和运行日志，分享前请检查。

## 个人在线环境

[开发容器配置](../.devcontainer/devcontainer.json)在容器启动时执行 `bash start.sh online`。它检查依赖、合并风场、校验数据，在后台启动服务并请求 /api/defaults。端口出现在列表中时，服务可能还没有准备好。

1. 在仓库 Code → Codespaces 创建或打开个人环境。已有旧版环境可在仓库根目录执行以下命令。无需删除现有任务。

   ```bash
   git pull --ff-only origin main && bash start.sh online
   ```
2. 等待终端显示“WRT 已就绪”。重复运行该启动命令将检测已有服务。
3. 在 Ports 右键 8765，确保 Change Port Protocol 为 HTTP，Port Visibility 为 Private。点击 Open in Browser。浏览器访问 GitHub 的外部地址仍然使用 HTTPS。
4. 用完后在 [Codespaces 列表](https://github.com/codespaces) 停止实例。计算与存储受账户额度限制。

### 502 Bad Gateway

在 Codespaces 的 Terminal 中运行以下命令，检查容器内后端和启动日志。

```bash
curl --noproxy '*' -sS -o /dev/null -w 'HTTP %{http_code}\n' http://127.0.0.1:8765/api/defaults
tail -n 30 /tmp/wrt-web.log
```

- 返回 200 时，检查端口协议和转发。可停止 8765 的转发，再用 Forward a Port 添加 8765，通过当前环境的 Ports 重新打开页面。
- 返回 000 或连接被拒绝时，重新运行 `bash start.sh online`，根据终端中的安装、校验或端口错误处理。不要将端口改为 Public。
- 缺少 Python 3.10 或容器处于恢复模式时，先检查容器创建日志。更新配置后若需重建，先保存未提交的工作与结果，再使用命令面板中的 Codespaces: Rebuild Container。

[GitHub 端口转发说明](https://docs.github.com/en/codespaces/developing-in-a-codespace/forwarding-ports-in-your-codespace)。本地已模拟标准转发域名，云端端口代理与身份验证仍需在实际实例确认。

## 面向公众的网站

[GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages) 可展示说明与静态算例。在线搜索需要 Python 后端和可写任务目录。现有服务的访问者共享任务列表和删除能力，缺少多用户授权、资源配额和数据过期机制，请保持私有。若后续公开提供计算，先部署独立 API 和受限工作进程，增加身份验证、任务归属校验、队列限制、超时及结果清理。
