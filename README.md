# OKX Pump Monitor 🚀

实时监控 OKX 山寨币放量拉升信号。

## 功能

- 同时扫描现货 + 永续合约
- 排除 BTC / ETH / SOL，专注山寨
- 触发条件：成交量放大 5~10x（可调）+ 短时间涨幅超阈值
- 显示：价格、15m/1H/4H/24H 涨幅、成交量倍数、资金费率、OI 变化
- 历史信号全保留，新信号标注 NEW

## 部署到 Streamlit Cloud

1. 新建 GitHub 仓库（例如 `okx-pump-monitor`）
2. 上传 `app.py` 和 `requirements.txt` 到仓库根目录
3. 访问 [share.streamlit.io](https://share.streamlit.io)
4. New app → 选择你的仓库 → Main file path: `app.py`
5. Deploy！

## 本地运行

```bash
pip install -r requirements.txt
streamlit run app.py
```

## 参数说明

| 参数 | 默认值 | 说明 |
|------|--------|------|
| 放量倍数阈值 | 5x | 当前K线成交量 ÷ 过去24根均量 |
| 最低日成交额 | 1000万 USDT | 过滤冷门币 |
| 扫描频率 | 手动 / 自动2分钟 | 侧边栏切换 |

## 触发逻辑

```
(成交量 ≥ 均量 × N倍) AND (1H涨幅 ≥ 3% OR 15m涨幅 ≥ 2%)
```
