"""VPR V1.2 deterministic trade-decision layer.

Position bands are explicitly UNVALIDATED model-risk defaults relative to a
user's planned maximum allocation, NOT statistical estimates or investment
portfolio optimization. No live orders are placed.
"""
from __future__ import annotations
from math import isfinite

VERSION='1.3.0'


def _valid(x):
    try:
        y=float(x)
        return y if isfinite(y) else None
    except (TypeError,ValueError):
        return None


def _daily_direction(d):
    state=str(d.get('state',''))
    if '向下' in state or '下行结构保留' in state: return 'DOWN'
    if '向上' in state or '上行结构保留' in state: return 'UP'
    if '中性' in state: return 'NEUTRAL'
    if d.get('trend') in ('UP','DOWN','NEUTRAL'): return d['trend']
    return 'UNKNOWN'


def _tactical_direction(t):
    if t.get('trend') in ('UP','DOWN','NEUTRAL'): return t['trend']
    state=str(t.get('state',''))
    if '向下' in state or '下跌趋势' in state:return 'DOWN'
    if '向上' in state or '上涨趋势' in state:return 'UP'
    if '震荡' in state:return 'NEUTRAL'
    return 'UNKNOWN'


def recommend(analysis, *, planned_max_weight_pct=None, current_weight_pct=None,
              risk_budget_pct=.5, execution_slippage_pct=.25, position_cost=None):
    """Attach a rule-based action plan, free of inferred ownership or missing figures.

    planned_max_weight_pct: planned full allocation as % of TOTAL portfolio (optional)
    current_weight_pct: actually held as % of TOTAL portfolio (optional)
    risk_budget_pct: risk budget of TOTAL portfolio (0.5% default)
    Both price and stop may not fill at expected level; gap risk remains.
    """
    if analysis.get('status') in ('DATA_INVALID','DATA_PARTIAL') or 'timeframe_daily' not in analysis:
        return {'status':'INSUFFICIENT','action':'暂不新增风险敞口；无法计算可靠的目标仓位',
                'reason':'行情/周期数据缺失或冲突','target_pct_of_planned_max':None}
    d=analysis.get('timeframe_daily') or {}
    t=analysis.get('timeframe_4h') or analysis.get('timeframe_30m') or {}
    regimes=analysis.get('market_regime') or {}
    rd=(regimes.get('daily') or {}).get('regime')
    rt=(regimes.get('4h') or regimes.get('30m') or {}).get('regime')
    mapping={'LONG':'UP','SHORT':'DOWN','RANGE':'NEUTRAL'}
    if rd in ('DATA_INVALID','DATA_PARTIAL') or rt in ('DATA_INVALID','DATA_PARTIAL'):
        return {'status':'INSUFFICIENT','action':'多空震荡判断数据不足，不生成目标仓位','reason':'行情环境识别数据不足','target_pct_of_planned_max':None}
    daily=mapping.get(rd,_daily_direction(d)); tactical=mapping.get(rt,_tactical_direction(t))
    asset=str(analysis.get('asset_class','EQUITY')).upper()
    tactical_tf='4小时' if asset=='CRYPTO_SPOT' or analysis.get('timeframe_4h') else '30分钟'
    bands={
       ('DOWN','DOWN'):(30,50), ('DOWN','NEUTRAL'):(30,50), ('DOWN','UP'):(40,60),
       ('NEUTRAL','DOWN'):(25,50),('NEUTRAL','NEUTRAL'):(35,60),('NEUTRAL','UP'):(40,65),
       ('UP','DOWN'):(45,70),('UP','NEUTRAL'):(55,75),('UP','UP'):(70,90),
    }
    band=bands.get((daily,tactical))
    current_price=_valid(analysis.get('last_price'))
    if current_price is None:
        current_price=_valid((analysis.get('timeframe_5m') or {}).get('latest',{}).get('close'))
    if current_price is None: current_price=_valid(d.get('close'))
    atr=_valid(d.get('atr20'))
    support=_valid(analysis.get('levels',{}).get('prior_20_day_low'))
    if support is None:
        support=_valid(d.get('prior_20_close_low'))
    stop=None
    if support is not None and atr is not None and atr>0:
        stop=round(support-.15*atr,2)
    if stop is not None and (current_price is None or stop>=current_price or stop<=0):
        stop=None
    planned=_valid(planned_max_weight_pct); held=_valid(current_weight_pct)
    budget=_valid(risk_budget_pct); slip=_valid(execution_slippage_pct)
    if budget is None or not 0<budget<=2: raise ValueError('risk_budget_pct must be within (0,2] percent of portfolio')
    if slip is None or not 0<=slip<=3:raise ValueError('execution_slippage_pct must be 0..3 percent')
    if planned is not None and not 0<planned<=100:raise ValueError('planned_max_weight_pct must be 0..100')
    if held is not None and not 0<=held<=100:raise ValueError('current_weight_pct must be 0..100')
    cap=None; gap=None
    if stop is not None:
        gap=(current_price-stop)/current_price + slip/100
        if gap>0:cap=round(min(100,(budget/100)/gap*100),2)
    ratio= None if planned is None or held is None else held/planned*100
    if band is None:
        action='多周期方向不足，暂不主动增仓；等待高周期确认'
        range_pct=None
    else:
        low,high=band
        range_pct={'min':low,'max':high,'unit':'% of USER-DEFINED planned maximum allocation'}
        if daily=='DOWN':
            action='防守：禁止仅凭5分钟上涨信号增加中期仓位'
        elif daily=='UP' and tactical=='UP':
            action='上升结构保持：持有为主，回踩确认后才考虑加仓'
        else:
            action='中性/分歧：减小主动交易力度，等待高周期共振'
        if ratio is not None:
            if ratio>high+5:
                amount=round(max(0,min(ratio-high,20)),1)
                action+=f'；目前相对满配{ratio:.1f}%，偏高，优先分批减仓（首批不超过满配额度的{amount:.1f}%）'
            elif ratio<low-5:
                if daily=='DOWN':action+=f'；当前相对满配{ratio:.1f}%，低于观察区间，但下行趋势不支持追补'
                else:action+=f'；当前相对满配{ratio:.1f}%，若出现有效回踩和突破确认可分批加仓'
            else:action+='；当前仓位处于研究区间，维持并跟踪触发条件'
        else:action+='；实际加减仓数量需提供现有仓位与计划最大配置'
    notes=[]
    regime_daily=regimes.get('daily') or {}
    regime_tactical=regimes.get('4h') or regimes.get('30m') or {}
    regime_range=regime_daily.get('range') or {}
    if daily=='NEUTRAL':
        pos=regime_range.get('range_position')
        if pos is not None and pos>=.8:
            action+='；震荡上沿：不追价，已有战术仓可研究分批减持'
        elif pos is not None and pos<=.2:
            action+='；震荡下沿：仅在止跌+回收支撑确认后研究小幅战术加仓，严格控制失效价'
        else:
            action+='；震荡中部：优先等待区间边界而不是追逐5分钟信号'
    if daily=='DOWN' and tactical=='UP':
        action+='；高周期空头下的短线反弹不等于中期转多'
    if daily=='UP' and tactical=='DOWN':
        action+='；日线多头里的战术回调，不单凭5分钟转弱砍掉核心仓'
    if daily=='DOWN':notes.append('若日线再次跌破最近20日结构低点并确认，优先向下一区间调整；不要因短线超卖单独加仓')
    if tactical=='DOWN':notes.append(f'若完成的{tactical_tf}K线重新站上EMA20、形成更高低点，才考虑战术仓逐步恢复')
    if daily=='UP' and tactical=='UP':notes.append('若日线破坏主要支撑并连续确认，应降低目标区间；不等5分钟死叉')
    if support is not None:notes.append(f'最近结构参考低点 {support:.2f}；缓冲失效参考价 {stop:.2f}' if stop else f'结构参考低点 {support:.2f}；缺ATR无法计算缓冲')
    if t.get('ema20') is not None:notes.append(f'{tactical_tf} EMA20 {float(t["ema20"]):.2f} 为反弹修复观察位，不是单独的加仓信号')
    if d.get('ema20') is not None:notes.append(f'日线 EMA20 {float(d["ema20"]):.2f} 为中期修复观察位，不是单独的反转确认')
    # Action ladder: only completed higher-timeframe bars can change strategic exposure.
    branches=[]
    if band is not None:
        branches.append({'scenario':'NOW','trigger':'最新已完成日线与'+tactical_tf+'仍保持当前方向',
                        'action':'维持当前研究区间；若用户实际配置超出上沿，单次减持不超过计划满配的20%',
                        'target_pct_of_planned_max':{'min':band[0],'max':band[1]},
                        'max_one_step_change_pct_of_planned_max':20,
                        'invalidation':'高周期方向不再满足本情景；重新计算阶梯'})
    if support is not None:
        lowband=(15,30) if daily=='DOWN' else (25,50)
        branches.append({'scenario':'BREAKDOWN',
                        'trigger':f'完成的日线收盘价跌破最近20日结构低点 {support:.2f}，且随后的日线/高周期反抽无法收复',
                        'action':'逐步降低风险敞口，不使用5分钟单根下影线作为加仓理由',
                        'target_pct_of_planned_max':{'min':lowband[0],'max':lowband[1]},
                        'max_one_step_change_pct_of_planned_max':20,
                        'invalidation':'重新收回该结构位并通过高周期确认'})
    recover=_valid(t.get('ema20'))
    if recover is not None:
        recoveryband=(40,60) if daily=='DOWN' else ((70,90) if daily=='UP' else (45,65))
        branches.append({'scenario':'TACTICAL_RECOVERY',
                        'trigger':f'连续2根已完成{tactical_tf}K线收盘高于EMA20（当前参考 {recover:.2f}），随后回踩形成更高低点',
                        'action':'分批恢复战术仓；不能因为一次5分钟上穿VWAP就执行',
                        'target_pct_of_planned_max':{'min':recoveryband[0],'max':recoveryband[1]},
                        'max_one_step_change_pct_of_planned_max':15,
                        'invalidation':f'{tactical_tf}重新跌破修复结构低点'})
    daily_recover=_valid(d.get('ema20'))
    daily_ema50=_valid(d.get('ema50'))
    if daily_recover is not None and daily_ema50 is not None:
        branches.append({'scenario':'DAILY_REVERSAL',
                        'trigger':f'连续2个完整日线收于EMA20及EMA50两者较高者（当前参考 {max(daily_recover,daily_ema50):.2f}）之上、EMA20开始上行、日线高低点结构转为抬高',
                        'action':'待日线趋势重新确认上行后，才允许把中期配置向70—90%满配提升',
                        'target_pct_of_planned_max':{'min':70,'max':90},
                        'max_one_step_change_pct_of_planned_max':15,
                        'invalidation':'日线修复结构再次遭到破坏'})
    range_playbook=None
    if daily=='NEUTRAL' and regime_range.get('prior_low') is not None and regime_range.get('prior_high') is not None:
        lo=regime_range['prior_low']; hi=regime_range['prior_high']
        range_playbook={'market':'震荡','lower_bound':lo,'upper_bound':hi,
          'price_location':regime_range.get('location'),
          'low_zone_action':'靠近下沿时须出现局部向上反转确认、结构性止跌及可控失效距离；最多先增加计划满配的10%—15%战术仓',
          'high_zone_action':'靠近上沿时不追涨；有仓可考虑分批释放10%—15%满配战术仓，避免误卖核心仓',
          'mid_zone_action':'区间中部优先观望或维持，不为凑交易而开仓',
          'up_break_confirmation':f'两个完整高周期K线收在 {regime_range.get("up_break_trigger")} 上方，且高周期趋势指标向多头改善',
          'down_break_confirmation':f'两个完整高周期K线收在 {regime_range.get("down_break_trigger")} 下方，且高周期趋势指标向空头改善',
          'note':'边界为历史窗口水平，非真实挂单/成交预测；突破确认后重新计算当前环境，禁止直接套用旧仓位'}
    # Always present a conditional bull / bear / range decision tree. These are
    # mutually exclusive live regimes, NOT three independent price forecasts.
    three_scenarios=None
    if regime_range.get('prior_low') is not None and regime_range.get('prior_high') is not None:
        lo=regime_range['prior_low']; hi=regime_range['prior_high']
        uptrigger=regime_range.get('up_break_trigger'); downtrigger=regime_range.get('down_break_trigger')
        three_scenarios={
          'BULL':{'label':'多头情景','trigger':f'日线连续2根完成K线收于 {uptrigger} 之上，且日线分类转为LONG；更高低点得到确认',
                  'action':'只在日线多头确认后分批增加中期仓；其他情况仅可小额战术试仓',
                  'target_pct_of_planned_max':{'min':70,'max':90},'invalidation':f'重新收于当前区间高点 {hi} 下方，重新测算'},
          'BEAR':{'label':'空头情景','trigger':f'日线连续2根完成K线收于 {downtrigger} 之下，且日线分类为SHORT',
                  'action':'现货减仓/持有现金；不自动开空单；持有的杠杆/期权须另行计算风险',
                  'target_pct_of_planned_max':{'min':15,'max':30},'invalidation':f'重新收复当前区间低点 {lo}，重新测算'},
          'RANGE':{'label':'震荡情景','trigger':'价格仍处于当前历史区间附近，且日线环境分类为RANGE；若突破尚未确认则保持观察',
                  'action':'区间上沿谨慎减小战术仓，下沿仅止跌确认后小额加仓，中部不追价；以预先确定的风险预算为硬上限',
                  'target_pct_of_planned_max':{'min':35,'max':60},
                  'invalidation':'连续完整日线突破区间边界且满足趋势强度条件后不再按震荡方案执行'}
        }
    out={'version':VERSION,'status':'CONDITIONAL_PLAN' if band else 'PARTIAL_PLAN',
         'asset_class':asset,'holding_horizon':'3-6 months','daily_direction':daily,
         'market_regime':{'daily':regime_daily.get('label',{'UP':'多头行情','DOWN':'空头行情','NEUTRAL':'震荡行情'}.get(daily,'数据不足')),
                          'tactical':regime_tactical.get('label',{'UP':'多头行情','DOWN':'空头行情','NEUTRAL':'震荡行情'}.get(tactical,'数据不足')),
                          'daily_strength':regime_daily.get('strength'),
                          'tactical_strength':regime_tactical.get('strength'),
                          'daily_bias':regime_daily.get('bias')},
         'range_trade_plan':range_playbook,'three_scenario_playbook':three_scenarios,
         'tactical_direction':tactical,'tactical_timeframe':tactical_tf,
         'suggested_action':action,'target_pct_of_planned_max':range_pct,
         'planned_max_weight_pct_of_total_portfolio':planned,
         'current_weight_pct_of_total_portfolio':held,
         'current_exposure_pct_of_planned_max':round(ratio,2) if ratio is not None else None,
         'risk_budget_pct_of_total_portfolio':budget,
         'price_reference':round(current_price,2) if current_price is not None else None,
         'invalidation_reference':stop,
         'estimated_slippage_pct':slip,
         'implied_risk_to_reference_pct':round(gap*100,2) if gap is not None else None,
         'risk_based_max_weight_pct_of_total_portfolio':cap,
         'next_triggers':notes,'conditional_actions':branches,
         'limitations':['目标仓位区间是待回测的策略参数，不是经验证的胜率最优仓位',
                        '止损/失效价不保证成交；跳空、剧烈波动和滑点可能导致超额损失',
                        '5分钟趋势只用于交易执行；不能独立改变3—6个月中期风险仓位',
                        '未提供现有仓位/满配额度时，不推测实际需要买卖多少单位；未接入交易账户，不执行交易',
                        '空头行情不等于做空建议：现货默认减仓/持有现金，杠杆和衍生品需要另行风险评估',
                        '多空震荡环境为确定性阈值分类，尚未回测，不等于未来上涨、下跌或震荡的概率']}
    if cap is not None and planned is not None:
        out['risk_based_max_pct_of_planned_max']=round(min(100,cap/planned*100),2)
        out['risk_cap_binding']=bool(range_pct and cap<planned*range_pct['max']/100)
        if out['risk_cap_binding']:
            out['suggested_action']+='；风险预算限制比趋势区间更严格，按较低风险上限执行'
    if position_cost is not None:out['position_cost_input']=_valid(position_cost)
    return out
