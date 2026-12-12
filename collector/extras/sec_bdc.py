"""プライベートクレジット（BDC＝事業開発会社）の健全性と解約の状況（米SEC EDGAR、パブリックドメイン）。

対象: 上場BDC（ARCC・OBDC・BXSL・FSK など）と、個人富裕層向けの非上場BDC（Blackstone BCRED など）。
指標（会社ごと、四半期）:
  nav_ps          1口あたり純資産（NAV）
  net_assets      純資産
  inv_fv / inv_cost  投資の時価評価額 / 取得原価
  fv_to_cost      時価÷原価（1を下回るほど評価損が積み上がっている）
  debt            借入残高（取れるタグのうち最大のもの）
  debt_to_equity  借入÷純資産（解約に借入で応じると上がる）
  buyback_q       自社株買い（非上場BDCでは「解約に応じて払った額」、四半期）
  buyback_pct     buyback_q ÷ 期首の純資産（%）
非上場BDCの公開買付け（テンダー）結果（SC TO-I/A の最終報告から自動で読み取り）:
  tender_requested  解約請求の口数（validly tendered）
  tender_purchased  実際に買い取った口数
  tender_fill_pct   請求に対して応じた割合（%）
  tender_request_pct 請求口数÷発行済口数（%。発行済は直近のdeiの値）
ノンアクルーアル（利払い停止の融資）比率は会社ごとに書き方が違いXBRLの共通タグが無いため、自動取得していません。
SECの方針で User-Agent に連絡先が必要: 環境変数 SEC_USER_AGENT に「名前 メールアドレス」。
"""
from __future__ import annotations

import json
import os
import re
import time
from html import unescape
from pathlib import Path

import pandas as pd

from ._common import get, save, sec_companyfacts
from .sec_ai_capex import _instant, _quarterly

SOURCE = "sec_bdc"
LIC = "米SEC EDGAR（パブリックドメイン）"
THEME = "信用・バブル"

# 上場BDC（ティッカー → SEC の company_tickers.json で CIK を引く）
LISTED = {
    "ARCC": "Ares Capital", "OBDC": "Blue Owl Capital Corp", "BXSL": "Blackstone Secured Lending",
    "FSK": "FS KKR Capital", "MAIN": "Main Street Capital", "GBDC": "Golub Capital BDC",
    "HTGC": "Hercules Capital", "PSEC": "Prospect Capital", "OCSL": "Oaktree Specialty Lending",
    "TSLX": "Sixth Street Specialty Lending", "GSBD": "Goldman Sachs BDC", "NMFC": "New Mountain Finance",
    "MSDL": "Morgan Stanley Direct Lending", "BBDC": "Barings BDC", "CGBD": "Carlyle Secured Lending",
    "MFIC": "MidCap Financial", "PFLT": "PennantPark Floating Rate", "TCPC": "BlackRock TCP Capital",
    "SLRC": "SLR Investment", "CSWC": "Capital Southwest", "TRIN": "Trinity Capital",
    "OTF": "Blue Owl Technology Finance", "KBDC": "Kayne Anderson BDC", "BCSF": "Bain Capital Specialty Finance",
}
# 非上場BDC（ティッカーなし）。CIK が分かっているものは直接、分からないものは社名で EDGAR を引く
NON_TRADED = {
    "BCRED": (1803498, "Blackstone Private Credit Fund"),
    "OCIC": (None, "Blue Owl Credit Income Corp"),
    "OTIC": (None, "Blue Owl Technology Income Corp"),
    "ADS": (None, "Apollo Debt Solutions BDC"),
    "HLEND": (None, "HPS Corporate Lending Fund"),
    "ASIF": (None, "Ares Strategic Income Fund"),
    "KFIT": (None, "KKR FS Income Trust"),
    "GCRED": (None, "Golub Capital Private Credit Fund"),
    "OSCF": (None, "Oaktree Strategic Credit Fund"),
    "NHPIF": (None, "North Haven Private Income Fund"),
}

FLOW = {"buyback": ["PaymentsForRepurchaseOfCommonStock", "StockRepurchasedDuringPeriodValue",
                    "PaymentsForRepurchaseOfEquity"]}
