# 量价分析插件 · VPR 1.3.0

在 Codex 中输入股票、ETF 或加密现货代码，结合成交量和价格，查看不同周期的趋势、突破与反转信号。报告会列出数据时间、信号成立条件、失效价和仓位风险。

| 市场 | 分析周期 | 行情来源 |
| --- | --- | --- |
| 美股、ETF | 日线、30 分钟、5 分钟 | Massive 美股常规时段 K 线，或自备历史数据 |
| BTCUSDT、ETHUSDT、SOLUSDT | 日线、4 小时、5 分钟 | Binance 现货，UTC 全天交易，单一交易所数据 |

## 让 Codex 帮你安装

把下面这段话复制到自己的 Codex 对话里。

> 请从 https://github.com/Jidubiji/volume-price-analysis 安装量价分析插件。添加或更新 jidubiji-vpr 插件市场，安装并启用 volume-price-analysis@jidubiji-vpr。保留已有插件和配置，按插件的 requirements.txt 在独立 Python 环境中安装依赖，运行离线测试，告诉我如何在新对话里调用。无需创建密钥或连接交易账户。

安装后新开对话，选择 **量价分析插件**，然后试试下面的问题。

- 分析 QQQ，按日线、30 分钟和 5 分钟分别给出趋势。哪些突破已确认，哪些还在观察？
- 对比 NVDA 和 INTC 的相对成交量，标出最新一根已完成 K 线的时间、行情来源和缺失项。
- 分析 BTCUSDT 现货，列出多头、空头和震荡三种情景的触发价与失效价。

## 用命令行安装

使用支持 `codex plugin` 的 Codex CLI。首次安装时运行以下两条命令。

```sh
codex plugin marketplace add https://github.com/Jidubiji/volume-price-analysis
codex plugin add volume-price-analysis@jidubiji-vpr
```

已添加过这个市场时，用 `codex plugin marketplace upgrade jidubiji-vpr` 更新目录。运行 `codex plugin list --marketplace jidubiji-vpr` 查看安装和启用状态。

插件安装命令只注册插件。完整计算需要可执行的 Python 环境及[依赖清单](plugins/volume-price-analysis/requirements.txt)。请使用 pandas 2.3.3，本版在 pandas 3.x 上存在时间索引和数据缺口校验问题。

## 行情和账户

- **美股行情**可通过 Massive MCP 连接。首次使用时按客户端提示授权自己的账户，历史分钟线和延迟取决于个人套餐。使用 Python 脚本直接访问 REST API 时，请单独在运行环境配置 `MASSIVE_API_KEY`。请勿把密钥发到聊天中或提交到 GitHub。
- **加密现货**脚本使用 Binance 公开行情接口，无需交易密钥。接口可用性取决于当地网络和服务限制。
- **离线使用**可提供美股 5 分钟与日线 CSV，详见[本地运行说明](plugins/volume-price-analysis/README.md)。行情或计算条件不足时，请先检查 `DATA_PARTIAL`、`DATA_INVALID` 以及数据截止时间。

安装者使用自己的 Codex 账号和额度。仓库不提供付费行情、托管计算、自动盯盘或下单服务。

## 本地运行与验证

已下载源码时，在仓库根目录执行以下命令。示例使用 macOS 或 Linux 和 Python 3.13，离线测试不需要行情账户。

```sh
cd plugins/volume-price-analysis
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s skills/volume-price-analysis/scripts -p 'test_*.py' -v
```

## 如何解读结果

5 分钟反转候选可能与大周期方向相反，请核对确认时间和价格。`RANGE` 也可能出现在趋势转换期。相对满配比例与占组合总权益的比例使用不同分母，若模型的风险上限更低，应以更低的限制为准。仓位参数未经过样本外收益验证，不能直接用于杠杆或衍生品交易。

[量价信号规则](plugins/volume-price-analysis/skills/volume-price-analysis/references/vpr-spec.md) · [行情分类](plugins/volume-price-analysis/skills/volume-price-analysis/references/market-regime.md) · [风险与仓位](plugins/volume-price-analysis/skills/volume-price-analysis/references/trade-decision.md) · [数据接口](plugins/volume-price-analysis/skills/volume-price-analysis/references/data-bridge.md)
