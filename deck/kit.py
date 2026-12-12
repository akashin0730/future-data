#!/usr/bin/env python3
"""動画用スライド（.pptx）を、実データのグラフ入りで作る。

1本のスライドは decks/<名前>/deck.json に「どのページに何を載せるか」を書いておき、
このスクリプトがデータベースから数字を取ってグラフを描き、PowerPoint にまとめる。
出典はデータの一覧（indicators 表）と地図（ontology/）から自動で入る。

使い方:
  python deck/kit.py decks/recession-5-signals/deck.json [--db data/future_data.sqlite] [--out out/]

--db が無ければ、公開リポジトリの Release「data-latest」から SQLite を取ってくる。
引用のみのデータ（Yahoo株価など）を使うときは、非公開側の data-full の SQLite を --db に渡す。

deck.json のページの種類:
  title   … 表紙（title, subtitle）
  map     … 地図: テーマの中心の概念に向かうつながりを図にする（center）
  chart   … 折れ線グラフ（lines, start, threshold, recessions, unit）
  latest  … 地図に「目安(threshold)」がある指標の最新値の表（concept で絞れる）
  blank   … あなたが書くページ（boxes: 見出しのリスト）
  sources … 出典一覧（自動）
どのページにも title, message（そのページで言いたいこと）, notes（話すときのメモ）を書ける。
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import shutil
import sqlite3
import sys
import urllib.request
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE  # noqa: E402
from pptx.enum.text import PP_ALIGN  # noqa: E402
from pptx.util import Inches, Pt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import ontology as ont_mod  # noqa: E402

RELEASE_DB = "https://github.com/akashin0730/future-data/releases/download/data-latest/future_data.sqlite.gz"

# 見た目の型（色・文字）。ここを変えると全部のスライドに効く
C_TEXT = "#191919"
C_SUB = "#666666"
C_GRID = "#e6e6e6"
C_REC = "#ececec"       # 景気後退期の帯
C_SERIES = ["#257de0", "#f47230", "#00b894"]  # 1本目 青、2本目 オレンジ、3本目 緑がかった青
C_ACCENT = "#257de0"
PPT_FONT = "Meiryo UI"  # Windows に標準で入っている
JP_FONTS = ["Meiryo", "Yu Gothic", "IPAGothic", "IPAexGothic", "Noto Sans CJK JP", "Hiragino Sans"]

SLIDE_W, SLIDE_H = Inches(13.333), Inches(7.5)


def rgb(hexstr: str) -> RGBColor:
    return RGBColor.from_string(hexstr.lstrip("#"))


def setup_matplotlib() -> None:
    have = {f.name for f in font_manager.fontManager.ttflist}
    fams = [f for f in JP_FONTS if f in have] or ["sans-serif"]
    plt.rcParams.update({
        "font.family": fams, "axes.unicode_minus": False,
        "axes.edgecolor": C_SUB, "axes.labelcolor": C_SUB, "xtick.color": C_SUB, "ytick.color": C_SUB,
        "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": C_GRID,
        "grid.linewidth": 0.8, "font.size": 13,
    })


# ---------- データ ----------

def get_db(path: str | None) -> Path:
    if path and Path(path).exists():
        return Path(path)
    cache = ROOT / "data" / "future_data.sqlite"
    if cache.exists():
        return cache
    cache.parent.mkdir(parents=True, exist_ok=True)
    print(f"データベースを取得中: {RELEASE_DB}")
    gz = cache.with_suffix(".sqlite.gz")
    with urllib.request.urlopen(RELEASE_DB, timeout=300) as r, open(gz, "wb") as f:
        shutil.copyfileobj(r, f)
    with gzip.open(gz, "rb") as fi, open(cache, "wb") as fo:
        shutil.copyfileobj(fi, fo)
    gz.unlink()
    return cache


class Data:
    def __init__(self, db: Path):
        self.con = sqlite3.connect(db)
        self.meta = {(r[0], r[1]): {"name": r[2], "url": r[3]}
                     for r in self.con.execute("SELECT source, indicator, name, url FROM indicators")}
        self.used: dict[tuple, dict] = {}

    def series(self, source: str, indicator: str, country: str | None = "USA") -> pd.Series:
        q = "SELECT date, value FROM observations WHERE source=? AND indicator=?"
        args = [source, indicator]
        if country:
            q += " AND country_code=?"
            args.append(country)
        df = pd.read_sql_query(q, self.con, params=args)
        if df.empty:
            raise SystemExit(f"データが見つからない: {source}/{indicator} ({country})")
        df["date"] = pd.to_datetime(df["date"].str.slice(0, 10), format="mixed")
        s = df.groupby("date")["value"].mean().sort_index()
        self.used[(source, indicator)] = self.meta.get((source, indicator), {"name": indicator, "url": ""})
        return s

    def recessions(self) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
        s = self.series("fred", "USREC")
        self.used.pop(("fred", "USREC"), None)  # 帯は出典一覧に別途書く
        out, start = [], None
        for d, v in s.items():
            if v >= 1 and start is None:
                start = d
            if v < 1 and start is not None:
                out.append((start, d))
                start = None
        if start is not None:
            out.append((start, s.index[-1]))
        return out


def line_series(data: Data, spec: dict) -> pd.Series:
    s = data.series(spec["source"], spec["indicator"], spec.get("country", "USA"))
    if "minus" in spec:
        m = spec["minus"]
        s = (s - data.series(m["source"], m["indicator"], m.get("country", "USA"))).dropna()
    if spec.get("resample"):
        s = s.resample(spec["resample"]).mean().dropna()
    return s * float(spec.get("scale", 1))


# ---------- グラフ ----------

def draw_chart(data: Data, page: dict, path: Path) -> dict:
    fig, ax = plt.subplots(figsize=(11.5, 4.9), dpi=200)
    start = pd.Timestamp(str(page.get("start", 1960)))
    end = pd.Timestamp(str(page["end"])) if page.get("end") else None
    if page.get("recessions", True):
        for a, b in data.recessions():
            if b >= start:
                ax.axvspan(max(a, start), b, color=C_REC, lw=0, zorder=0)
    last = {}
    lines = page["lines"]
    for i, ln in enumerate(lines):
        s = line_series(data, ln)
        s = s[s.index >= start]
        if end is not None:
            s = s[s.index <= end]
        color = C_SERIES[i % len(C_SERIES)]
        ax.plot(s.index, s.values, color=color, lw=2, zorder=3, label=ln.get("label", ""))
        d, v = s.index[-1], s.values[-1]
        ax.scatter([d], [v], s=40, color=color, zorder=4, edgecolor="white", linewidth=1.5)
        unit = page.get("unit", "")
        ax.annotate(f"{v:,.{page.get('digits', 2)}f}{unit}\n({d:%Y-%m})", (d, v), xytext=(8, 0),
                    textcoords="offset points", va="center", fontsize=12, color=C_TEXT)
        last[ln.get("label", ln["indicator"])] = (d, v)
    th = page.get("threshold")
    if th is not None:
        ax.axhline(th["value"], color=C_SUB, lw=1.2, ls=(0, (4, 3)), zorder=2)
        ax.annotate(th.get("label", ""), (ax.get_xlim()[0], th["value"]), xytext=(6, 5),
                    textcoords="offset points", fontsize=11, color=C_SUB)
    if len(lines) > 1:
        ax.legend(frameon=False, loc="upper left", fontsize=12)
    ax.xaxis.set_major_locator(mdates.YearLocator(base=page.get("year_step", 10)))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.margins(x=0.01)
    xmax = ax.get_xlim()[1]
    ax.set_xlim(right=xmax + (xmax - ax.get_xlim()[0]) * 0.08)  # 最新値の文字のための余白
    if page.get("ylabel"):
        ax.set_ylabel(page["ylabel"])
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return last


# ---------- スライド ----------

def add_text(slide, x, y, w, h, text, size=18, bold=False, color=C_TEXT, align=None):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    for i, line in enumerate(text.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line
        if align:
            p.alignment = align
        for r in p.runs:
            r.font.size, r.font.bold, r.font.name = Pt(size), bold, PPT_FONT
            r.font.color.rgb = rgb(color)
    return tb


def header(slide, page):
    add_text(slide, Inches(0.6), Inches(0.35), Inches(12.1), Inches(0.8), page.get("title", ""), 30, True)
    if page.get("message"):
        add_text(slide, Inches(0.6), Inches(1.1), Inches(12.1), Inches(0.6), page["message"], 18, color=C_SUB)


def footer(slide, text):
    add_text(slide, Inches(0.6), Inches(6.95), Inches(12.1), Inches(0.4), text, 10, color=C_SUB)


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


def source_line(data: Data, keys) -> str:
    names = []
    for k in keys:
        m = data.used.get(k) or data.meta.get(k, {})
        names.append(f"{m.get('name', k[1])}（{k[0]}）")
    return "出典: " + " / ".join(names)


def page_title(prs, page, data, ont):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(3.3), Inches(0.25), Inches(1.4))
    bar.fill.solid(); bar.fill.fore_color.rgb = rgb(C_ACCENT); bar.line.fill.background()
    add_text(s, Inches(0.8), Inches(2.9), Inches(11.5), Inches(1.2), page["title"], 40, True)
    add_text(s, Inches(0.8), Inches(4.1), Inches(11.5), Inches(0.8), page.get("subtitle", ""), 20, color=C_SUB)
    add_text(s, Inches(0.8), Inches(6.6), Inches(11.5), Inches(0.4),
             f"データ: {page.get('data_date', '')}　静かな水の未来予測", 12, color=C_SUB)
    notes(s, page.get("notes", ""))


def page_map(prs, page, data, ont):
    """center に向かうつながりを、左に原因、右に中心の箱で描く。"""
    s = prs.slides.add_slide(prs.slide_layouts[6])
    header(s, page)
    concepts = {c["id"]: c for c in ont["concepts"]}
    center = page["center"]
    rels = [r for r in ont["relations"] if r["to"] == center]
    if page.get("include"):  # 載せる原因を絞る（多すぎると読めない）
        order = page["include"]
        rels = sorted([r for r in rels if r["from"] in order], key=lambda r: order.index(r["from"]))
    upstream = [r for r in ont["relations"] if r["to"] in {x["from"] for x in rels} and r["to"] != center]
    cx, cy, cw, ch = Inches(10.1), Inches(3.75), Inches(2.6), Inches(1.1)
    box = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, cy, cw, ch)
    box.fill.solid(); box.fill.fore_color.rgb = rgb(C_ACCENT); box.line.fill.background()
    tf = box.text_frame; tf.text = concepts[center]["name"]
    for r in tf.paragraphs[0].runs:
        r.font.size, r.font.bold, r.font.name = Pt(22), True, PPT_FONT
        r.font.color.rgb = RGBColor(255, 255, 255)
    n = len(rels)
    top, bottom = Inches(1.9), Inches(6.7)
    step = (bottom - top) / max(n, 1)
    bw, bh = Inches(3.0), min(Inches(0.62), int(step * 0.8))
    bx = Inches(5.3)
    for i, r in enumerate(rels):
        y = int(top + step * i + (step - bh) / 2)
        b = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, bx, y, bw, bh)
        b.fill.solid(); b.fill.fore_color.rgb = rgb("#f3f6fb")
        b.line.color.rgb = rgb(C_ACCENT if r["confidence"] == "強い" else "#b8c4d6")
        b.line.width = Pt(1.5 if r["confidence"] == "強い" else 1)
        t = b.text_frame; t.text = concepts[r["from"]]["name"]
        for run in t.paragraphs[0].runs:
            run.font.size, run.font.name = Pt(14), PPT_FONT
            run.font.color.rgb = rgb(C_TEXT)
        c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, bx + bw, y + bh // 2, cx, cy + ch // 2)
        c.line.color.rgb = rgb("#9aa7b8"); c.line.width = Pt(1)
        lag = f"{r['lag_months']}か月" if r["lag_months"] else ""
        add_text(s, bx + bw + Inches(0.05), y - Inches(0.05), Inches(1.9), Inches(0.3),
                 f"{r['relation']} {lag}".strip(), 11, color=C_SUB)
        # さらに上流（例: 引き締め → 金利差）
        ups = [u for u in upstream if u["to"] == r["from"]]
        for j, u in enumerate(ups[:1]):
            ub = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.0), y, Inches(2.6), bh)
            ub.fill.solid(); ub.fill.fore_color.rgb = rgb("#ffffff"); ub.line.color.rgb = rgb("#b8c4d6")
            ut = ub.text_frame; ut.text = concepts[u["from"]]["name"]
            for run in ut.paragraphs[0].runs:
                run.font.size, run.font.name = Pt(13), PPT_FONT
                run.font.color.rgb = rgb(C_TEXT)
            uc = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(3.6), y + bh // 2, bx, y + bh // 2)
            uc.line.color.rgb = rgb("#b8c4d6"); uc.line.width = Pt(1)
    footer(s, "太枠: 根拠が強いつながり　細枠: 諸説あり・仮説。地図の中身は ontology/relations.csv")
    lines = [f"- {concepts[r['from']]['name']} → {concepts[r['to']]['name']}（{r['relation']}、{r['confidence']}）: {r['note']}  根拠: {r['evidence']}"
             for r in rels + upstream]
    notes(s, (page.get("notes", "") + "\n\nつながりと根拠:\n" + "\n".join(lines)).strip())


def page_chart(prs, page, data, ont, workdir: Path, idx: int):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    header(s, page)
    img = workdir / f"chart_{idx:02d}.png"
    last = draw_chart(data, page, img)
    s.shapes.add_picture(str(img), Inches(0.6), Inches(1.75), width=Inches(12.1))
    keys = [(l["source"], l["indicator"]) for l in page["lines"]] + \
           [(l["minus"]["source"], l["minus"]["indicator"]) for l in page["lines"] if "minus" in l]
    extra = "　灰色の帯: 米国の景気後退期（NBER、FRED USREC）" if page.get("recessions", True) else ""
    footer(s, source_line(data, keys) + extra)
    latest = "\n".join(f"- {k}: {v:,.2f}（{d:%Y-%m-%d}時点）" for k, (d, v) in last.items())
    urls = "\n".join(f"- {data.used.get(k, {}).get('url', '')}" for k in keys)
    notes(s, f"{page.get('notes', '')}\n\n最新値:\n{latest}\n\n出典URL:\n{urls}".strip())


def page_latest(prs, page, data, ont):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    header(s, page)
    concepts = {c["id"]: c["name"] for c in ont["concepts"]}
    rows = [l for l in ont["indicator_links"] if l["threshold"] != ""
            and (not page.get("concepts") or l["concept"] in page["concepts"])]
    want = page.get("indicators")
    if want:
        rows = [l for l in rows if l["indicator"] in want]
    table = [("指標", "分類", "最新値", "日付", "目安", "目安との関係")]
    for l in rows:
        try:
            ser = data.series(l["source"], l["indicator"], l["country_code"] or None).dropna()
        except SystemExit:
            continue
        d, v = ser.index[-1], ser.values[-1]
        th = float(l["threshold"])
        name = data.meta.get((l["source"], l["indicator"]), {}).get("name", l["indicator"])
        table.append((name[:34], concepts.get(l["concept"], ""), f"{v:,.2f}", f"{d:%Y-%m-%d}",
                      f"{th:g}", "上回る" if v > th else ("同じ" if v == th else "下回る")))
    nr, nc = len(table), len(table[0])
    shape = s.shapes.add_table(nr, nc, Inches(0.6), Inches(1.8), Inches(12.1), Inches(0.42) * nr)
    widths = [4.3, 2.0, 1.4, 1.5, 1.1, 1.8]
    for j, w in enumerate(widths):
        shape.table.columns[j].width = Inches(w)
    for i, row in enumerate(table):
        for j, val in enumerate(row):
            cell = shape.table.cell(i, j)
            cell.text = str(val)
            for p in cell.text_frame.paragraphs:
                if j >= 2:
                    p.alignment = PP_ALIGN.RIGHT if j in (2, 4) else PP_ALIGN.CENTER
                for r in p.runs:
                    r.font.size, r.font.name = Pt(13), PPT_FONT
                    r.font.bold = i == 0
                    r.font.color.rgb = rgb("#ffffff" if i == 0 else C_TEXT)
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb(C_ACCENT if i == 0 else ("#ffffff" if i % 2 else "#f5f7fa"))
    footer(s, "目安は ontology/indicator_links.csv の threshold（各指標の注記を参照）。「上回る／下回る」は事実だけを書いていて、良し悪しの判断ではない")
    meaning = "\n".join(f"- {l['indicator']}: 目安 {l['threshold']} … {l['note']}" for l in rows)
    notes(s, (page.get("notes", "") + "\n\n目安の意味:\n" + meaning).strip())


def page_blank(prs, page, data, ont):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    header(s, page)
    boxes = page.get("boxes", ["私の見立て", "根拠", "反対の見方"])
    w = (Inches(12.1) - Inches(0.3) * (len(boxes) - 1)) / len(boxes)
    for i, b in enumerate(boxes):
        x = Inches(0.6) + int((w + Inches(0.3)) * i)
        shp = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, Inches(1.9), int(w), Inches(4.7))
        shp.fill.solid(); shp.fill.fore_color.rgb = rgb("#f5f7fa"); shp.line.color.rgb = rgb("#b8c4d6")
        add_text(s, x + Inches(0.2), Inches(2.05), int(w) - Inches(0.4), Inches(0.5), b, 18, True)
        add_text(s, x + Inches(0.2), Inches(2.7), int(w) - Inches(0.4), Inches(0.5), "（ここに書く）", 14, color="#9aa7b8")
    notes(s, page.get("notes", ""))


def page_sources(prs, page, data, ont):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    header(s, {"title": page.get("title", "出典")})
    lines = [f"{m.get('name', k[1])}（{k[0]}/{k[1]}） {m.get('url', '')}" for k, m in sorted(data.used.items())]
    lines.append("景気後退期: NBER（FRED USREC） https://fred.stlouisfed.org/series/USREC")
    half = (len(lines) + 1) // 2
    for col, chunk in enumerate([lines[:half], lines[half:]]):
        add_text(s, Inches(0.6 + 6.15 * col), Inches(1.3), Inches(5.95), Inches(5.6), "\n".join(chunk), 9, color=C_SUB)
    notes(s, "\n".join(lines))


PAGES = {"title": page_title, "map": page_map, "latest": page_latest, "blank": page_blank, "sources": page_sources}


def build(spec_path: Path, db: Path, out_dir: Path) -> Path:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    setup_matplotlib()
    data = Data(db)
    ont = ont_mod.load()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / (spec_path.parent.name + "_charts")
    work.mkdir(exist_ok=True)
    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    data_date = spec.get("data_date") or dt.date.today().isoformat()
    for i, page in enumerate(spec["pages"]):
        page.setdefault("data_date", data_date)
        kind = page["type"]
        if kind == "chart":
            page_chart(prs, page, data, ont, work, i)
        else:
            PAGES[kind](prs, page, data, ont)
    out = out_dir / spec.get("file", spec_path.parent.name + ".pptx")
    prs.save(out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", help="decks/<名前>/deck.json")
    ap.add_argument("--db", help="SQLite のパス（無ければ Release から取得）")
    ap.add_argument("--out", default=str(ROOT / "out"))
    a = ap.parse_args()
    out = build(Path(a.spec), get_db(a.db), Path(a.out))
    print(f"できました: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
