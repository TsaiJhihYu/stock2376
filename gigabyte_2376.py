#!/usr/bin/env python3
"""技嘉 2376 收盤分析，輸出 index.html 網頁。"""
import csv, json, ssl, time, urllib.request
from datetime import date, timedelta
from pathlib import Path

STOCK = "2376"
BASE = "https://www.twse.com.tw/rwd/zh"
DIR = Path(__file__).resolve().parent

CTX = ssl.create_default_context()
CTX.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)  # 證交所憑證在新版 Python 可能被擋

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
        data = json.load(r)
    time.sleep(3)  # 抓太快會被證交所暫時封鎖
    return data

def num(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None

def prices(months=7):
    rows, d = [], date.today().replace(day=1)
    for _ in range(months):
        j = get(f"{BASE}/afterTrading/STOCK_DAY?date={d:%Y%m%d}&stockNo={STOCK}&response=json")
        month = []
        for r in j.get("data", []):
            v, h, l, c = num(r[1]), num(r[4]), num(r[5]), num(r[6])
            if None not in (v, h, l, c):
                month.append((r[0], v, h, l, c))
        rows = month + rows
        d = (d - timedelta(days=1)).replace(day=1)
    return rows

def chips(dates):
    """近幾個交易日外資、投信買賣超（張）"""
    foreign = trust = 0
    for roc in dates:
        y, m, d = roc.strip().split("/")
        j = get(f"{BASE}/fund/T86?date={int(y)+1911}{m}{d}&selectType=ALLBUT0999&response=json")
        if j.get("stat") != "OK":
            raise RuntimeError(f"{roc} 法人資料尚未公布")
        f = j["fields"]
        row = next(r for r in j["data"] if r[0].strip() == STOCK)
        foreign += num(row[f.index("外陸資買賣超股數(不含外資自營商)")]) / 1000
        trust += num(row[f.index("投信買賣超股數")]) / 1000
    return foreign, trust

def mean(x):
    return sum(x) / len(x)

def ema(x, n):
    out = [x[0]]
    for v in x[1:]:
        out.append(out[-1] + 2 / (n + 1) * (v - out[-1]))
    return out

def technical(rows):
    """回傳 [(名稱, 分數, 說明)]，分數 +1 偏多、-1 偏空、0 中性"""
    vol = [r[1] for r in rows]
    c = [r[4] for r in rows]
    sign = lambda x: (x > 0) - (x < 0)
    ma5, ma20 = mean(c[-5:]), mean(c[-20:])
    dif = [a - b for a, b in zip(ema(c, 12), ema(c, 26))]
    osc = dif[-1] - ema(dif, 9)[-1]
    diff = [b - a for a, b in zip(c, c[1:])]
    up = down = 0
    for i, x in enumerate(diff):
        n = min(i + 1, 14)
        up += (max(x, 0) - up) / n
        down += (max(-x, 0) - down) / n
    rsi = 100 * up / (up + down) if up + down else 50
    k = d = 50
    for i in range(8, len(rows)):
        hi = max(r[2] for r in rows[i-8:i+1])
        lo = min(r[3] for r in rows[i-8:i+1])
        rsv = 100 * (c[i] - lo) / (hi - lo) if hi > lo else 50
        k = k * 2/3 + rsv / 3
        d = d * 2/3 + k / 3
    big = vol[-1] > 1.3 * mean(vol[-21:-1])
    return [
        ("月線", sign(c[-1] - ma20), f"收盤 {c[-1]:g}，MA20 {ma20:.1f}"),
        ("均線排列", sign(ma5 - ma20), f"MA5 {ma5:.1f}"),
        ("MACD", sign(osc), f"柱狀值 {osc:.2f}"),
        ("RSI14", 1 if 50 < rsi < 75 else -1 if 25 < rsi < 50 else 0, f"{rsi:.0f}（過熱或超賣不計分）"),
        ("KD", sign(k - d), f"K {k:.0f} / D {d:.0f}"),
        ("量價", sign(diff[-1]) if big else 0, "放量" if big else "量能普通"),
    ]

def backtest(rows):
    """過去技術面訊號，隔日方向猜對的比例（不含法人、手續費、稅）"""
    hit = total = 0
    for i in range(60, len(rows) - 1):
        s = sum(x[1] for x in technical(rows[:i+1]))
        move = rows[i+1][4] - rows[i][4]
        if abs(s) >= 3:
            total += 1
            hit += (s > 0 and move > 0) or (s < 0 and move < 0)
    return hit, total

def main():
    rows = prices()
    if len(rows) < 60:
        raise SystemExit("股價資料不足，請稍後再試（可能被證交所限流）")
    items = technical(rows)
    try:
        foreign, trust = chips([r[0] for r in rows[-5:]])
        for name, v in (("外資5日", foreign), ("投信5日", trust)):
            items.append((name, (v > 0) - (v < 0), f"{v:+,.0f} 張"))
        note = ""
    except Exception as e:
        note = f"注意：法人資料抓取失敗（{e}），本次只看技術面。"

    score = sum(x[1] for x in items)
    verdict = "偏多" if score >= 3 else "偏空" if score <= -3 else "觀望"
    day, close = rows[-1][0].strip(), rows[-1][4]
    atr = mean([max(r[2]-r[3], abs(r[2]-p[4]), abs(r[3]-p[4]))
                for p, r in zip(rows[-15:-1], rows[-14:])])
    stop = ""
    if verdict != "觀望":
        side = -1 if verdict == "偏多" else 1
        stop = f"參考停損價（1.5 倍 ATR）：{close + side * 1.5 * atr:.1f}"
    hit, total = backtest(rows)
    bt = f"近期回測：{total} 次訊號，隔日方向正確 {hit / total:.0%}" if total else "近期沒有足夠訊號可回測"

    head = f"技嘉 {STOCK}｜資料日 {day}｜{verdict}（分數 {score:+d}）"
    print(head)
    for name, s, text in items:
        print(f"  {name}: {s:+d}  {text}")
    print(stop, bt, note, sep="\n")

    trs = "".join(f"<tr><td>{n}</td><td>{s:+d}</td><td>{t}</td></tr>" for n, s, t in items)
    report = DIR / "index.html"
    report.write_text(
        f"<meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>2376 收盤分析</title><body style='font-family:sans-serif;max-width:600px;margin:auto'>"
        f"<h2>{head}</h2><table border=1 cellpadding=8>{trs}</table>"
        f"<p>{stop}</p><p>{bt}</p><p>{note}</p><p>僅供參考，非投資建議。</p>", encoding="utf-8")

    log = DIR / "history.csv"
    old = log.read_text(encoding="utf-8-sig") if log.exists() else ""
    if f"\n{day}," not in old:
        new = not old
        with log.open("a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["日期", "收盤", "分數", "判斷"])
            w.writerow([day, close, score, verdict])

if __name__ == "__main__":
    main()