STOCK = {
    "net_assets": ["StockholdersEquity", "AssetsNet"],
    "inv_fv": ["InvestmentOwnedAtFairValue", "InvestmentsFairValueDisclosure"],
    "inv_cost": ["InvestmentOwnedAtCost"],
}
DEBT_TAGS = ["LongTermDebt", "DebtInstrumentCarryingAmount", "LongTermDebtNoncurrent", "DebtLongtermAndShorttermCombinedAmount",
             "SecuredDebt", "LinesOfCreditCurrent", "LongTermLineOfCredit", "NotesPayable", "DebtInstrumentFaceAmount"]
JA = {
    "nav_ps": "1口あたり純資産(NAV、USD)", "net_assets": "純資産(USD)", "inv_fv": "投資の時価評価額(USD)",
    "inv_cost": "投資の取得原価(USD)", "fv_to_cost": "投資の時価÷原価(倍)", "debt": "借入残高(USD)",
    "debt_to_equity": "借入÷純資産(倍)", "buyback_q": "自社株買い・解約払戻し(四半期、USD)",
    "buyback_pct": "自社株買い・解約払戻し(四半期、純資産比%)",
    "tender_requested": "解約請求(テンダー応募)口数", "tender_purchased": "解約に応じた(買い取った)口数",
    "tender_fill_pct": "解約請求に応じた割合(%)", "tender_request_pct": "解約請求の割合(発行済口数比%)",
}


def _ua() -> dict:
    return {"User-Agent": os.environ.get("SEC_USER_AGENT", "future-data-collector research")}


def _sec_get(url: str, **kw):
    r = get(url, headers=_ua(), **kw)
    time.sleep(0.15)  # SECの上限 10回/秒
    return r


def _ticker_ciks() -> dict[str, int]:
    j = _sec_get("https://www.sec.gov/files/company_tickers.json").json()
    return {v["ticker"].upper(): int(v["cik_str"]) for v in j.values()}


def _find_cik(name: str) -> int | None:
    """社名で EDGAR の会社検索（atom）を引き、10-Q を出している最初の会社の CIK を返す。"""
    r = _sec_get("https://www.sec.gov/cgi-bin/browse-edgar",
                 params={"action": "getcompany", "company": name, "type": "10-Q", "dateb": "",
                         "owner": "include", "count": "10", "output": "atom"})
    m = re.search(r"<cik>(\d+)</cik>", r.text) or re.search(r"CIK=(\d{6,10})", r.text)
    return int(m.group(1)) if m else None


def _series(facts: dict, tags: list[str], fn, unit: str = "USD") -> pd.Series:
    """候補タグを順に試し、同じ期末は最初のタグを優先して1本の系列にする。"""
    parts = []
    for t in tags:
        if t in facts:
            q = fn(facts[t]["units"].get(unit, []))
            if not q.empty:
                parts.append(q)
    if not parts:
        return pd.Series(dtype=float)
    d = pd.concat(parts).drop_duplicates("end")
    return d.set_index("end")["value"].sort_index()


def _debt(facts: dict) -> pd.Series:
    """BDCは借入の書き方がまちまち。期末ごとに、候補タグのうち最大の値を借入残高とみなす。"""
    parts = [_series(facts, [t], _instant) for t in DEBT_TAGS]
    parts = [p for p in parts if not p.empty]
    if not parts:
        return pd.Series(dtype=float)
    return pd.concat(parts, axis=1).max(axis=1).sort_index()


def _shares_out(j: dict) -> pd.Series:
    items = j.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
    if not items:
        return pd.Series(dtype=float)
    d = pd.DataFrame(items)
    d["end"] = pd.to_datetime(d["end"])
    return d.sort_values("filed").drop_duplicates("end", keep="last").set_index("end")["val"].astype(float).sort_index()


