"""プライベートクレジット（BDC＝事業開発会社）の健全性と解約の状況（米SEC EDGAR、パブリックドメイン）。

対象: 上場BDC（ARCC・OBDC・BXSL・FSK など）と、個人富裕層向けの非上場BDC（Blackstone BCRED など）。
指標（会社ごと、四半期）:
  nav_ps          1口あたり純資産（NAV）
  net_assets      純資産
  inv_fv / inv_cost  投資の時価評価額 / 取得原価
  fv_to_cost      時価÷原価（1を下回るほど評価損が積み上がっている）
  debt            借入残高（決算のタグを優先順に使用）
  debt_to_equity  借入÷純資産（解約に借入で応じると上がる）
  buyback_q       自社株買い（非上場BDCでは「解約に応じて払った額」、四半期）
  buyback_pct     buyback_q ÷ 期首の純資産（%）
非上場BDCの公開買付け（テンダー）結果（SC TO-I/A の速報・最終報告の文章から自動で読み取り。日付は締切日）:
  tender_requested  解約請求の口数（validly tendered）
  tender_purchased  実際に買い取った口数
  tender_fill_pct   請求に対して応じた割合（%）
  tender_request_pct 請求口数÷発行済口数（%。報告に書かれた値、無ければ直近の発行済口数で計算）
書き方は会社ごとに違うため、読み取れない回・会社があります（取れた回数はログに出ます）。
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
# 借入残高のタグ（優先順）。DebtInstrumentFaceAmount は与信枠の総額などを含み過大になるので使わない
DEBT_TAGS = ["DebtLongtermAndShorttermCombinedAmount", "LongTermDebt", "DebtInstrumentCarryingAmount",
             "LinesOfCreditCurrent", "LongTermLineOfCredit", "SecuredDebt"]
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
    """BDCは借入の書き方がまちまち。期末ごとに、優先順で最初に見つかったタグの値を借入残高とする。"""
    return _series(facts, DEBT_TAGS, _instant)


def _shares_out(j: dict) -> pd.Series:
    items = j.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
    if not items:
        return pd.Series(dtype=float)
    d = pd.DataFrame(items)
    d["end"] = pd.to_datetime(d["end"])
    return d.sort_values("filed").drop_duplicates("end", keep="last").set_index("end")["val"].astype(float).sort_index()


_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d{3}|\d{4,})"
UNIT = r"(?:Shares|Units)"
SH = re.compile(_NUM + r"\.?\s+(?:Class\s+[A-Z]\s+|of\s+the\s+(?:Fund|Company)['’]s\s+)?(?:common\s+)?" + UNIT, re.I)
DATE = r"((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4})"
PCT = r"(?:approximately\s+)?(\d+(?:\.\d+)?)\s?%"


def _num(s):
    return float(s.replace(",", ""))


def parse_tender(text: str) -> dict:
    out = {}
    m = re.search(r"expired\s+at\s+.{0,60}?\bon\s+" + DATE, text, re.I | re.S) or re.search(r"expir\w*.{0,80}?" + DATE, text, re.I | re.S)
    if m:
        out["expiry"] = m.group(1)
    for m in re.finditer(r"(?:validly|properly|duly)\s+tendered", text, re.I):
        seg = text[max(0, m.start() - 400):m.start()]
        seg = re.split(r"(?<=[a-z\)])\.\s|;\s|:\s", seg)[-1]
        nums = [_num(x) for x in SH.findall(seg)]
        mm = re.search(r"(\d+(?:\.\d+)?)\s+million\s+(?:of\s+)?" + UNIT, seg, re.I)
        if not nums and mm:
            nums = [float(mm.group(1)) * 1e6]
        if nums:
            out["requested"] = sum(nums)
            ctx = seg + " " + text[m.end():m.end() + 300]
            p = re.search(r"(?:represents|or)\s+" + PCT + r"\s+of\s+(?:the\s+)?(?:aggregate\s+number\s+of\s+(?:the\s+)?)?(?:Company['’]s\s+|Fund['’]s\s+)?(?:outstanding\s+)?" + UNIT, ctx, re.I)
            if p:
                out["request_pct"] = float(p.group(1))
            break
    m = re.search(r"accepted\s+for\s+purchase\s+(.{0,400})", text, re.I | re.S)
    if m:
        seg = m.group(1)
        if re.match(r"100\s?%", seg):
            out["purchased"] = out.get("requested")
            out["fill_pct"] = 100.0
        else:
            seg2 = re.split(r"on\s+a\s+pro\s+rat|representing|for\s+approximately|at\s+a\s+purchase|%", seg)[0]
            nums = [_num(x) for x in SH.findall(seg2)]
            if nums:
                out["purchased"] = sum(nums)
    p = re.search(PCT + r"\s+of\s+the\s+" + UNIT + r"\s+(?:of\s+the\s+(?:Fund|Company)\s+)?(?:that\s+were\s+)?(?:properly|validly)\s+tendered", text, re.I)
    if p:
        out["fill_pct"] = float(p.group(1))
    if out.get("requested") and out.get("purchased"):
        out["fill_pct"] = out["purchased"] / out["requested"] * 100
    elif out.get("purchased") and out.get("fill_pct") and "requested" not in out:
        out["requested"] = out["purchased"] / (out["fill_pct"] / 100)
    if "request_pct" not in out and out.get("fill_pct"):
        p = re.search(r"(?:Repurchases\s+are\s+estimated\s+to\s+be|represent(?:s|ing))\s+" + PCT + r"\s+of\s+the\s+(?:total\s+number\s+of\s+)?(?:outstanding\s+)?" + UNIT + r"(?:\s+of\s+the\s+(?:Fund|Company))?\s+outstanding|(?:Repurchases\s+are\s+estimated\s+to\s+be)\s+" + PCT, text, re.I)
        if p:
            v = float(p.group(1) or p.group(2))
            out["request_pct"] = v / (out["fill_pct"] / 100)
    return out

def _doc_text(url: str) -> str:
    html = _sec_get(url).text
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


def _tenders(cik: int, raw_dir: Path, tic: str) -> pd.DataFrame:
    """SC TO-I/A（公開買付けの途中経過・最終報告）から、締切日ごとの請求と応じた量を読む。
    同じ締切日の報告が複数あるときは、応じた割合は最小・請求割合は最大を採る（最終報告は「100%買い取り」と
    書くことがあり、按分前の値は速報の方にしか無いため）。"""
    sub = _sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
    rec = pd.DataFrame(sub.get("filings", {}).get("recent", {}))
    if rec.empty:
        return pd.DataFrame()
    rec = rec[(rec["form"] == "SC TO-I/A") & (rec["filingDate"] >= "2021-01-01")]
    rows = []
    for _, f in rec.iterrows():
        acc = f["accessionNumber"].replace("-", "")
        base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"
        try:
            text = _doc_text(base + f["primaryDocument"])
            if not re.search(r"tendered", text, re.I) or not re.search(r"accepted\s+for\s+purchase|tendered\s+and\s+not", text, re.I):
                # 結果が添付書類（投資家向けレターなど）にだけ書かれている会社がある
                idx = _sec_get(base + "index.json").json().get("directory", {}).get("item", [])
                for it in idx:
                    n = it.get("name", "")
                    if n.lower().endswith((".htm", ".html")) and n != f["primaryDocument"] and "index" not in n.lower():
                        text += " " + _doc_text(base + n)
        except Exception as e:  # noqa: BLE001
            print(f"   !! {tic} tender {f['filingDate']}: {e}")
            continue
        r = parse_tender(text)
        if r.get("expiry") and (r.get("fill_pct") or r.get("request_pct") or r.get("requested")):
            r["filed"] = f["filingDate"]
            rows.append(r)
    if not rows:
        return pd.DataFrame()
    d = pd.DataFrame(rows)
    save(raw_dir, f"{tic}_tenders.csv", d.to_csv(index=False).encode())
    d["date"] = pd.to_datetime(d["expiry"], format="%B %d, %Y", errors="coerce")
    d = d.dropna(subset=["date"])
    agg = {c: fn for c, fn in (("fill_pct", "min"), ("request_pct", "max"), ("requested", "max"), ("purchased", "max")) if c in d}
    return d.groupby("date").agg(agg).sort_index()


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
                td = _tenders(cik, raw_dir, tic)
            except Exception as e:  # noqa: BLE001
                print(f"   !! {tic} tenders: {e}")
                td = pd.DataFrame()
            if not td.empty:
                if "request_pct" not in td:
                    td["request_pct"] = float("nan")
                so = _shares_out(j)
                if so.empty:  # 複数クラスの会社は表紙(dei)に合計が無い → 決算の発行済口数
                    so = sh
                if "requested" in td and not so.empty:  # 請求割合が書かれていない回は、発行済口数から計算
                    base = so.reindex(so.index.union(td.index)).sort_index().ffill().reindex(td.index)
                    td["request_pct"] = td["request_pct"].fillna(td["requested"] / base * 100)
                for k in ("requested", "purchased", "fill_pct", "request_pct"):
                    if k in td:
                        add(tic, name, cik, f"tender_{k}", td[k], kind)
                last = td.iloc[-1]
                print(f"   {tic}: 解約請求 {len(td)}回分（直近 {td.index[-1].date()}: 請求 {last.get('request_pct', float('nan')):.1f}%、"
                      f"応じた割合 {last.get('fill_pct', float('nan')):.1f}%）")
            else:
                print(f"   {tic}: 解約請求の結果を読み取れず")
    obs = pd.concat(frames, ignore_index=True).sort_values(["indicator", "date"])
    obs["source"] = SOURCE
    m = pd.DataFrame(meta).drop_duplicates("indicator")
    m["source"] = SOURCE
    return obs, m
