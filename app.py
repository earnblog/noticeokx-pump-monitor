import streamlit as st
import requests
import time
import json
from datetime import datetime, timezone
from collections import defaultdict

st.set_page_config(page_title="OKX Pump Monitor", page_icon="🚀", layout="wide", initial_sidebar_state="expanded")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600;700&family=Inter:wght@300;400;500;600&display=swap');
html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
.stApp { background: #0a0c10; }
h1, h2, h3 { font-family: 'JetBrains Mono', monospace !important; }
.signal-card {
    background: #111318; border: 1px solid #1a2a1a;
    border-left: 3px solid #00ff88; border-radius: 8px;
    padding: 12px 16px; margin-bottom: 8px;
    font-family: 'JetBrains Mono', monospace; font-size: 12px;
}
.signal-card.contract { border-left-color: #ff6b35; }
.signal-card.dual { border-left-color: #ffcc00; border-left-width: 4px; background: #141208; }
.ai-conclusion {
    margin-top: 8px; padding: 8px 12px;
    background: #0d1520; border: 1px solid #1a3050;
    border-radius: 5px; color: #88aacc; font-size: 12px;
    font-family: 'Inter', sans-serif; line-height: 1.5;
}
.ai-conclusion .risk-high   { color: #ff4466; font-weight: 600; }
.ai-conclusion .risk-med    { color: #ffcc00; font-weight: 600; }
.ai-conclusion .risk-low    { color: #00ff88; font-weight: 600; }
.up { color: #00ff88; font-weight: 600; }
.down { color: #ff4466; font-weight: 600; }
.neutral { color: #666; }
.tag { display:inline-block; padding:1px 7px; border-radius:4px; font-size:10px; font-weight:700;
       font-family:'JetBrains Mono',monospace; }
.tag-spot { background:#0d2a1a; color:#00ff88; border:1px solid #00ff8840; }
.tag-swap { background:#2a1a0d; color:#ff6b35; border:1px solid #ff6b3540; }
.tag-new  { background:#2a0d1a; color:#ff3399; border:1px solid #ff339940; animation:pulse 1.5s ease-in-out 4; }
.tag-dual { background:#2a2200; color:#ffcc00; border:1px solid #ffcc0060; }
.tag-early { background:#0d1a2a; color:#4499ff; border:1px solid #4499ff40; }
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.4} }
[data-testid="stSidebar"] { background:#0d0f14 !important; border-right:1px solid #1e2230; }
[data-testid="stSidebar"] * { color:#ccc !important; }
div[data-testid="metric-container"] { background:#111318; border:1px solid #1e2230; border-radius:8px; padding:12px; }
a.okx-link { color:#4499ff; text-decoration:none; font-size:11px; }
a.okx-link:hover { color:#88bbff; }
.th-row { display:grid; gap:4px; padding:5px 14px 5px 16px; color:#445; font-size:10px;
          font-family:'JetBrains Mono',monospace; font-weight:700; letter-spacing:0.05em; text-transform:uppercase; }
</style>
""", unsafe_allow_html=True)

BASE = "https://www.okx.com/api/v5"
EXCLUDED_BASE = {"BTC", "ETH", "SOL"}
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36", "Accept": "application/json"}

# ── API ───────────────────────────────────────────────────────────────────────
@st.cache_data(ttl=110)
def fetch_tickers(inst_type):
    try:
        r = requests.get(f"{BASE}/market/tickers", params={"instType": inst_type}, headers=HEADERS, timeout=15)
        r.raise_for_status(); return r.json().get("data", [])
    except Exception as e:
        st.warning(f"⚠️ Ticker fetch failed ({inst_type}): {e}"); return []

@st.cache_data(ttl=110)
def fetch_candles(inst_id, bar="1H", limit=26):
    try:
        r = requests.get(f"{BASE}/market/candles", params={"instId": inst_id, "bar": bar, "limit": limit},
                         headers=HEADERS, timeout=10)
        r.raise_for_status(); return r.json().get("data", [])
    except Exception: return []

@st.cache_data(ttl=110)
def fetch_funding_rate(inst_id):
    try:
        r = requests.get(f"{BASE}/public/funding-rate", params={"instId": inst_id}, headers=HEADERS, timeout=8)
        r.raise_for_status(); data = r.json().get("data", []); return data[0] if data else {}
    except Exception: return {}

@st.cache_data(ttl=110)
def fetch_open_interest(inst_id):
    try:
        ccy = inst_id.replace("-USDT-SWAP", "")
        r = requests.get(f"{BASE}/rubik/stat/contracts/open-interest-volume",
                         params={"ccy": ccy, "period": "1H"}, headers=HEADERS, timeout=8)
        r.raise_for_status(); data = r.json().get("data", [])
        if len(data) >= 2:
            oi_now, oi_prev = float(data[0][1]), float(data[1][1])
            return {"oi": oi_now, "oi_chg": (oi_now - oi_prev) / oi_prev * 100 if oi_prev else 0}
        return {}
    except Exception: return {}

@st.cache_data(ttl=110)
def fetch_trades(inst_id, limit=100):
    try:
        r = requests.get(f"{BASE}/market/trades", params={"instId": inst_id, "limit": limit},
                         headers=HEADERS, timeout=8)
        r.raise_for_status(); return r.json().get("data", [])
    except Exception: return []

# ── Compute ───────────────────────────────────────────────────────────────────
def vol_ratio(inst_id, bar="15m"):
    candles = fetch_candles(inst_id, bar=bar, limit=26)
    if len(candles) < 25: return None
    cur = float(candles[0][5])
    avg = sum(float(c[5]) for c in candles[1:25]) / 24
    return cur / avg if avg else None

def vol_ratio_5m(inst_id):
    """5m加速度检测：当前5m vs 过去12根5m均量"""
    candles = fetch_candles(inst_id, bar="5m", limit=14)
    if len(candles) < 13: return None
    cur = float(candles[0][5])
    avg = sum(float(c[5]) for c in candles[1:13]) / 12
    return cur / avg if avg else None

def pct_change(candles, idx_open=1, idx_close=0):
    if not candles or len(candles) <= max(idx_open, idx_close): return None
    o = float(candles[idx_open][1]); c = float(candles[idx_close][4])
    return (c - o) / o * 100 if o else None

def large_order_ratio(inst_id, last_price):
    trades = fetch_trades(inst_id, 100)
    if not trades: return {}
    sizes = [float(t["sz"]) * last_price for t in trades]
    if not sizes: return {}
    threshold = sorted(sizes, reverse=True)[max(0, len(sizes) // 5)]
    buy_vol  = sum(float(t["sz"]) * last_price for t in trades if t["side"] == "buy"  and float(t["sz"]) * last_price >= threshold)
    sell_vol = sum(float(t["sz"]) * last_price for t in trades if t["side"] == "sell" and float(t["sz"]) * last_price >= threshold)
    total = buy_vol + sell_vol
    return {"buy_pct": buy_vol / total * 100, "sell_pct": sell_vol / total * 100} if total else {}

def signal_score(vol_r, pct_1h, pct_15m, oi_chg, fr, is_early):
    score = 0
    if vol_r:   score += min(40, int((vol_r / 10) * 40))
    score += min(30, int((pct_1h / 10) * 30))
    score += min(15, int((pct_15m / 5) * 15))
    if oi_chg and oi_chg > 5: score += min(10, int(oi_chg / 2))
    if fr and fr > 0.05: score += 5
    if is_early: score = min(100, score + 10)   # 早期信号加分
    return min(100, score)

# ── Rule-based conclusion engine (free, no API needed) ────────────────────────
def generate_ai_conclusion(s):
    """Generate a structured conclusion based on data rules."""
    parts = []
    risk_score = 0

    # ── 启动阶段判断 ──────────────────────────────────────────────────────────
    p4h  = s.get("pct_4h",  0) or 0
    p24h = s.get("pct_24h", 0) or 0
    p1h  = s.get("pct_1h",  0) or 0
    p15m = s.get("pct_15m", 0) or 0

    if s.get("is_early"):
        parts.append("🔵 5m刚开始放量，可能处于启动初期")
        risk_score -= 1
    elif abs(p4h) < 3 and abs(p24h) < 5:
        parts.append("行情刚启动，24H涨幅不大，属于早中期信号")
    elif p4h >= 10:
        parts.append(f"4H已涨{p4h:.1f}%，行情启动较早，当前处于拉升中段或末段")
        risk_score += 2
    elif p24h >= 20:
        parts.append(f"24H累计涨幅{p24h:.1f}%，涨幅较大，需注意回调风险")
        risk_score += 2
    else:
        parts.append(f"1H涨{p1h:.1f}%，行情处于启动阶段")

    # ── 资金性质判断 ──────────────────────────────────────────────────────────
    buy_pct  = s.get("buy_pct")
    sell_pct = s.get("sell_pct")
    oi_chg   = s.get("oi_chg")
    fr       = s.get("funding_rate")
    is_swap  = s["type"] == "SWAP"

    if buy_pct is not None:
        if buy_pct >= 70:
            parts.append(f"大单买方占{buy_pct:.0f}%，主动买盘强势")
        elif buy_pct >= 55:
            parts.append(f"大单买方占{buy_pct:.0f}%，买盘略占优")
        elif sell_pct and sell_pct >= 60:
            parts.append(f"大单卖方占{sell_pct:.0f}%，警惕出货拉高")
            risk_score += 2

    if is_swap:
        if oi_chg is not None:
            if oi_chg >= 10:
                parts.append(f"OI+{oi_chg:.1f}%，大量新资金开仓进场")
                risk_score -= 1
            elif oi_chg >= 3:
                parts.append(f"OI+{oi_chg:.1f}%，合约仓位小幅增加")
            elif oi_chg < -5:
                parts.append(f"OI{oi_chg:.1f}%，仓位减少，可能是多头平仓拉升")
                risk_score += 1
        if fr is not None:
            if fr > 0.1:
                parts.append(f"资金费率{fr:+.3f}%偏高，多头过热")
                risk_score += 1
            elif fr < -0.05:
                parts.append(f"资金费率{fr:+.3f}%为负，空头承压，有逼空可能")
                risk_score -= 1

    # ── 双线共振 ──────────────────────────────────────────────────────────────
    if s.get("is_dual"):
        parts.append("现货+合约同时触发，信号强度高")
        risk_score -= 1

    # ── 位置风险 ──────────────────────────────────────────────────────────────
    dist = s.get("dist_from_high", 0) or 0
    vr   = s.get("vol_ratio", 0) or 0

    if dist < 1:
        parts.append(f"价格已接近24H高点，追高空间有限")
        risk_score += 2
    elif dist < 3:
        parts.append(f"距24H高点{dist:.1f}%，仍有一定空间")
    else:
        parts.append(f"距24H高点{dist:.1f}%，位置相对安全")
        risk_score -= 1

    if vr >= 8:
        parts.append(f"放量{vr:.1f}x极度放大，注意量价背离风险")
        risk_score += 1

    # ── 风险等级 ──────────────────────────────────────────────────────────────
    if risk_score <= -1:
        risk_tag = '<span class="risk-low">【低风险，信号较强】</span>'
    elif risk_score <= 1:
        risk_tag = '<span class="risk-med">【中风险，注意仓位】</span>'
    else:
        risk_tag = '<span class="risk-high">【高风险，追高谨慎】</span>'

    conclusion = "。".join(parts) + "。" + risk_tag
    return conclusion

# ── Scan ──────────────────────────────────────────────────────────────────────
def scan_signals(vol_threshold, min_vol_usdt):
    signals = []
    now_str = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    for inst_type in ["SPOT", "SWAP"]:
        tickers = fetch_tickers(inst_type)
        suffix = "-USDT" if inst_type == "SPOT" else "-USDT-SWAP"
        candidates = [
            t for t in tickers
            if t["instId"].endswith(suffix)
            and t["instId"].replace(suffix, "") not in EXCLUDED_BASE
            and float(t.get("volCcy24h") or 0) * float(t.get("last") or 1) >= min_vol_usdt
        ]
        for t in candidates:
            inst_id = t["instId"]
            last = float(t.get("last", 0))
            if last == 0: continue

            high24h      = float(t.get("high24h")  or last)
            low24h       = float(t.get("low24h")   or last)
            open24h      = float(t.get("open24h")  or last)
            vol_usdt_24h = float(t.get("volCcy24h") or 0) * last
            pct_24h      = (last - open24h) / open24h * 100 if open24h else 0
            dist_from_high = (high24h - last) / high24h * 100 if high24h else 0

            c15m = fetch_candles(inst_id, bar="15m", limit=26)
            c1h  = fetch_candles(inst_id, bar="1H",  limit=26)
            c4h  = fetch_candles(inst_id, bar="4H",  limit=3)

            p15m = pct_change(c15m) or 0
            p1h  = pct_change(c1h)  or 0
            p4h  = pct_change(c4h)  or 0

            # 主触发：15m为主
            vr15m = vol_ratio(inst_id, "15m")
            vr1h  = vol_ratio(inst_id, "1H")

            vol_ok_15m = vr15m is not None and vr15m >= vol_threshold
            vol_ok_1h  = vr1h  is not None and vr1h  >= vol_threshold
            price_ok_15m = p15m >= 2.0
            price_ok_1h  = p1h  >= 3.0

            triggered = (vol_ok_15m and price_ok_15m) or (vol_ok_1h and price_ok_1h)
            if not triggered: continue

            best_vr = vr15m if (vol_ok_15m and price_ok_15m) else vr1h

            # 早期信号：5m刚开始放量（5m放量≥阈值，但15m还没到阈值）
            vr5m = vol_ratio_5m(inst_id)
            is_early = (vr5m is not None and vr5m >= vol_threshold
                        and (vr15m is None or vr15m < vol_threshold * 0.8))

            fr, oi_chg = None, None
            if inst_type == "SWAP":
                fr_data  = fetch_funding_rate(inst_id)
                fr = float(fr_data.get("fundingRate", 0)) * 100 if fr_data else None
                oi_data  = fetch_open_interest(inst_id)
                oi_chg   = oi_data.get("oi_chg")

            lo   = large_order_ratio(inst_id, last)
            score = signal_score(best_vr or 0, p1h, p15m, oi_chg, fr, is_early)
            okx_url = (f"https://www.okx.com/trade-spot/{inst_id.lower()}" if inst_type == "SPOT"
                       else f"https://www.okx.com/trade-swap/{inst_id.lower()}")

            signals.append({
                "type": inst_type, "inst_id": inst_id,
                "symbol": inst_id.replace("-USDT-SWAP", "").replace("-USDT", ""),
                "price": last, "high24h": high24h, "low24h": low24h,
                "pct_15m": p15m, "pct_1h": p1h, "pct_4h": p4h, "pct_24h": pct_24h,
                "vol_ratio": best_vr, "vol_ratio_5m": vr5m, "vol_usdt_24h": vol_usdt_24h,
                "dist_from_high": dist_from_high,
                "funding_rate": fr, "oi_chg": oi_chg,
                "buy_pct": lo.get("buy_pct"), "sell_pct": lo.get("sell_pct"),
                "score": score, "is_early": is_early,
                "okx_url": okx_url, "detected_at": now_str,
                "trigger_count": 1, "ai_conclusion": None,
            })
    return signals

# ── Format ────────────────────────────────────────────────────────────────────
def fmt_pct(v, bold=False):
    if v is None: return '<span class="neutral">—</span>'
    s = "+" if v >= 0 else ""; c = "up" if v >= 0 else "down"
    w = "font-weight:700;" if bold else ""
    return f'<span class="{c}" style="{w}">{s}{v:.2f}%</span>'

def fmt_vol(v):
    if v is None: return '<span class="neutral">—</span>'
    if v >= 1e8: return f'<span style="color:#ccc">${v/1e8:.1f}亿</span>'
    if v >= 1e6: return f'<span style="color:#ccc">${v/1e6:.1f}M</span>'
    return f'<span style="color:#ccc">${v/1e3:.0f}K</span>'

def fmt_ratio(v):
    if v is None: return '<span class="neutral">—</span>'
    c = "up" if v >= 5 else ("neutral" if v >= 2 else "down")
    return f'<span class="{c}">{v:.1f}x</span>'

def fmt_fr(v):
    if v is None: return '<span class="neutral">—</span>'
    c = "up" if v > 0.05 else ("down" if v < -0.05 else "neutral")
    return f'<span class="{c}">{v:+.4f}%</span>'

def fmt_oi(v):
    if v is None: return '<span class="neutral">—</span>'
    c = "up" if v > 5 else ("down" if v < -5 else "neutral")
    return f'<span class="{c}">{v:+.1f}%</span>'

def fmt_score(v):
    w = max(4, min(40, int(v * 0.4)))
    col = "#00ff88" if v >= 70 else ("#ffcc00" if v >= 40 else "#ff6b35")
    return (f'<span style="display:inline-block;width:{w}px;height:6px;border-radius:3px;'
            f'background:{col};vertical-align:middle;margin-right:4px;"></span>'
            f'<span style="color:{col};font-weight:700;">{v}</span>')

def fmt_orders(buy, sell):
    if buy is None: return '<span class="neutral">—</span>'
    c = "#00ff88" if buy > 60 else ("#ffcc00" if buy > 45 else "#ff4466")
    return f'<span style="color:{c}">买{buy:.0f}%</span><span class="neutral">/</span><span style="color:#ff4466">卖{sell:.0f}%</span>'

def fmt_dist(v):
    if v is None: return '<span class="neutral">—</span>'
    c = "up" if v < 2 else ("neutral" if v < 5 else "down")
    return f'<span class="{c}">距高-{v:.1f}%</span>'

# ── Session state ─────────────────────────────────────────────────────────────
for k, v in [("all_signals", []), ("last_scan", None), ("scan_count", 0),
             ("trigger_counts", defaultdict(int)), ("ai_cache", {})]:
    if k not in st.session_state: st.session_state[k] = v

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("### ⚙️ 参数设置")
    vol_threshold = st.slider("放量倍数阈值", 1.0, 10.0, 5.0, 0.5, help="当前K线 ÷ 过去均量")
    min_vol_m     = st.slider("最低日成交额 (百万USDT)", 5, 100, 10, 5)
    min_vol_usdt  = min_vol_m * 1_000_000
    st.markdown("---")
    st.markdown("### 📋 过滤器")
    show_spot        = st.checkbox("显示现货", value=True)
    show_swap        = st.checkbox("显示合约", value=True)
    only_dual        = st.checkbox("只看双线共振 🔥", value=False)
    only_early       = st.checkbox("只看早期信号 🔵", value=False)
    min_pct_filter   = st.slider("最低1H涨幅", 0.0, 10.0, 0.0, 0.5)
    min_score_filter = st.slider("最低信号强度", 0, 100, 0, 5)
    sort_by          = st.selectbox("排序", ["信号强度", "放量倍数", "1H涨幅", "24H涨幅", "发现时间"])
    st.markdown("---")
    st.markdown("### 🔄 扫描控制")
    auto_refresh = st.checkbox("自动刷新 (2分钟)", value=False)
    if st.button("🔍 立即扫描", use_container_width=True, type="primary"):
        st.cache_data.clear()
        with st.spinner("扫描中，请稍候..."):
            new_sigs = scan_signals(vol_threshold, min_vol_usdt)
            existing_ids = {s["inst_id"] for s in st.session_state.all_signals}
            for s in new_sigs:
                s["is_new"] = s["inst_id"] not in existing_ids
                st.session_state.trigger_counts[s["inst_id"]] += 1
                s["trigger_count"] = st.session_state.trigger_counts[s["inst_id"]]
                s["ai_conclusion"] = st.session_state.ai_cache.get(s["inst_id"])
            existing_map = {s["inst_id"]: s for s in st.session_state.all_signals}
            for s in new_sigs: existing_map[s["inst_id"]] = s
            st.session_state.all_signals = list(existing_map.values())
            st.session_state.last_scan = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            st.session_state.scan_count += 1
    if st.button("🗑️ 清空记录", use_container_width=True):
        st.session_state.all_signals = []
        st.session_state.scan_count = 0
        st.session_state.trigger_counts = defaultdict(int)
        st.session_state.ai_cache = {}
    st.markdown("---")
    if st.session_state.last_scan:
        st.caption(f"上次扫描: {st.session_state.last_scan}")
        st.caption(f"累计扫描: {st.session_state.scan_count} 次")

if auto_refresh:
    time.sleep(120)
    st.cache_data.clear()
    new_sigs = scan_signals(vol_threshold, min_vol_usdt)
    existing_ids = {s["inst_id"] for s in st.session_state.all_signals}
    for s in new_sigs:
        s["is_new"] = s["inst_id"] not in existing_ids
        st.session_state.trigger_counts[s["inst_id"]] += 1
        s["trigger_count"] = st.session_state.trigger_counts[s["inst_id"]]
        s["ai_conclusion"] = st.session_state.ai_cache.get(s["inst_id"])
    existing_map = {s["inst_id"]: s for s in st.session_state.all_signals}
    for s in new_sigs: existing_map[s["inst_id"]] = s
    st.session_state.all_signals = list(existing_map.values())
    st.session_state.last_scan = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    st.session_state.scan_count += 1
    st.rerun()

# ── Header ────────────────────────────────────────────────────────────────────
st.markdown("""
<h1 style='font-family:JetBrains Mono,monospace;font-size:26px;color:#00ff88;margin-bottom:2px;'>
🚀 OKX Pump Monitor
</h1>
<p style='color:#445;font-size:12px;margin-top:0;font-family:JetBrains Mono,monospace;'>
山寨币放量拉升实时监控 · 排除 BTC / ETH / SOL · 15m为主触发 + 5m早期预警
</p>
""", unsafe_allow_html=True)

# ── Filter & sort ─────────────────────────────────────────────────────────────
all_sigs  = st.session_state.all_signals
spot_syms = {s["symbol"] for s in all_sigs if s["type"] == "SPOT"}
swap_syms = {s["symbol"] for s in all_sigs if s["type"] == "SWAP"}
dual_syms = spot_syms & swap_syms

filtered = []
for s in all_sigs:
    if not show_spot and s["type"] == "SPOT": continue
    if not show_swap and s["type"] == "SWAP": continue
    if only_dual  and s["symbol"] not in dual_syms: continue
    if only_early and not s.get("is_early"): continue
    if s["pct_1h"] < min_pct_filter: continue
    if s["score"]  < min_score_filter: continue
    s["is_dual"] = s["symbol"] in dual_syms
    filtered.append(s)

sort_key_map = {
    "信号强度": lambda x: x.get("score", 0),
    "放量倍数": lambda x: x.get("vol_ratio") or 0,
    "1H涨幅":  lambda x: x.get("pct_1h", 0),
    "24H涨幅": lambda x: x.get("pct_24h", 0),
    "发现时间": lambda x: x.get("detected_at", ""),
}
filtered.sort(key=sort_key_map[sort_by], reverse=True)

# ── Stats ─────────────────────────────────────────────────────────────────────
c1, c2, c3, c4, c5, c6 = st.columns(6)
with c1: st.metric("触发信号", len(filtered))
with c2: st.metric("现货", len([s for s in filtered if s["type"] == "SPOT"]))
with c3: st.metric("合约", len([s for s in filtered if s["type"] == "SWAP"]))
with c4: st.metric("双线共振 🔥", len(dual_syms))
with c5: st.metric("早期预警 🔵", len([s for s in filtered if s.get("is_early")]))
with c6: st.metric("本轮新增", len([s for s in filtered if s.get("is_new")]))

st.markdown("---")

GRID = "90px 58px 52px 110px 66px 66px 66px 66px 56px 70px 80px 72px 68px 95px 70px"

if not filtered:
    st.markdown("""
    <div style='text-align:center;padding:60px;color:#334;font-family:JetBrains Mono,monospace;'>
        <div style='font-size:48px;'>📡</div>
        <div style='margin-top:12px;font-size:14px;'>暂无信号 · 点击左侧「立即扫描」开始监控</div>
    </div>
    """, unsafe_allow_html=True)
else:
    st.markdown(f"""
    <div class="th-row" style="grid-template-columns:{GRID};">
        <span>币种</span><span>类型</span><span>评分</span><span>价格/区间</span>
        <span>15m</span><span>1H</span><span>4H</span><span>24H</span>
        <span>放量</span><span>成交额</span><span>大单方向</span>
        <span>资金费率</span><span>OI变化</span><span>触发/时间</span><span>链接</span>
    </div>
    """, unsafe_allow_html=True)

    for i, s in enumerate(filtered):
        is_new  = s.get("is_new",  False)
        is_dual = s.get("is_dual", False)
        is_early= s.get("is_early",False)
        tc      = s.get("trigger_count", 1)

        row_cls = "signal-card" + (" dual" if is_dual else (" contract" if s["type"] == "SWAP" else ""))
        tag_cls = "tag-swap" if s["type"] == "SWAP" else "tag-spot"
        tag_lbl = "SWAP" if s["type"] == "SWAP" else "SPOT"

        badges = ""
        if is_new:   badges += '<span class="tag tag-new">NEW</span> '
        if is_dual:  badges += '<span class="tag tag-dual">双线🔥</span> '
        if is_early: badges += '<span class="tag tag-early">早期🔵</span> '

        lo  = s.get("low24h",  s["price"])
        hi  = s.get("high24h", s["price"])
        pos = (s["price"] - lo) / (hi - lo) * 100 if hi > lo else 50
        range_bar = (f'<div style="width:55px;height:3px;background:#1e2230;border-radius:2px;'
                     f'margin-top:2px;display:inline-block;vertical-align:middle;">'
                     f'<div style="width:{pos:.0f}%;height:100%;background:#00ff88;border-radius:2px;"></div></div>')

        tc_col = "#ffcc00" if tc >= 3 else ("#ff6b35" if tc >= 2 else "#445")

        # AI conclusion section
        ai_html = ""
        existing_conclusion = s.get("ai_conclusion") or st.session_state.ai_cache.get(s["inst_id"])
        if existing_conclusion:
            ai_html = f'<div class="ai-conclusion">🤖 {existing_conclusion}</div>'

        st.markdown(f"""
        <div class="{row_cls}">
          <div style="display:grid;grid-template-columns:{GRID};gap:4px;align-items:center;">
            <span style="color:#eee;font-weight:700;font-size:13px;">{badges}{s['symbol']}</span>
            <span><span class="tag {tag_cls}">{tag_lbl}</span></span>
            <span>{fmt_score(s['score'])}</span>
            <span style="font-size:11px;">
              <span style="color:#ddd;">${s['price']:,.5g}</span><br>
              {range_bar} {fmt_dist(s.get('dist_from_high'))}
            </span>
            <span>{fmt_pct(s['pct_15m'])}</span>
            <span>{fmt_pct(s['pct_1h'], bold=True)}</span>
            <span>{fmt_pct(s.get('pct_4h'))}</span>
            <span>{fmt_pct(s['pct_24h'])}</span>
            <span>{fmt_ratio(s.get('vol_ratio'))}</span>
            <span>{fmt_vol(s.get('vol_usdt_24h'))}</span>
            <span>{fmt_orders(s.get('buy_pct'), s.get('sell_pct'))}</span>
            <span>{fmt_fr(s.get('funding_rate'))}</span>
            <span>{fmt_oi(s.get('oi_chg'))}</span>
            <span style="font-size:11px;">
              <span style="color:{tc_col};font-weight:700;">{tc}次触发</span><br>
              <span style="color:#334;">{s['detected_at']}</span>
            </span>
            <span><a href="{s['okx_url']}" target="_blank" class="okx-link">📊 K线图</a></span>
          </div>
          {ai_html}
        </div>
        """, unsafe_allow_html=True)

        # AI generate button — outside the HTML block, uses Streamlit native
        btn_col, _ = st.columns([1, 8])
        with btn_col:
            btn_label = "🔄 重新分析" if existing_conclusion else "🤖 AI分析"
            if st.button(btn_label, key=f"ai_{s['inst_id']}_{i}", use_container_width=True):
                with st.spinner(f"正在分析 {s['symbol']}..."):
                    conclusion = generate_ai_conclusion(s)
                    st.session_state.ai_cache[s["inst_id"]] = conclusion
                    # update in all_signals
                    for sig in st.session_state.all_signals:
                        if sig["inst_id"] == s["inst_id"]:
                            sig["ai_conclusion"] = conclusion
                st.rerun()

st.markdown("---")
st.markdown("""
<div style='color:#334;font-size:11px;font-family:JetBrains Mono,monospace;text-align:center;padding:6px;'>
触发: 15m成交量≥均量×N倍 AND 15m涨幅≥2% · 🔵早期=5m刚开始放量 · 🔥双线=现货+合约同时触发 · 数据: OKX公开接口
</div>
""", unsafe_allow_html=True)