_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{4,}(?:\.\d+)?)"
RE_TENDERED = [
    re.compile(_NUM + r"\s+(?:of\s+the\s+(?:Company|Fund)['’]s\s+)?(?:Class\s+\w+\s+)?(?:common\s+)?shares?[^.]{0,120}?(?:were\s+)?(?:validly|properly)\s+tendered", re.I),
    re.compile(r"(?:validly|properly)\s+tendered[^.]{0,80}?(?:a\s+total\s+of\s+)?" + _NUM + r"\s+(?:common\s+)?shares", re.I),
]
RE_PURCHASED = [
    re.compile(r"(?:accepted\s+for\s+purchase|purchased|repurchased|accepted\s+for\s+payment)\s+(?:a\s+total\s+of\s+|an\s+aggregate\s+of\s+|approximately\s+)?" + _NUM + r"\s+(?:of\s+the\s+)?(?:Class\s+\w+\s+)?(?:common\s+)?shares", re.I),
    re.compile(_NUM + r"\s+(?:common\s+)?shares[^.]{0,80}?(?:were|have\s+been)\s+(?:accepted\s+for\s+purchase|purchased|repurchased)", re.I),
]


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _first(regs, text) -> float | None:
    for rg in regs:
        m = rg.search(text)
        if m:
            return _num(m.group(1))
    return None


