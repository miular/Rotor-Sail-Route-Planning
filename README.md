# Rotor Sail Route Planning

地中海航线规划研究工具 · WRT V1.7 · 固定航速燃油优化

输入起终点、出发时间和船舶参数，系统沿候选航线读取逐小时风场，估算主机功率与油耗，避开模型识别的陆地、浅水和数据缺失区。网页支持地图选点、预检、任务记录、删除和结果打包。也可以通过命令行复现实验。

**项目边界**　当前版本提供未来旋转风筒研究所需的常规动力船基线。尚未计入风筒推力、转子耗电或控制策略，不能据此推算风筒节油率。采用 2025 年 4 月历史数据，仅供研究，不用于实船导航。

![默认算例从西西里岛北侧向西北航行，绕过撒丁岛南端，驶向西班牙东岸](docs/example.png)

## 在浏览器中运行

[在 GitHub Codespaces 中打开](https://codespaces.new/miular/Rotor-Sail-Route-Planning?quickstart=1)

首次启动会自动还原完整的风场文件并校验 SHA-256，无须手工拼接。

- **本机**　Linux 或 Windows 的 WSL2，准备 uv 或带 venv 的 Python 3.10。在项目根目录运行 `bash start.sh`，打开 <http://127.0.0.1:8765/>。首次启动联网安装依赖，内置数据和地图可供后续离线计算。Ctrl+C 停止服务。端口占用时运行 `bash start.sh web --port 8766`。
- **GitHub Codespaces**　仓库启用 Codespaces 后，通过 Code → Codespaces 创建个人环境。容器会尝试自动启动。在 Terminal 运行 `bash start.sh online`，等到“WRT 已就绪”再从 Ports 打开 8765，协议 HTTP，保持 Private。需要 GitHub 账户和可用额度。详见[在线使用说明](docs/HOSTING.md)。

## 复现第一条航线

保持默认值，提交计算并等待“验收通过”。示例从 38.25°N、13.417°E 前往 41.25°N、2.167°E，出发于 2025-04-01 11:11 UTC。服务航速 6 m/s，额定功率 6502 kW，比油耗 167 g/kWh，每步预算 1500 kg，最多 60 步。

| 参考航程 | 航时 | 燃油 | 平均功率 | 到达时间 UTC | 航段 |
|---:|---:|---:|---:|---|---:|
| 1040.136 km | 48.154 h | 39.847 t | 4955.0 kW | 04-03 11:20:16 | 27 |

改变每步燃油预算会同时改变航段长度和候选搜索范围。步长过大可能错过转弯，步长过小可能用完总步数。预检建议只供参考。输入经纬度时西经取负，时间均用 UTC。

## 命令行与验证

```bash
bash start.sh run
bash start.sh test
```

第一条命令执行默认航线。第二条命令重新跑默认航线并做专项测试。自定义配置请复制 `engine/config.json`，再运行 `bash start.sh run --config my-route.json --dataset med`。其中 DEFAULT_ROUTE 顺序为起点纬度、起点经度、终点纬度、终点经度。使用 `--dataset med` 时由程序定位数据。请将自定义配置放在提交范围外。

输出写入 `engine/output/<任务>/`。先看 status.json 的 success，再核对 summary.json 的 arrived 和 validation.passed。网页可下载 results.zip，内含 route.geojson、图表、统计和日志。网页删除会移除对应的本机任务及计算结果，已下载的副本仍由使用者保管。

## 深入阅读

- [计算方法、核心公式与版本改动](docs/METHOD.md)
- [数据范围、处理步骤、来源和许可](docs/DATA.md)
- [测试证据、误差含义与已知限制](docs/VALIDATION.md)
- [上游版本与第三方署名](NOTICE.md)

主要入口为 [web/server.py](web/server.py) 和 [engine/run_local.py](engine/run_local.py)。计算引擎位于 engine，浏览器静态文件位于 web/static。仓库已包含所需 WRT 子集、区域数据和地图，无须克隆其他代码库。
