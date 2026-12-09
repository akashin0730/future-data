"""extrasモジュール共通の小道具。"""
from __future__ import annotations

import time
from pathlib import Path

import requests

UA = {"User-Agent": "future-data-collector/1.0"}


def get(url: str, params: dict | None = None, timeout: int = 120, retries: int = 3, **kw) -> requests.Response:
    last = None
    headers = {**UA, **kw.pop("headers", {})}
    for i in range(retries):
        try:
            r = requests.get(url, params=params, timeout=timeout, headers=headers, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code in (400, 401, 403, 404, 410):  # 再試行しても変わらないエラーはすぐ諦める
                break
            time.sleep(2 * (i + 1))
    raise last  # type: ignore[misc]


def save(raw_dir: Path, name: str, content: bytes) -> Path:
    p = raw_dir / name
    p.write_bytes(content)
    return p


_SEC_DENIED = 0


def sec_companyfacts(cik: int) -> dict:
    """SEC EDGAR の companyfacts（全XBRL値）。User-Agent は環境変数 SEC_USER_AGENT（名前 メール）が必要。
    403 が3回続いたら、以降は問い合わせずにすぐ失敗させる（数百社を延々と試して止まるのを防ぐ）。"""
    import os
    global _SEC_DENIED
    if _SEC_DENIED >= 3:
        raise RuntimeError("SECが403を返すため省略（SEC_USER_AGENT に「名前 メールアドレス」を設定）")
    ua = os.environ.get("SEC_USER_AGENT", "future-data-collector research")
    try:
        r = get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json", headers={"User-Agent": ua})
    except requests.HTTPError as e:
        if getattr(e.response, "status_code", None) == 403:
            _SEC_DENIED += 1
        raise
    _SEC_DENIED = 0
    time.sleep(0.15)  # SECの上限 10回/秒
    return r.json()


def yahoo_monthly(ticker: str, unadjust_splits: bool = True):
    """Yahoo Finance の月次終値（分割前の実際の株価に戻す）。規約上、数値の再配布はせず引用のみ。"""
    import pandas as pd
    r = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
            {"range": "max", "interval": "1mo", "events": "split"},
            headers={"User-Agent": "Mozilla/5.0"})
    res = r.json()["chart"]["result"][0]
    s = pd.Series(res["indicators"]["quote"][0]["close"],
                  index=pd.to_datetime(res["timestamp"], unit="s").normalize(), dtype=float).dropna()
    if unadjust_splits:
        for sp in (res.get("events") or {}).get("splits", {}).values():
            when = pd.to_datetime(sp["date"], unit="s")
            ratio = sp["numerator"] / sp["denominator"]
            s[s.index < when] *= ratio  # 分割前の実株価に戻す
    s.index = s.index.to_period("M").to_timestamp()
    return s[~s.index.duplicated(keep="last")]


def yahoo_daily(ticker: str):
    """Yahoo Finance の日次（全期間）。終値・調整後終値・出来高の DataFrame。引用のみ（再配布しない）。"""
    import pandas as pd
    r = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
            {"period1": 0, "period2": 9999999999, "interval": "1d", "events": "div,split"},
            headers={"User-Agent": "Mozilla/5.0"})
    res = r.json()["chart"]["result"][0]
    if not res.get("timestamp"):
        return pd.DataFrame()
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    d = pd.DataFrame({"close": q["close"], "volume": q.get("volume"), "adjclose": adj},
                     index=pd.to_datetime(res["timestamp"], unit="s").normalize())
    return d[~d.index.duplicated(keep="last")].dropna(subset=["close"])


# ---------------------------------------------------------------- FRED
# fred.stlouisfed.org（グラフCSV）はクラウド/GitHub ActionsのIPから応答しないことがある。
# 環境変数 FRED_API_KEY があれば公式API（api.stlouisfed.org）を使い、無ければCSVを短いタイムアウトで試す。
# CSVが続けて固まったら残りはすぐ諦める（全体が何時間も止まるのを防ぐ）。
_FRED_FAILS = 0


def fred_csv(sid: str) -> bytes:
    """FRED系列を「日付,系列ID」の2列CSV（bytes）で返す。欠損は空欄。"""
    import io
    import os

    import pandas as pd
    global _FRED_FAILS
    key = os.environ.get("FRED_API_KEY")
    if key:
        r = get("https://api.stlouisfed.org/fred/series/observations",
                {"series_id": sid, "api_key": key, "file_type": "json"}, timeout=60)
        obs = r.json().get("observations", [])
        df = pd.DataFrame({"observation_date": [o["date"] for o in obs],
                           sid: pd.to_numeric([o["value"] for o in obs], errors="coerce")})
        buf = io.StringIO()
        df.to_csv(buf, index=False)
        return buf.getvalue().encode("utf-8")
    if _FRED_FAILS >= 2:
        raise RuntimeError("FREDのCSVが応答しないため省略（FRED_API_KEY を設定すると公式APIで取得）")
    try:
        c = get("https://fred.stlouisfed.org/graph/fredgraph.csv", {"id": sid}, timeout=30, retries=1).content
        _FRED_FAILS = 0
        return c
    except Exception:
        _FRED_FAILS += 1
        raise