def _tenders(cik: int, raw_dir: Path, tic: str) -> list[dict]:
    """SC TO-I/A（公開買付けの最終報告）から、応募口数と買取口数を読む。"""
    sub = _sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
    rec = pd.DataFrame(sub.get("filings", {}).get("recent", {}))
    if rec.empty:
        return []
    if os.environ.get("SEC_BDC_DEBUG", "1") == "1":
        print(f"   [debug] {tic} forms: {sorted(set(x for x in rec['form'] if 'TO' in x))} latest={rec['filingDate'].max()}")
    rec = rec[rec["form"].isin(["SC TO-I/A", "SC TO-I"])]
    out = []
    for _, f in rec.iterrows():
        if f["form"] != "SC TO-I/A":
            continue
        acc = f["accessionNumber"].replace("-", "")
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{f['primaryDocument']}"
        try:
            html = _sec_get(url).text
        except Exception as e:  # noqa: BLE001
            print(f"   !! {tic} tender {f['filingDate']}: {e}")
            continue
        text = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))
        req, bought = _first(RE_TENDERED, text), _first(RE_PURCHASED, text)
        if os.environ.get("SEC_BDC_DEBUG", "1") == "1":
            i = text.lower().find("tendered")
            if f["filingDate"] >= "2026-01-01" and i >= 0:
                print(f"   [debug] {tic} {f['filingDate']} req={req} bought={bought} :: {text[max(0, i-600):i+1200]}")
        if req is None or bought is None or bought > req * 1.01 or req < 1000:
            continue  # 結果を含まない途中の修正（期限延長など）
        out.append({"date": f["filingDate"], "requested": req, "purchased": bought})
    if out:
        save(raw_dir, f"{tic}_tenders.json", json.dumps(out).encode())
    return out


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames, meta = [], []

    def add(tic, name, cik, key, s: pd.Series, kind: str):
        s = s.dropna()
        if s.empty:
            return
        ind = f"{tic}_{key}"
        frames.append(pd.DataFrame({"indicator": ind, "country_code": "USA", "country_name": name,
                                    "date": pd.to_datetime(s.index).strftime("%Y-%m-%d"), "value": s.values.astype(float)}))
        meta.append({"indicator": ind, "theme": THEME, "name": f"{name}（{kind}BDC） {JA[key]}",
                     "url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}",
                     "license": LIC})

    companies: list[tuple[str, int, str, str]] = []
    try:
        tick = _ticker_ciks()
    except Exception as e:  # noqa: BLE001
        print(f"   !! company_tickers.json: {e}")
        tick = {}
    for tic, name in LISTED.items():
        if tic in tick:
            companies.append((tic, tick[tic], name, "上場"))
        else:
            print(f"   !! {tic}: CIKが見つからない")
    for tic, (cik, name) in NON_TRADED.items():
        if cik is None:
            try:
                cik = _find_cik(name)
            except Exception as e:  # noqa: BLE001
                print(f"   !! {tic}: 社名検索に失敗 {e}")
        if cik:
            print(f"   {tic}: CIK {cik} ({name})")
            companies.append((tic, cik, name, "非上場"))
        else:
            print(f"   !! {tic}: CIKが見つからない ({name})")

    for tic, cik, name, kind in companies:
        try:
            j = sec_companyfacts(cik)
        except Exception as e:  # noqa: BLE001
            print(f"   !! {tic}: {e}")
            continue
        save(raw_dir, f"{tic}.json", json.dumps(j).encode())
        f = j.get("facts", {}).get("us-gaap", {})
        nav = _series(f, ["NetAssetValuePerShare"], _instant, "USD/shares")
        got = {k: _series(f, tags, _instant) for k, tags in STOCK.items()}
        # 複数クラスの非上場BDCはクラス別にしかNAVを載せないことが多い → 純資産÷発行済口数で補う（クラス間の差は小さい）
        sh = _series(f, ["SharesOutstanding", "CommonStockSharesOutstanding"], _instant, "shares")
        if not sh.empty and not got["net_assets"].empty:
            calc = (got["net_assets"] / sh).dropna()
            calc = calc[(calc > 1) & (calc < 1000)]
            nav = pd.concat([nav, calc[~calc.index.isin(nav.index)]]).sort_index()
        add(tic, name, cik, "nav_ps", nav, kind)
        for k, s in got.items():
            add(tic, name, cik, k, s, kind)
        if not got["inv_fv"].empty and not got["inv_cost"].empty:
            r = (got["inv_fv"] / got["inv_cost"]).dropna()
            add(tic, name, cik, "fv_to_cost", r[(r > 0.3) & (r < 2)], kind)
        debt = _debt(f)
        if os.environ.get("SEC_BDC_DEBUG", "1") == "1":
            dbg = {t: _series(f, [t], _instant) for t in DEBT_TAGS + ["SharesOutstanding", "CommonStockSharesOutstanding"]}
            last = got["net_assets"].index.max() if not got["net_assets"].empty else None
            vals = {t: round(float(v.get(last, float("nan"))) / 1e9, 2) for t, v in dbg.items() if not v.empty and last in v.index}
            print(f"   [debug] {tic} {last} NA={got['net_assets'].get(last, float('nan'))/1e9 if last is not None else None:.2f} {vals}")
        add(tic, name, cik, "debt", debt, kind)
        if not debt.empty and not got["net_assets"].empty:
            r = (debt / got["net_assets"]).dropna()
            add(tic, name, cik, "debt_to_equity", r[(r >= 0) & (r < 5)], kind)
        bb = _series(f, FLOW["buyback"], _quarterly).abs()
        add(tic, name, cik, "buyback_q", bb, kind)
        if not bb.empty and not got["net_assets"].empty:
            na = got["net_assets"]
            prev = na.reindex(na.index.union(bb.index)).sort_index().ffill().shift(1).reindex(bb.index)
            add(tic, name, cik, "buyback_pct", (bb / prev * 100).replace([float("inf")], pd.NA), kind)
        print(f"   {tic}: NAV {len(nav)}期, 借入 {len(debt)}期, 買戻し {len(bb)}期")
        if kind == "非上場":
            try:
                t = _tenders(cik, raw_dir, tic)
            except Exception as e:  # noqa: BLE001
                print(f"   !! {tic} tenders: {e}")
                t = []
            if t:
                td = pd.DataFrame(t).drop_duplicates("date", keep="last").set_index("date").sort_index()
                td.index = pd.to_datetime(td.index)
                add(tic, name, cik, "tender_requested", td["requested"], kind)
                add(tic, name, cik, "tender_purchased", td["purchased"], kind)
                add(tic, name, cik, "tender_fill_pct", td["purchased"] / td["requested"] * 100, kind)
                so = _shares_out(j)
                if not so.empty:
                    base = so.reindex(so.index.union(td.index)).sort_index().ffill().reindex(td.index)
                    add(tic, name, cik, "tender_request_pct", td["requested"] / base * 100, kind)
            print(f"   {tic}: テンダー結果 {len(t)}回分")
    obs = pd.concat(frames, ignore_index=True).sort_values(["indicator", "date"])
    obs["source"] = SOURCE
    m = pd.DataFrame(meta).drop_duplicates("indicator")
    m["source"] = SOURCE
    return obs, m
