# 浏览器访问和部署边界

本机启动即可使用全部计算功能。服务监听 127.0.0.1，界面与 API 同源，单线程队列逐个执行任务。项目依赖 Linux 的文件锁。下载的 ZIP 可包含路径、坐标、船舶参数和运行日志，分享前请检查。

## 个人在线环境

[开发容器配置](../.devcontainer/devcontainer.json)在创建环境时运行安装与校验，容器启动后尝试后台运行网页服务。仓库上传后如已启用 GitHub Codespaces，可从 Code 菜单创建环境。打开 Ports 中的 8765，确认可见性为 Private，在独立浏览器标签页使用。服务只适配本机和当前 Codespace 的标准 app.github.dev 域名。

如果未自动打开，检查 `cat /tmp/wrt-web.log`。若服务未启动，在仓库根目录执行 `bash start.sh`。结束使用后停止 Codespace，删除环境前先保存需要的结果。服务、计算时间和存储受账户额度及组织策略影响。参考 [GitHub 端口转发](https://docs.github.com/en/codespaces/developing-in-a-codespace/forwarding-ports-in-your-codespace)。

已本地模拟标准转发域名的页面与资源请求，并验证错误 Host 被拒绝。云端镜像拉取、端口代理、身份验证和自动启动尚未在真实 Codespace 验证。

## 面向公众的网站

[GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages) 可展示说明与静态算例。在线搜索需要 Python 后端和可写任务目录。现有服务的访问者共享任务列表和删除能力，缺少多用户授权、资源配额和数据过期机制，请保持私有。若后续公开提供计算，先部署独立 API 和受限工作进程，增加身份验证、任务归属校验、队列限制、超时及结果清理。
