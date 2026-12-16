#!/usr/bin/env bash
# Run from start.sh. Keep the server alive after the container hook exits.
set -euo pipefail
cd "$(dirname "$0")/.."
log=/tmp/wrt-web.log
port=8765
ready() {
    curl --noproxy '*' -fsS --max-time 3 "http://127.0.0.1:$port/api/defaults" 2>/dev/null |
        grep -Eq '"dataset"[[:space:]]*:[[:space:]]*"med"'
}
show_url() {
    echo "WRT 已就绪，/api/defaults 检查通过。请在 Ports 打开 8765，协议 HTTP，可见性 Private。"
    if [[ -n ${CODESPACE_NAME:-} ]]; then
        echo "https://${CODESPACE_NAME}-$port.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}/"
    fi
}
if ready; then show_url; exit 0; fi
exec 9>web/.startup.lock
flock -w 600 9 || { echo '另一启动任务仍在运行，请检查 /tmp/wrt-web.log'; exit 1; }
if ready; then show_url; exit 0; fi
echo "正在检查依赖和数据。首次启动可能需要几分钟。日志 $log"
if ! bash start.sh setup 2>&1 | tee "$log"; then
    echo "环境准备失败，请查看 $log 末尾的错误。" >&2
    exit 1
fi
nohup setsid .venv/bin/python -u -B web/server.py --port "$port" 9>&- </dev/null >>"$log" 2>&1 &
pid=$!
for ((i=0;i<120;i++)); do
    if ready; then show_url; exit 0; fi
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    sleep 1
done
echo 'WRT 启动失败或超时。以下为最近日志。' >&2
tail -n 35 "$log" >&2
exit 1
