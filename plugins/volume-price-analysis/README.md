# 量价分析插件 V1.3 — 趋势判读 + 仓位决策

在插件目录下执行以下示例。建议使用 Python 3.11 至 3.13，在独立环境中安装依赖。pandas 3.x 会导致本版部分时间索引和缺口检测测试失败。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

## V1.3 新增：多 / 空 / 震荡行情环境

独立 `scripts/market_regime.py`：日线、股票30分钟或币圈4小时、5分钟分别标记 `LONG`（多头）、`SHORT`（空头）、`RANGE`（震荡）、数据不足。核心指标包括 ADX14、EMA20/60、ATR20标准化斜率、历史区间上下沿、当前位置。

`trade_policy.py` 结合上述环境生成「现在的仓位动作」和 **多头 / 空头 / 震荡三情景触发 + 失效 + 仓位区间**。现货空头不是自动放空；震荡行情上沿不追涨，下沿要等止跌确认，中部减少无意义交易。规则阈值未经过样本外优化，不能视为收益概率。

完整规则见 `skills/volume-price-analysis/references/market-regime.md`。新增回归测试覆盖三类趋势、未来数据泄漏、区间位置、数据不全和BTC现货空头边界。

## 核心变化

股票/ETF：输入 `INTC` / `QQQ`，使用 Massive 历史K线和美股常规交易时段。
BTC等加密现货：输入 `BTCUSDT`，使用 Binance **现货** 24x7 K线，UTC日锚定VWAP、同一UTC时间槽RVOL；不再套用美股交易时段。仅支持 `BTCUSDT`、`ETHUSDT`、`SOLUSDT` 通过 `run_crypto.py` 的自动REST入口。其他交易对需要单独开发验证。

每次报告必须**先给交易决策**：当前操作倾向、建议持仓占该资产用户计划满配的百分比、破位减仓与修复加仓条件、风险预算推导的仓位上限、失效价，随后附多周期指标、数据时间戳及不可验证字段。

仓位阶梯只是待历史验证的初始策略规则，不是实际胜率最优权重。没有用户的实际持仓和计划最大配置，只能给相对满配建议，不能编造买卖数量。风险预算默认占总权益0.5%仅作为模型初始值。所有动作需用户自行确认，插件不交易、不自动下单。

## 股票无需CSV（具备Python环境时）

运行前通过自己的密钥管理工具向当前进程提供环境变量 `MASSIVE_API_KEY`。此脚本使用 REST API，需单独配置，无法读取 MCP 的 OAuth 会话。

```bash
python skills/volume-price-analysis/scripts/run_ticker.py INTC \
 --planned-max-weight-pct 20 --current-weight-pct 16 --risk-budget-pct 0.5
```

这里的`planned-max-weight-pct`和`current-weight-pct`均为**占总投资组合**的百分比；它们不是计划满配的相对百分比。不应把真实API Key放入聊天或源码。若环境已设定 `MASSIVE_API_KEY`，不必在命令行重复。

## 加密现货无需CSV（具备Python网络环境时）

```bash
python skills/volume-price-analysis/scripts/run_crypto.py BTCUSDT \
 --planned-max-weight-pct 20 --current-weight-pct 16 --risk-budget-pct 0.5
```

`run_crypto.py` 使用币安公开现货REST接口自动拉取足够历史K线（5分钟、4小时、日线），无须手动导出CSV或API Key。**需要本地执行环境能访问该接口**；被网络/监管限制时不得声称运行成功。BTC日内量价数据仅代表Binance单交易所，不代表整个加密市场。若用户持有永续/杠杆仓位，不可套用现货仓位计算。

## 本地测试

```bash
cd skills/volume-price-analysis/scripts
python -m unittest discover -p 'test_*.py' -v
```

测试覆盖：新增交易仓位计算及风险上限、股票既有结构测试、加密现货24小时K线校验与模拟端到端。模拟数据测试不等于样本外盈利能力验证。

## 实际部署与能力边界

插件内现有Massive MCP是行情服务，**不等于云端Python计算服务**。已打包的行情/计算脚本需要实际可执行的Python环境；ChatGPT内不保证自动触发它们。加密现货的Binance连接在 ChatGPT 可用时依赖用户已连接的行情工具，否则需要可访问Binance REST的计算运行时。未完成全天候云端运算服务、交易接口、自动风控、持久化及历史回测。缺数据时必须降级，而非编造仓位信号。

## 使用自己的美股历史数据

在本目录准备两份 CSV 文件，采用一致的复权口径。建议提供至少 25 个交易日的常规时段 5 分钟线和 90 个交易日的日线。

- `intraday.csv` 的列为 `timestamp,open,high,low,close,volume,vwap`。时间戳采用带 UTC 偏移量的 K 线起始时间或 Unix 毫秒数，VWAP 为每根 K 线自身的成交量加权均价。
- `daily.csv` 的列为 `date,open,high,low,close,volume`。日期按美股交易日填写，格式为 `YYYY-MM-DD`。

```sh
python skills/volume-price-analysis/scripts/vpr_engine.py --ticker QQQ \
  --intraday intraday.csv --daily daily.csv --output result.json
```

历史回放可用 `--as-of` 指定带时区的截止时间。请核对输出的交易日和缺失字段。模拟数据和离线测试仅用于检查程序行为。
