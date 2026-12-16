# 数据来源与适用范围

随仓库分发的是固定区域的派生文件。[数据清单](../engine/data/med.json)记录下载源、时间与 NetCDF 摘要。[完整清单](../engine/manifest.json)还覆盖掩膜和显示图层。风场文件按字节拆成 .part00 和 .part01 存储，启动时按顺序合并并校验原始 SHA-256。运行不需要气象账号或在线瓦片。

| 文件 | 原始来源与处理 | 用途 |
|---|---|---|
| med-wind.nc | [ERA5 single levels](https://doi.org/10.24381/cds.adbb2d47)，经 [Google ARCO ERA5](https://github.com/google-research/arco-era5) 获取。逐小时读取 10m_u_component_of_wind 与 10m_v_component_of_wind，截取区域、转换西经、调整纬度为递增，单位 m/s | 风阻与功率 |
| med-depth.nc | [NOAA ETOPO1，etopo180](https://coastwatch.pfeg.noaa.gov/erddap/griddap/etopo180.html)，截取 altitude，转为 z，海底高程为负，单位 m | 双线性插值，取反得到水深 |
| region.npz | [global-land-mask 1.0.0](https://github.com/toddkarin/global-land-mask)，按原坐标索引裁剪到 29.9–46.1°N、6.1°W–37.1°E，保存陆地布尔值及膨胀后的邻域 | 陆地判定、近岸加密、航时预检 |
| coast.json | [Natural Earth 1:10m Land](https://www.naturalearthdata.com/about/terms-of-use/)，裁剪、简化并生成显示用缓冲带 | 网页与图表底图 |
| depth.png、coverage.png、bounds.json | 由区域水深和风场覆盖范围生成，含显示边界 | 网页叠加图层 |

风场覆盖 30–46°N、6°W–37°E，2025-04-01 00:00 至 04-30 23:00 UTC，720 个时次，65 × 173，间距 0.25°。两分量均未发现非有限值。风场时次以文件坐标为准。只提供 10 m 风，其他高度禁止外推。水深 961 × 2581，间距 1 角分。沿途每 5 m 采样只提高数值检查密度，并未提高原始地形精度。

本数据集不含波浪、洋流、温盐或实时预报。模型未考虑潮汐、交通分道、临时禁航区、碰撞风险和实际操纵限制。显示岸线与掩膜可能有偏差，矩形覆盖范围内也有大量不可航区域。

## 引用

Hersbach et al. (2023), ERA5 hourly data on single levels from 1940 to present. Copernicus Climate Change Service (C3S) Climate Data Store. DOI 10.24381/cds.adbb2d47. Accessed 2026-12-15. [CDS 许可与引用](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels?tab=documentation)标示 CC BY。区域剪裁、坐标转换和格式转换由本项目完成。

Contains modified Copernicus Climate Change Service information 2026. Neither the European Commission nor ECMWF is responsible for any use that may be made of the Copernicus information or data it contains.

Amante, C. and B. W. Eakins (2009), ETOPO1 1 Arc-Minute Global Relief Model. NOAA National Geophysical Data Center. [产品说明](https://www.ncei.noaa.gov/products/etopo-global-relief-model)。地图使用 Natural Earth 公共领域数据。掩膜软件的 MIT 声明见 [licenses](../licenses/global-land-mask-MIT.txt)。
