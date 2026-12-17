"use strict";
// 静かな水の未来予測 — データサイト
// 画面: #/ トップ, #/t/<テーマ>, #/d/<指標>?c=JPN,USA, #/c 国一覧, #/c/<国>, #/all?q=..&t=.., #/about

const COLORS = ["#2a78d6", "#d0702a", "#2f9e6e", "#a05cc6", "#c4473a", "#6b7a8f"];
const MAX_COUNTRIES = 6;
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const view = $("#view"), qInput = $("#q"), sug = $("#suggest");

let D = null;                 // index.json
const cache = new Map();      // 指標id → 時系列
let charts = [];              // 表示中の Chart
const byId = new Map();       // 指標id → 指標
let countryByCode = new Map();

// ---------- 文字の正規化と検索 ----------
const norm = s => String(s ?? "").normalize("NFKC").toLowerCase()
  .replace(/[ァ-ヶ]/g, c => String.fromCharCode(c.charCodeAt(0) - 0x60))  // カタカナ→ひらがな
  .replace(/[\s・()（）「」、,.\-_/:]+/g, " ").trim();

const COUNTRY_ALIASES = {
  USA: ["米国", "アメリカ", "米", "us", "usa", "united states"], GBR: ["英国", "イギリス", "uk"], CHN: ["中国"],
  KOR: ["韓国"], DEU: ["ドイツ", "独"], FRA: ["フランス"], JPN: ["日本", "japan"], WLD: ["世界", "全世界", "world"],
  EMU: ["ユーロ圏", "ユーロ"], EUU: ["eu", "欧州連合"], RUS: ["ロシア"], TWN: ["台湾"], IND: ["インド"],
};
// 言い換え（キーワード → どれかに当たればOK）
const SYNONYMS = {
  "金": ["金価格", "金 価格", "gold", "金 マクロ", "金 コモディティ"], "ゴールド": ["金価格", "金 価格", "gold"],
  "景気後退": ["景気後退", "リセッション", "recession", "逆イールド", "金利差", "サーム"],
  "リセッション": ["景気後退", "リセッション", "recession", "金利差", "サーム"],
  "逆イールド": ["金利差"], "株": ["s&p", "株", "cape", "per"], "株価": ["株価", "s&p"], "ai": ["ai", "人工知能", "設備投資", "情報処理"],
  "少子化": ["出生率", "出生数", "tfr"], "高齢化": ["65歳", "老年", "年齢中央値", "平均寿命"],
  "物価": ["インフレ", "cpi", "物価", "pce"], "借金": ["債務"], "為替": ["円ドル", "ドル"], "円安": ["円ドル"],
  "原油": ["原油", "oil", "wti", "ブレント"], "石油": ["原油", "石油"], "失業": ["失業"], "雇用": ["雇用", "失業"],
  "バブル": ["バブル", "cape", "与信", "信用", "マージン", "バフェット"], "半導体": ["半導体", "nvidia", "micron", "intel"],
  "温暖化": ["co2", "温室効果"], "人口": ["人口"], "将来": ["ssp", "予測", "見通し", "推計"], "予測": ["予測", "見通し", "ssp", "推計"],
  "長短金利差": ["金利差", "逆イールド"], "金利差": ["金利差"], "s&p500": ["s&p", "cape", "シラー"], "s&p": ["s&p", "cape", "シラー"],
  "シラーper": ["cape", "シラー"], "per": ["cape", "per"], "設備投資": ["設備投資", "capex"],
  "えすあんどぴー": ["s&p"], "エスアンドピー": ["s&p"], "ナスダック": ["nasdaq"], "エヌビディア": ["nvidia"],
  "マイクロソフト": ["microsoft"], "グーグル": ["alphabet"], "アマゾン": ["amazon"], "メタ": ["meta"], "オラクル": ["oracle"],
};
// 言い換え表のキーも正規化しておく（カタカナのキーはひらがなで引かれるため）
const SYN = new Map(Object.entries(SYNONYMS).map(([k, v]) => [norm(k), v]));
// 話し言葉の飾り（音声入力や「日本の出生率を見せて」のような入力のため）
const SPOKEN = [["えすあんどぴー", "s&p"], ["えすぴー", "s&p"], ["じーでぃーぴー", "gdp"], ["しーぴーあい", "cpi"], ["えーあい", "ai"]];
const FILLERS = ["を見せて", "見せて", "を表示して", "を表示", "を調べて", "調べて", "を教えて", "教えて", "のグラフ", "グラフ", "の推移", "推移", "のデータ", "データ", "ください",
  "をみせて", "をみたい", "をひょうじして", "をひょうじ", "をしらべて", "についておしえて", "をおしえて", "について",
  "のぐらふ", "ぐらふ", "のすいい", "すいい", "のでーた", "でーた", "ください", "みせて", "おしえて"];
const PARTICLES = new Set(["の", "と", "を", "は", "が", "で", "に", "や", "も", "と の"]);
const cleanQuery = q => {
  let t = norm(q).replace(/[。、!?！？]/g, " ");
  for (const f of FILLERS) t = t.split(norm(f)).join(" ");
  for (const [a, b] of SPOKEN) t = t.split(a).join(b);
  return t;
};

let countryNames = [];  // [正規化名, 国コード]（長い順）
function buildCountryNames() {
  const list = [];
  for (const c of D.countries) {
    if (c.ja) list.push([norm(c.ja), c.code]);
    if (c.en && c.kind === "country") list.push([norm(c.en), c.code]);
    for (const a of COUNTRY_ALIASES[c.code] || []) list.push([norm(a), c.code]);
  }
  countryNames = list.filter(([n]) => n.length >= 2 || /[^\x00-\x7f]/.test(n)).sort((a, b) => b[0].length - a[0].length);
}

// 検索語から国を取り出す。「日本出生率」のように続けて書いても拾う
function splitQuery(q) {
  let rest = " " + cleanQuery(q) + " ";
  const found = [];
  for (const [n, code] of countryNames) {
    if (found.length >= MAX_COUNTRIES) break;
    const ascii = /^[\x00-\x7f]+$/.test(n);
    const i = ascii ? rest.indexOf(" " + n + " ") : rest.indexOf(n);
    if (i < 0) continue;
    if (n.length === 1 && rest.trim() !== n) {
      // 「米」「独」など1文字は、語の頭にあるときだけ国とみなす（「米国債」の米などを除くため2文字以上を優先）
      if (!(rest.slice(i - 1, i) === " ")) continue;
    }
    if (!found.includes(code)) found.push(code);
    rest = rest.slice(0, i) + " " + rest.slice(i + (ascii ? n.length + 2 : n.length)) ;
    rest = " " + rest.trim() + " ";
  }
  // 「日本の出生率」「日本と韓国の」のような助詞を外す
  const words = rest.trim().split(/[\sのと]+/).map(w => w.replace(/^(の|と|を|における)+/, "").replace(/(の|を|は)$/, ""))
    .filter(w => w && !PARTICLES.has(w));
  return {codes: found, words};
}

function hay(ind) {
  return ind._h ??= {
    n: norm(ind.n), o: norm(ind.o + " " + ind.i + " " + ind.s), t: norm(ind.t),
  };
}

function scoreInd(ind, words) {
  if (!words.length) return 1;
  const h = hay(ind);
  let total = 0, missed = 0;
  for (const w of words) {
    // 「金」1文字は「金利」「資金」にも当たるので、言い換え（金価格・gold・金関連の分野）だけで探す
    const alts = w === "金" ? SYN.get(w).map(norm) : [w, ...(SYN.get(w) || []).map(norm)];
    let best = 0;
    for (const a of alts) {
      const exact = a === w ? 1 : 0.8;
      if (h.n.startsWith(a)) best = Math.max(best, 100 * exact);
      else if (h.n.includes(a)) best = Math.max(best, 60 * exact);
      else if (h.t.includes(a)) best = Math.max(best, 25 * exact);
      else if (h.o.includes(a)) best = Math.max(best, 15 * exact);
    }
    if (!best) {
      // 言葉が2つ以上なら1つまでは外れてもよい（話し言葉の余計な語に強くするため）。外れた分は大きく減点
      if (words.length < 2 || missed++) return 0;
      total -= 40; continue;
    }
    total += best;
  }
  if (total <= 0) return 0;
  return total - Math.min(ind.n.length, 60) / 10;  // 同点なら短い名前を先に
}

function hasCountry(ind, code) {
  if (!ind.c.length) return code === "USA";  // 国コードなしの系列は米国のデータ
  const k = D.countries.findIndex(c => c.code === code);
  return ind.c.includes(k);
}

function search(q, limit = 200) {
  const {codes, words} = splitQuery(q);
  let res = [];
  for (const ind of D.inds) {
    if (codes.length && !codes.some(c => hasCountry(ind, c))) continue;
    const s = scoreInd(ind, words);
    if (s > 0) res.push([s + keyBoost(ind, codes), ind]);
  }
  res.sort((a, b) => b[0] - a[0]);
  return {codes, words, items: res.slice(0, limit).map(r => r[1]), total: res.length};
}
const keyBoost = (ind, codes) => (codes.length && D.country_key.includes(ind.id) ? 50 : 0) + (ind.c.length > 50 ? 2 : 0);

// ---------- 表示の補助 ----------
function fmt(v) {
  if (v == null || !isFinite(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e12) return (v / 1e12).toLocaleString("ja-JP", {maximumFractionDigits: 2}) + "兆";
  if (a >= 1e8) return (v / 1e8).toLocaleString("ja-JP", {maximumFractionDigits: 2}) + "億";
  if (a >= 1e5) return (v / 1e4).toLocaleString("ja-JP", {maximumFractionDigits: 1}) + "万";
  return v.toLocaleString("ja-JP", {maximumFractionDigits: a >= 100 ? 1 : a >= 1 ? 2 : 3});
}
const fmtX = x => typeof x === "number" ? `${x}年` : x.length >= 10 && x.endsWith("-01") ? `${x.slice(0, 4)}年${+x.slice(5, 7)}月` : x.replace(/-/g, "/");
const cname = code => { const c = countryByCode.get(code); return c ? (c.ja || c.en) : (code || "米国"); };
const indLink = (ind, codes) => `#/d/${ind.id}${codes && codes.length ? "?c=" + codes.join(",") : ""}`;
const span = ind => `${String(ind.f).slice(0, 4)}〜${String(ind.l).slice(0, 4)}`;

function setTitle(t) { document.title = t ? `${t} | 静かな水の未来予測` : "静かな水の未来予測"; }

function destroyCharts() { charts.forEach(c => c.destroy()); charts = []; }

async function loadSeries(id) {
  if (!cache.has(id)) cache.set(id, fetch(`s/${id}.json`).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }));
  return cache.get(id);
}

const recessionPlugin = {
  id: "rec",
  beforeDatasetsDraw(chart, _a, opts) {
    if (!opts.periods?.length) return;
    const {ctx, chartArea: a, scales: {x}} = chart;
    ctx.save(); ctx.fillStyle = "rgba(128,128,128,0.16)";
    for (const [s, e] of opts.periods) {
      const x0 = Math.max(x.getPixelForValue(new Date(s).getTime()), a.left), x1 = Math.min(x.getPixelForValue(new Date(e).getTime()), a.right);
      if (x1 > x0) ctx.fillRect(x0, a.top, x1 - x0, a.bottom - a.top);
    }
    ctx.restore();
  }
};

// series: [{label, data:[[x,y]...]}], kind: "year" | "date"
function drawChart(canvas, series, kind, {recessions = false, from = null} = {}) {
  const xv = x => kind === "year" ? x : new Date(x).getTime();
  const lo = from == null ? null : (kind === "year" ? from : new Date(`${from}-01-01`).getTime());
  const allX = series.flatMap(s => s.data.length ? [xv(s.data[s.data.length - 1][0])] : []);
  const hiX = allX.length ? Math.max(...allX) : null;
  const ch = new Chart(canvas, {
    type: "line",
    data: {datasets: series.map((s, k) => ({
      label: s.label, data: s.data.map(([x, y]) => ({x: xv(x), y})),
      borderColor: s.color || COLORS[k % COLORS.length], backgroundColor: s.color || COLORS[k % COLORS.length],
      borderWidth: 1.8, pointRadius: s.data.length < 40 ? 2 : 0, tension: 0, spanGaps: true,
      borderDash: s.dash ? [5, 4] : undefined,
    }))},
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, parsing: false, normalized: true,
      interaction: {mode: "nearest", axis: "x", intersect: false},
      scales: {
        x: kind === "year"
          ? {type: "linear", min: lo ?? undefined, max: hiX ?? undefined, ticks: {callback: v => String(v), maxTicksLimit: 8}, grid: {display: false}}
          : {type: "time", min: lo ?? undefined, max: hiX ?? undefined, time: {tooltipFormat: "yyyy/MM/dd"}, grid: {display: false}, ticks: {maxTicksLimit: 8}},
        y: {ticks: {callback: v => fmt(v)}},
      },
      plugins: {
        legend: {display: series.length > 1, labels: {boxWidth: 12}},
        tooltip: {callbacks: {
          title: items => items.length ? (kind === "year" ? `${items[0].raw.x}年` : new Date(items[0].raw.x).toLocaleDateString("ja-JP")) : "",
          label: it => `${it.dataset.label}: ${fmt(it.raw.y)}`,
        }},
        rec: {periods: recessions && kind === "date" ? D.recessions : []},
      },
    },
    plugins: [recessionPlugin],
  });
  charts.push(ch);
  return ch;
}

function sparkline(data, w = 160, h = 40) {
  const pts = data.slice(-Math.min(data.length, 240));
  const ys = pts.map(p => p[1]), lo = Math.min(...ys), hi = Math.max(...ys), r = hi - lo || 1;
  const d = pts.map((p, i) => `${(i / (pts.length - 1 || 1) * w).toFixed(1)},${(h - 2 - (p[1] - lo) / r * (h - 4)).toFixed(1)}`).join(" ");
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><polyline points="${d}" fill="none" stroke="currentColor" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
}

function indRow(ind, codes) {
  const nC = ind.c.length;
  const where = nC > 1 ? `${nC}か国・地域` : nC === 1 ? cname(D.countries[ind.c[0]].code) : "米国";
  return `<li><a href="${indLink(ind, codes)}"><span class="nm">${esc(ind.n)}</span>
    <span class="meta">${esc(ind.t || "その他")} ・ ${esc(where)} ・ ${esc(span(ind))} ・ ${esc(ind.s)}</span></a></li>`;
}

// ---------- 画面 ----------
function home() {
  setTitle("");
  const tiles = D.themes.map(t => {
    const c = t.charts[0], s = c?.series[0];
    const last = s?.data[s.data.length - 1];
    return `<a class="tile" href="#/t/${t.key}">
      <span class="tname">${esc(t.name)}</span><span class="lead">${esc(t.lead)}</span>
      ${s ? `<span class="kpi"><b>${fmt(last[1])}</b> <small>${esc(s.label)}・${esc(fmtX(last[0]))}</small></span>${sparkline(s.data)}` : ""}
      </a>`;
  }).join("");
  view.innerHTML = `
    ${insightCards(D.insights || [], "今日の示唆")}
    <div class="tiles">${tiles}</div>
    <p class="more-links"><a href="#/all">すべてのデータ（${D.inds.length.toLocaleString()}）</a><a href="#/c">国から探す</a></p>`;
}

// 公開データから自動で作った「示唆」（build_site.py → insights.py）
function insightCards(list, heading) {
  if (!list.length) return "";
  return `<section class="insights"><h2>${esc(heading)}</h2><div class="ins">${list.map(i => `
    <a class="insight" href="${esc(i.href)}">
      <span class="ith">${esc(i.theme)}</span>
      <b class="ifig">${esc(i.figure)}</b>
      <span class="itx">${esc(i.title)}</span>
      <small>${esc(i.label)}</small>
    </a>`).join("")}</div></section>`;
}

function themeCounts(items = D.inds) {
  const m = new Map();
  for (const i of items) m.set(i.t || "その他", (m.get(i.t || "その他") || 0) + 1);
  return [...m].sort((a, b) => b[1] - a[1]);
}

function themePage(key) {
  const t = D.themes.find(x => x.key === key);
  if (!t) return notFound();
  setTitle(t.name);
  const related = D.inds.filter(i => t.related.includes(i.t)).sort((a, b) => t.related.indexOf(a.t) - t.related.indexOf(b.t));
  view.innerHTML = `
    <nav class="crumb"><a href="#/">トップ</a> › ${esc(t.name)}</nav>
    <h2 class="page-h">${esc(t.name)}</h2>
    ${insightCards((D.insights || []).filter(i => i.theme === t.name), "いまの示唆")}
    ${key === "gold" && D.gold ? goldDeep(D.gold) : ""}
    ${D.deep && D.deep[key] ? deepView(D.deep[key]) : ""}
    <div class="grid">${t.charts.map((c, k) => `
      <article class="card"><h3>${esc(c.title)}</h3>${c.desc ? `<p>${esc(c.desc)}</p>` : ""}
        <div class="canvas"><canvas id="tc${k}"></canvas></div>
        <p class="links">${c.series.filter(s => s.id).map(s => `<a href="#/d/${s.id}">${esc(s.label)} を開く</a>`).join(" ")}</p>
      </article>`).join("")}</div>
    <details class="fold"><summary>関連データ（${related.length}件）</summary>
      <input class="filter" id="rf" type="search" placeholder="この中から絞り込み">
      <ul class="list" id="rl"></ul></details>`;
  t.charts.forEach((c, k) => {
    const kind = typeof c.series[0].data[0]?.[0] === "number" ? "year" : "date";
    drawChart($(`#tc${k}`), c.series, kind, {recessions: true});
  });
  listWithFilter($("#rf"), $("#rl"), related);
}

// 金の掘り下げ（build_site.py → gold_deep.py）。問い「いつが買い時か」「長期でどこまで上がるか」に数字で答える材料
function goldDeep(G) {
  const n = G.now, N = G.notes || {}, sp = N.spot || {}, d = G.downside, up = G.upside;
  const yen = v => v == null ? "―" : `${Number(v).toLocaleString()}ドル`;
  const pct = v => v == null ? "―" : `${v > 0 ? "+" : ""}${v}%`;
  const link = (id, text) => id ? `<a href="#/d/${id}">${esc(text)}</a>` : esc(text);
  const src = (u, t = "出典") => u ? ` <a class="src" href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a>` : "";
  const span = m => m == null ? "―" : m < 24 ? `${m}か月` : `${Math.floor(m / 12)}年${m % 12 ? `${m % 12}か月` : ""}`;
  const lit = G.signals.filter(x => x.on).length;
  const kpis = [
    ["金（月平均）", yen(n.price), `${n.asof}・最高値 ${yen(n.peak)}（${n.peak_at}）`],
    ["最高値から", pct(n.dd), `1年前比 ${pct(n.yoy)}`],
    ["銀の最高値から", pct(n.silver_dd), `銀 ${n.silver}ドル（${n.silver_peak_at}が最高値）`],
    ["金銀比価", n.gs != null ? `${n.gs}倍` : "―", `金の最高値時は${n.gs_at_peak ?? "―"}倍`],
    ["1980年の天井（いまのドル）", yen(n.real_1980), "月平均675ドルを物価調整"],
  ].map(([a, b, c]) => `<div class="gk"><small>${esc(a)}</small><b>${esc(b)}</b><span>${esc(c)}</span></div>`).join("");
  const spot = sp.price ? `<p class="note">日々の値（報道ベース）: ${esc(sp.date)} の金は${yen(sp.price)}、銀は${sp.silver}ドル。
    ${esc(sp.intraday_peak_date)} の日中最高値 約${yen(sp.intraday_peak)} から${pct(Math.round((sp.price / sp.intraday_peak - 1) * 1000) / 10)}、
    ${esc(sp.recent_low_date)} に${yen(sp.recent_low)}まで下げた。${src(sp.src)}</p>` : "";
  const eps = G.episodes.map(e => `<tr${e.ongoing ? ' class="now"' : ""}><td>${esc(e.peak)}〜${e.ongoing ? "（今回）" : ""}</td>
    <td>${yen(e.peak_v)} → ${yen(e.trough_v)}</td><td>${e.dd}%</td><td>${span(e.to_trough)}${e.ongoing ? "（途中）" : ""}</td>
    <td>${span(e.recover)}</td><td>${e.if_now ? yen(e.if_now) : "―"}</td></tr>`).join("");
  const wgc = (N.wgc_scenarios || []).map(x => `<tr><td>${esc(x.name)}</td><td>${pct(x.lo)}〜${pct(x.hi)}</td><td>${yen(x.lo_price)}〜${yen(x.hi_price)}</td></tr>`).join("");
  const sig = G.signals.map(x => `<tr><td><span class="dot${x.on ? " on" : ""}">${x.on ? "点灯" : "まだ"}</span></td>
    <td>${esc(x.name)}</td><td>${esc(x.value)}<br><small>${esc(x.asof)}</small></td><td>${esc(x.rule)}</td></tr>`).join("");
  const fc = (N.forecasts || []).map(f => `<tr><td>${esc(f.who)}</td><td>${esc(f.target)}</td><td>${esc(f.when)}</td><td>${esc(f.note)}${src(f.src)}</td></tr>`).join("");
  const ups = up ? up.rows.map(r => `<tr${r.name === "いま" ? ' class="now"' : ""}><td>${esc(r.name)}${r.when ? `<br><small>${esc(r.when)}</small>` : ""}</td>
    <td>${r.cov}%</td><td>${yen(r.price)}</td><td>${r.future != null ? yen(r.future) : "―"}</td></tr>`).join("") : "";
  return `<section class="deep">
    <h2>いまの位置</h2>
    <div class="gks">${kpis}</div>${spot}

    <h2>まだ下がるのか</h2>
    ${N.drivers ? `<p class="sub">下げている理由（${esc(N.asof)}時点の報道）</p><ul class="drv">${N.drivers.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    <h3>過去の大調整と比べる（月平均・30%以上の下落）</h3>
    <div class="tw"><table class="gt"><tr><th>局面</th><th>高値→安値</th><th>下落率</th><th>底まで</th><th>高値を取り戻すまで</th><th>同じ深さを今回に当てると</th></tr>${eps}</table></div>
    ${d ? `<p class="note">過去${d.n}回の大調整は${d.max_dd}〜${d.min_dd}%。今回の最高値${yen(n.peak)}に当てはめると、下値の目安は${yen(d.hi)}（浅い場合）〜${yen(d.lo)}（1980年型）。今回はいま${n.dd}%。</p>` : ""}
    ${wgc ? `<h3>WGC（ワールド・ゴールド・カウンシル）の2027年シナリオ</h3>
    <div class="tw"><table class="gt"><tr><th>シナリオ</th><th>変化率</th><th>${yen(sp.price)}に当てると</th></tr>${wgc}</table></div>
    <p class="note">${esc(N.sensitivity || "")}${src(N.wgc_src)}</p>` : ""}

    <h2>買い時のサイン <small>${G.signals.length}つ中${lit}つ点灯</small></h2>
    <p class="sub">過去の底入れでは「金利が上がらなくなる」「ドルが下がる」「価格が平均線を取り戻す」がそろってきた。公開データから毎週自動で判定。</p>
    <div class="tw"><table class="gt sig"><tr><th></th><th>指標</th><th>いま</th><th>点灯の条件</th></tr>${sig}</table></div>
    <p class="links">${link(G.links.ff, "政策金利")} ${link(G.links.ry, "10年実質金利")} ${link(G.links.dx, "ドル指数")} ${link(G.links.silver, "銀価格")}</p>

    <h2>長期でどこまで上がるか</h2>
    ${fc ? `<h3>金融機関の予想（${esc(N.asof)}時点の報道）</h3>
    <div class="tw"><table class="gt"><tr><th>機関</th><th>予想</th><th>時期</th><th>備考</th></tr>${fc}</table></div>` : ""}
    ${up ? `<h3>米国の保有金がマネーをどれだけ裏付けるか</h3>
    <p class="sub">米国の公的金保有（8,133トン）の時価 ÷ M2（${up.m2}兆ドル、${esc(up.m2_asof)}）。過去の天井と同じ比率になる金価格。${up.target_year}年はM2が過去10年の平均（年${up.cagr}%）で増えた場合。</p>
    <div class="tw"><table class="gt"><tr><th>物差し</th><th>保有金÷M2</th><th>いまのM2で</th><th>${up.target_year}年なら</th></tr>${ups}</table></div>` : ""}
    <p class="note">ここの数字は動画の材料で、売買の助言ではありません。月平均は世界銀行 Pink Sheet、金利・ドル・M2・CPIは FRED。報道ベースの数字は collector/notes/gold_outlook.json で手動更新。</p>
  </section>`;
}

// リセッション・S&P500・AIの掘り下げ（build_site.py → theme_deep.py）。どのテーマも同じ形のブロックで描く
function deepView(T) {
  const th = cols => `<tr>${cols.map(c => `<th>${esc(c)}</th>`).join("")}</tr>`;
  const block = b => {
    if (b.t === "kpis") return `<div class="gks">${b.items.map(([a, v, c]) =>
      `<div class="gk"><small>${esc(a)}</small><b>${esc(v)}</b><span>${esc(c || "")}</span></div>`).join("")}</div>`;
    if (b.t === "table") return `${b.title ? `<h3>${esc(b.title)}</h3>` : ""}
      <div class="tw"><table class="gt">${th(b.cols)}${b.rows.map((r, k) =>
        `<tr${(b.hl || []).includes(k) ? ' class="now"' : ""}>${r.map(c => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</table></div>
      ${b.note ? `<p class="note">${esc(b.note)}</p>` : ""}`;
    if (b.t === "signals") return `<div class="tw"><table class="gt sig">${th(["", "サイン", "いま", "点灯の条件", "過去の実績"])}${b.items.map(x =>
      `<tr><td><span class="dot${x.on ? " on warn" : ""}">${x.on ? "点灯" : "消灯"}</span></td><td>${esc(x.name)}</td>
       <td>${esc(x.value)}<br><small>${esc(x.asof)}</small></td><td>${esc(x.rule)}</td><td><small>${esc(x.track || "―")}</small></td></tr>`).join("")}</table></div>`;
    if (b.t === "p") return `<p class="note">${esc(b.text)}</p>`;
    if (b.t === "links") return `<p class="links">${b.items.map(([id, t]) => `<a href="#/d/${id}">${esc(t)}</a>`).join(" ")}</p>`;
    return "";
  };
  return `<section class="deep">
    <p class="q">問い: <b>${esc(T.q)}</b> <small>${esc(T.lit)}</small></p>
    ${T.sections.map(s => `<h2>${esc(s.h)}</h2>${s.sub ? `<p class="sub">${esc(s.sub)}</p>` : ""}${s.blocks.map(block).join("")}`).join("")}
    <p class="note">${esc(T.note)}</p>
  </section>`;
}

function listWithFilter(input, ul, items, codes = [], first = 20) {
  let limit = first;
  const render = () => {
    const words = norm(input.value).split(/\s+/).filter(Boolean);
    const rows = words.length ? items.map(i => [scoreInd(i, words), i]).filter(r => r[0] > 0).sort((a, b) => b[0] - a[0]).map(r => r[1]) : items;
    ul.innerHTML = (rows.slice(0, limit).map(i => indRow(i, codes)).join("") || `<li class="empty">見つかりませんでした</li>`) +
      (rows.length > limit ? `<li class="more"><button type="button">残り ${rows.length - limit} 件を表示</button></li>` : "");
  };
  ul.addEventListener("click", e => { if (e.target.closest(".more button")) { limit = Infinity; render(); } });
  input.addEventListener("input", () => { limit = first; render(); }); render();
}

function allPage(params) {
  const q = params.get("q") || "", t = params.get("t") || "";
  setTitle(q ? `「${q}」の検索結果` : t || "すべてのデータ");
  if (q && qInput.value !== q) qInput.value = q;
  let res = q ? search(q, 1000) : {codes: [], words: [], items: D.inds, total: D.inds.length};
  let items = t ? res.items.filter(i => (i.t || "その他") === t) : res.items;
  const cats = themeCounts(res.items).map(([name, n]) =>
    `<a class="chip ${name === t ? "on" : ""}" href="#/all?${new URLSearchParams({...(q && {q}), ...(name !== t && {t: name})})}">${esc(name)} <small>${n}</small></a>`).join("");
  const countryHits = res.codes.map(c => `<a class="country-hit" href="#/c/${c}"><b>${esc(cname(c))}</b> のデータをまとめて見る →</a>`).join("");
  view.innerHTML = `
    <nav class="crumb"><a href="#/">トップ</a> › ${q ? "検索" : "すべてのデータ"}</nav>
    <h2 class="page-h">${q ? `「${esc(q)}」 <small>${items.length.toLocaleString()} 件</small>` : `すべてのデータ <small>${items.length.toLocaleString()} 件</small>`}</h2>
    ${countryHits}
    <div class="chips cats">${cats}</div>
    <ul class="list">${items.slice(0, 500).map(i => indRow(i, res.codes)).join("") ||
      `<li class="empty">見つかりませんでした。言葉を短くするか、<a href="#/all">すべてのデータ</a>から分野で探してみてください。</li>`}</ul>
    ${items.length > 500 ? `<p class="note">先頭500件を表示しています。言葉を足して絞り込んでください。</p>` : ""}`;
}

function countriesPage() {
  setTitle("国から探す");
  const list = [...D.countries].filter(c => c.code);
  const nm = c => c.ja || c.en;
  const countries = list.filter(c => c.kind === "country").sort((a, b) => nm(a).localeCompare(nm(b), "ja"));
  const prefs = list.filter(c => c.kind === "pref").sort((a, b) => a.code < b.code ? -1 : 1);
  const regions = list.filter(c => c.kind === "region").sort((a, b) => (b.ja ? 1 : 0) - (a.ja ? 1 : 0) || nm(a).localeCompare(nm(b), "ja"));
  const chip = c => `<a class="chip country" data-k="${esc(norm(nm(c) + " " + c.en + " " + c.code + " " + (COUNTRY_ALIASES[c.code] || []).join(" ")))}" href="#/c/${esc(c.code)}">${esc(nm(c))}</a>`;
  view.innerHTML = `
    <nav class="crumb"><a href="#/">トップ</a> › 国から探す</nav>
    <h2 class="page-h">国から探す</h2>
    <input class="filter" id="cf" type="search" placeholder="国名で絞り込み（日本語・英語どちらでも）">
    <h3>主要国</h3><div class="chips">${D.major.map(c => chip(countryByCode.get(c))).join("")}</div>
    <h3>国・地域（${countries.length}）</h3><div class="chips cgrid">${countries.map(chip).join("")}</div>
    ${prefs.length ? `<h3>日本の都道府県（${prefs.length}）</h3><div class="chips cgrid">${prefs.map(chip).join("")}</div>` : ""}
    <h3>地域・グループ（${regions.length}）</h3><div class="chips cgrid">${regions.map(chip).join("")}</div>`;
  $("#cf").addEventListener("input", e => {
    const k = norm(e.target.value);
    view.querySelectorAll(".cgrid .chip").forEach(a => a.hidden = k && !a.dataset.k.includes(k));
  });
}

async function countryPage(code) {
  const c = countryByCode.get(code);
  if (!c) return notFound();
  setTitle(cname(code));
  const k = D.countries.indexOf(c);
  const order = ["人口", "経済", "将来シナリオ", "政治", "社会", "環境", "エネルギー", "エネルギー転換"];
  const rank = i => { const r = order.indexOf(i.t); return r < 0 ? order.length : r; };
  const avail = D.inds.filter(i => i.c.includes(k) || (!i.c.length && code === "USA")).sort((a, b) => rank(a) - rank(b));
  const keys = D.country_key.map(id => byId.get(id)).filter(i => i && avail.includes(i));
  view.innerHTML = `
    <nav class="crumb"><a href="#/">トップ</a> › <a href="#/c">国から探す</a> › ${esc(cname(code))}</nav>
    <h2 class="page-h">${esc(cname(code))} <small>${c.ja && c.en ? esc(c.en) + " ・ " : ""}${avail.length} 指標</small></h2>
    ${keys.length ? `<div class="grid small">${keys.map((i, n) => `
      <article class="card"><h3><a href="${indLink(i, [code])}">${esc(i.n)}</a></h3>
        <p class="kpi" id="kk${n}"></p><div class="canvas"><canvas id="kc${n}"></canvas></div></article>`).join("")}</div>` : ""}
    <section><h2>${esc(cname(code))}のすべてのデータ</h2>
      <input class="filter" id="cf" type="search" placeholder="この国のデータから絞り込み（例: 人口, 債務）">
      <ul class="list" id="cl"></ul></section>`;
  listWithFilter($("#cf"), $("#cl"), avail, [code]);
  const token = route.token;
  keys.forEach(async (i, n) => {
    const s = await loadSeries(i.id).catch(() => null);
    if (token !== route.token || !s) return;
    const data = s.d[code] || s.d[""] || [];
    const last = data[data.length - 1];
    if (last) $(`#kk${n}`).innerHTML = `<b>${fmt(last[1])}</b> <small>${esc(fmtX(last[0]))}</small>`;
    drawChart($(`#kc${n}`), [{label: cname(code), data}], s.x);
  });
}

async function indicatorPage(id, params) {
  const ind = byId.get(id);
  if (!ind) return notFound();
  setTitle(ind.n);
  view.innerHTML = `<p class="loading">読み込み中…</p>`;
  const token = route.token;
  let s;
  try { s = await loadSeries(id); } catch { view.innerHTML = `<p class="empty">データを読み込めませんでした。</p>`; return; }
  if (token !== route.token) return;
  const avail = Object.keys(s.d);
  const multi = avail.length > 1;
  let sel = (params.get("c") || "").split(",").filter(c => avail.includes(c));
  if (!sel.length) sel = multi ? ["JPN", "USA", "WLD", "CHN"].filter(c => avail.includes(c)).slice(0, 3) : [];
  if (!sel.length) sel = [avail[0]];
  let range = params.get("r") || "all";
  const isSsp = ind.s === "ipcc_ssp" && /^SSP\d_/.test(ind.i);
  let ssp = params.get("ssp") === "1" && isSsp;
  const theme = D.themes.find(t => t.related.includes(ind.t));

  view.innerHTML = `
    <nav class="crumb"><a href="#/">トップ</a> › ${theme ? `<a href="#/t/${theme.key}">${esc(theme.name)}</a>` : `<a href="#/all?t=${encodeURIComponent(ind.t)}">${esc(ind.t || "その他")}</a>`} › ${esc(ind.n)}</nav>
    <h2 class="page-h">${esc(ind.n)}</h2>
    <p class="sub">${esc(span(ind))} ・ 出典: ${ind.u ? `<a href="${esc(ind.u)}" target="_blank" rel="noopener">${esc(ind.s)}</a>` : esc(ind.s)}</p>
    ${multi ? `<div class="picker">
      <div class="sel" id="sel"></div>
      <div class="add"><input id="addc" type="search" autocomplete="off" placeholder="＋ 国を追加" aria-label="国・地域を追加"><ul id="addl" class="dd" hidden></ul></div>
    </div>` : ""}
    <div class="toolbar">
      <div class="seg" id="range">${[["all", "全期間"], ["50", "50年"], ["20", "20年"], ["10", "10年"]].map(([v, l]) => `<button data-r="${v}">${l}</button>`).join("")}</div>
      ${isSsp ? `<label class="toggle"><input type="checkbox" id="ssp"> 5シナリオ比較</label>` : ""}
      <span class="grow"></span>
      <button id="csv">CSV</button>
    </div>
    <div class="card big"><div class="canvas"><canvas id="main"></canvas></div><p class="note" id="cnote"></p></div>
    <table class="latest" id="latest"></table>`;

  const sspSiblings = async () => {
    const out = [];
    for (let k = 1; k <= 5; k++) {
      const sib = byId.get(ind.id.replace(/SSP\d_/, `SSP${k}_`));
      if (!sib) continue;
      const ss = await loadSeries(sib.id).catch(() => null);
      if (ss?.d[sel[0]]) out.push({label: sib.n.split(" ")[0], data: ss.d[sel[0]]});
    }
    return out;
  };

  const sync = () => {
    const p = new URLSearchParams();
    if (multi) p.set("c", sel.join(","));
    if (range !== "all") p.set("r", range);
    if (ssp) p.set("ssp", "1");
    const h = `#/d/${id}${p.toString() ? "?" + p.toString().replace(/%2C/g, ",") : ""}`;
    if (location.hash !== h) history.replaceState(null, "", h);  // hashchange は起きないので画面は作り直さない
  };

  let lines = [];
  const draw = async () => {
    destroyCharts();
    lines = ssp ? await sspSiblings() : sel.map(c => ({label: multi ? cname(c) : ind.n, data: s.d[c] || [], code: c}));
    if (token !== route.token) return;
    let from = null;
    if (range !== "all") {
      const lastX = Math.max(...lines.flatMap(l => l.data.length ? [s.x === "year" ? l.data[l.data.length - 1][0] : +l.data[l.data.length - 1][0].slice(0, 4)] : []));
      from = lastX - +range;
    }
    const usOnly = sel.every(c => c === "" || c === "USA");
    drawChart($("#main"), lines, s.x, {recessions: usOnly, from});
    $("#cnote").textContent = usOnly && s.x === "date" ? "灰色の帯は米国の景気後退期（NBER）です。" : "";
    $("#latest").innerHTML = `<thead><tr><th>${ssp ? "シナリオ" : multi ? "国・地域" : ""}</th><th>最新</th><th>時点</th></tr></thead><tbody>` +
      lines.map((l, k) => {
        const last = l.data[l.data.length - 1];
        if (!last) return `<tr><td><i style="background:${COLORS[k % COLORS.length]}"></i>${esc(l.label)}</td><td colspan="2">データなし</td></tr>`;
        return `<tr><td><i style="background:${COLORS[k % COLORS.length]}"></i>${esc(l.label)}</td><td><b>${fmt(last[1])}</b></td><td>${esc(fmtX(last[0]))}</td></tr>`;
      }).join("") + "</tbody>";
    view.querySelectorAll("#range button").forEach(b => b.classList.toggle("on", b.dataset.r === range));
    if (multi) renderPicker();
    sync();
  };

  const renderPicker = () => {
    $("#sel").innerHTML = ssp
      ? `<span class="pill">${esc(cname(sel[0]))}</span><small>シナリオ比較は1か国ずつ表示します</small>`
      : sel.map((c, k) => `<span class="pill" style="--c:${COLORS[k % COLORS.length]}">${esc(cname(c))}${sel.length > 1 ? `<button data-x="${esc(c)}" aria-label="${esc(cname(c))}を外す">×</button>` : ""}</span>`).join("");
  };

  if (multi) {
    $(".picker").addEventListener("click", e => {
      const x = e.target.closest("[data-x]"), a = e.target.closest("[data-a]");
      if (x) { sel = sel.filter(c => c !== x.dataset.x); draw(); }
      if (a) addCountry(a.dataset.a);
    });
    const addc = $("#addc"), addl = $("#addl");
    const addCountry = c => {
      if (ssp) { sel = [c]; }
      else if (!sel.includes(c)) { sel = [...sel, c].slice(-MAX_COUNTRIES); }
      addc.value = ""; addl.hidden = true; draw();
    };
    const opts = avail.filter(Boolean).map(c => ({c, k: norm(cname(c) + " " + (countryByCode.get(c)?.en || "") + " " + c + " " + (COUNTRY_ALIASES[c] || []).join(" "))}));
    let active = 0, shown = [];
    const renderOpts = () => {
      const k = norm(addc.value);
      shown = opts.filter(o => !sel.includes(o.c) && (!k || o.k.includes(k)))
        .sort((a, b) => (D.major.includes(b.c) - D.major.includes(a.c)) || (countryByCode.get(b.c)?.kind === "country") - (countryByCode.get(a.c)?.kind === "country")).slice(0, 12);
      active = 0;
      addl.innerHTML = shown.map((o, n) => `<li role="option" data-c="${esc(o.c)}" class="${n === active ? "on" : ""}">${esc(cname(o.c))}</li>`).join("") || `<li class="empty">見つかりません</li>`;
      addl.hidden = false;
    };
    addc.addEventListener("input", renderOpts);
    addc.addEventListener("focus", renderOpts);
    addc.addEventListener("blur", () => setTimeout(() => addl.hidden = true, 150));
    addc.addEventListener("keydown", e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); active = (active + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % (shown.length || 1);
        addl.querySelectorAll("li").forEach((li, n) => li.classList.toggle("on", n === active));
      } else if (e.key === "Enter" && shown[active]) { e.preventDefault(); addCountry(shown[active].c); }
      else if (e.key === "Escape") addl.hidden = true;
    });
    addl.addEventListener("mousedown", e => { const li = e.target.closest("[data-c]"); if (li) { e.preventDefault(); addCountry(li.dataset.c); } });
  }
  $("#range").addEventListener("click", e => { const b = e.target.closest("[data-r]"); if (b) { range = b.dataset.r; draw(); } });
  if (isSsp) { $("#ssp").checked = ssp; $("#ssp").addEventListener("change", e => { ssp = e.target.checked; if (ssp) sel = [sel[0]]; draw(); }); }
  $("#csv").addEventListener("click", () => downloadCsv(ind, lines, s.x));
  draw();
}

function downloadCsv(ind, lines, kind) {
  const xs = [...new Set(lines.flatMap(l => l.data.map(p => p[0])))].sort((a, b) => a < b ? -1 : a > b ? 1 : 0);
  const maps = lines.map(l => new Map(l.data));
  const q = v => /[",\n]/.test(v) ? `"${String(v).replace(/"/g, '""')}"` : v;
  const rows = [[kind === "year" ? "年" : "日付", ...lines.map(l => q(l.label))].join(",")];
  for (const x of xs) rows.push([x, ...maps.map(m => m.has(x) ? m.get(x) : "")].join(","));
  rows.push("", q(`出典: ${ind.s}${ind.u ? " " + ind.u : ""}（静かな水の未来予測 データサイトより）`));
  const blob = new Blob(["﻿" + rows.join("\n")], {type: "text/csv"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = `${ind.id}.csv`; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function aboutPage() {
  setTitle("データについて");
  const st = [];
  for (const m of Object.values(D.manifests)) for (const [name, r] of Object.entries(m.sources || m)) {
    if (typeof r === "object" && r) st.push(`<tr><td>${esc(name)}</td><td>${r.status === "ok" ? "✅ 取得" : "⚠️ 失敗"}</td><td>${r.rows ? Number(r.rows).toLocaleString() : ""}</td></tr>`);
  }
  view.innerHTML = `
    <nav class="crumb"><a href="#/">トップ</a> › データについて</nav>
    <h2 class="page-h">データのダウンロード・出典について</h2>
    <p>このサイトのデータは、世界銀行・FRB・BIS・Our World in Data などの公開データを毎週自動で集めたものです。
      各グラフのページから、表示中のデータをCSVで保存できます。</p>
    <p>全データ（SQLite・CSV）は <a href="${esc(D.release_url || "https://github.com/akashin0730/future-data/releases")}">こちら</a>。
      形式は縦持ち（source, indicator, country_code, country_name, date, value）です。</p>
    <p class="note">各データの著作権は出典元にあります。利用時は出典を明記してください。株価（Yahoo）・予測市場・一部の第三者系列など、再配布が認められていないデータはこのサイトには載せていません。</p>
    <h3>取得状況</h3>
    <table class="status"><thead><tr><th>ソース</th><th>状態</th><th>件数</th></tr></thead><tbody>${st.join("")}</tbody></table>`;
}

function notFound() {
  setTitle("見つかりません");
  view.innerHTML = `<p class="empty">ページが見つかりませんでした。<a href="#/">トップへ戻る</a></p>`;
}

// ---------- ルーター ----------
const route = {token: 0};
function router() {
  route.token++;
  destroyCharts();
  if (Date.now() - toastAt > 1500) $("#toast").hidden = true;  // 音声検索の結果表示は、移動した直後のページにだけ出す
  closeSuggest();
  const h = location.hash.replace(/^#\/?/, "");
  const [path, qs = ""] = h.split("?");
  const parts = path.split("/").map(decodeURIComponent);
  const params = new URLSearchParams(qs);
  const isHome = !parts[0];
  document.body.classList.toggle("home", isHome);
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", path.startsWith(a.dataset.nav) && !!path));
  if (parts[0] !== "all") qInput.value = "";
  if (isHome) home();
  else if (parts[0] === "t") themePage(parts[1]);
  else if (parts[0] === "d") indicatorPage(parts[1], params);
  else if (parts[0] === "c" && parts[1]) countryPage(parts[1]);
  else if (parts[0] === "c") countriesPage();
  else if (parts[0] === "all") allPage(params);
  else if (parts[0] === "about") aboutPage();
  else notFound();
  if (!isHome) window.scrollTo(0, 0);
}

// ---------- 上部の検索窓（候補をその場で出す） ----------
let sugItems = [], sugActive = -1;
function closeSuggest() { sug.hidden = true; qInput.setAttribute("aria-expanded", "false"); sugActive = -1; }
function openSuggest() {
  const q = qInput.value.trim();
  if (!q || !D) return closeSuggest();
  const res = search(q, 8);
  sugItems = [];
  for (const c of res.codes) if (!res.words.length) sugItems.push({href: `#/c/${c}`, html: `<span class="badge">国</span><b>${esc(cname(c))}</b> のデータを見る`});
  for (const i of res.items.slice(0, 8 - sugItems.length)) {
    sugItems.push({href: indLink(i, res.codes.filter(c => hasCountry(i, c))),
      html: `<span class="nm">${esc(i.n)}</span><span class="meta">${res.codes.length ? esc(res.codes.map(cname).join("・")) + " ・ " : ""}${esc(i.t || "")} ・ ${esc(span(i))}</span>`});
  }
  sugItems.push({href: `#/all?q=${encodeURIComponent(q)}`, html: `<span class="all">「${esc(q)}」の結果をすべて見る（${res.total}件）</span>`});
  sugActive = -1;
  sug.innerHTML = sugItems.map((s, n) => `<li role="option" id="sg${n}"><a href="${esc(s.href)}" tabindex="-1">${s.html}</a></li>`).join("");
  sug.hidden = false; qInput.setAttribute("aria-expanded", "true");
}
function moveSuggest(d) {
  if (sug.hidden) return openSuggest();
  sugActive = (sugActive + d + sugItems.length) % sugItems.length;
  sug.querySelectorAll("li").forEach((li, n) => li.classList.toggle("on", n === sugActive));
  qInput.setAttribute("aria-activedescendant", `sg${sugActive}`);
}
qInput.addEventListener("input", openSuggest);
qInput.addEventListener("focus", openSuggest);
qInput.addEventListener("keydown", e => {
  if (e.key === "ArrowDown") { e.preventDefault(); moveSuggest(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveSuggest(-1); }
  else if (e.key === "Escape") { closeSuggest(); qInput.blur(); }
  else if (e.key === "Enter" && !e.isComposing) {
    e.preventDefault();
    const q = qInput.value.trim();
    closeSuggest();
    if (sugActive >= 0) { location.hash = sugItems[sugActive].href; qInput.blur(); }
    else if (q) { runQuery(q); qInput.blur(); }
  }
});
document.addEventListener("click", e => { if (!e.target.closest(".search")) closeSuggest(); });
sug.addEventListener("mousedown", e => e.preventDefault());  // クリック前に入力欄のフォーカスが外れて候補が消えないように
document.addEventListener("keydown", e => {
  if (e.key === "/" && !/input|textarea/i.test(document.activeElement.tagName)) { e.preventDefault(); qInput.focus(); qInput.select(); }
});

// ---------- 音声検索 ----------
// ブラウザの音声認識（Web Speech API）を使う。Chrome・Edge・Safari で動き、Firefox は非対応（ボタンを出さない）。
// 認識した文字は検索と同じ入口 runQuery() に渡すので、あとで別の入力（Claude との連携など）を足すときもここを使う。
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const micBtn = $("#mic"), toast = $("#toast");

// 検索の入口。via: "type" | "voice"。音声は一番合う結果をそのまま開き、ほかの候補へのリンクを出す
function runQuery(q, {via = "type"} = {}) {
  q = q.trim();
  if (!q || !D) return;
  if (via !== "voice") { location.hash = `#/all?q=${encodeURIComponent(q)}`; return; }
  // テーマ名だけを言ったときはテーマのページへ
  const theme = themeFor(q);
  if (theme) { closeSuggest(); qInput.blur(); location.hash = `#/t/${theme}`; showToast(`🎤「${esc(q)}」→ テーマ`); return; }
  const res = search(q, 5);
  const all = `#/all?q=${encodeURIComponent(q)}`;
  let target = all, label = "";
  if (res.items.length) {
    const top = res.items[0];
    target = indLink(top, res.codes.filter(c => hasCountry(top, c)));
    label = top.n + (res.codes.length ? `（${res.codes.map(cname).join("・")}）` : "");
  } else if (res.codes.length) {
    target = `#/c/${res.codes[0]}`; label = cname(res.codes[0]);
  }
  closeSuggest(); qInput.blur();
  location.hash = target;
  showToast(`🎤「${esc(q)}」${label ? ` → ${esc(label)}` : " の候補が見つかりませんでした"}　<a href="${all}">ほかの候補（${res.total}件）</a>`);
}

const THEME_WORDS = {recession: ["リセッション", "景気後退", "不況"], gold: ["金", "ゴールド", "金相場"],
  sp500: ["s&p500", "s&p", "米国株", "アメリカ株"], ai: ["aiバブル", "ai", "ai投資", "人工知能"],
  private_credit: ["プライベートクレジット", "プライベート・クレジット", "bdc", "私募クレジット"], population: ["人口", "人口減少", "少子化"]};
function themeFor(q) {
  const t = cleanQuery(q).replace(/\s+/g, "").replace(/(のテーマ|テーマ)$/, "");
  return Object.keys(THEME_WORDS).find(k => THEME_WORDS[k].some(w => norm(w).replace(/\s+/g, "") === t));
}

let toastTimer, toastAt = 0;
function showToast(html) {
  toastAt = Date.now();
  toast.innerHTML = html; toast.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => toast.hidden = true, 8000);
}

if (SR && micBtn) {
  micBtn.hidden = false;
  let rec = null;
  const stop = () => { rec?.stop(); };
  micBtn.addEventListener("click", () => {
    if (rec) return stop();
    rec = new SR();
    rec.lang = "ja-JP"; rec.interimResults = true; rec.maxAlternatives = 1; rec.continuous = false;
    let finalText = "";
    micBtn.classList.add("on"); micBtn.setAttribute("aria-pressed", "true");
    qInput.value = ""; qInput.placeholder = "話してください（例: 日本の出生率）";
    rec.onresult = e => {
      let interim = "";
      for (const r of e.results) (r.isFinal ? (finalText = r[0].transcript) : (interim += r[0].transcript));
      qInput.value = finalText || interim;
      openSuggest();
    };
    rec.onerror = e => {
      const msg = {"not-allowed": "マイクの使用が許可されていません。ブラウザの設定で許可してください。",
                   "no-speech": "声が聞き取れませんでした。もう一度どうぞ。", "network": "音声認識に接続できませんでした。"}[e.error];
      if (msg) showToast(msg);
    };
    rec.onend = () => {
      micBtn.classList.remove("on"); micBtn.setAttribute("aria-pressed", "false");
      qInput.placeholder = qInput.dataset.ph;
      rec = null;
      if (finalText) runQuery(finalText, {via: "voice"});
    };
    rec.start();
  });
  // M キーでも音声検索（入力欄の外にいるとき）
  document.addEventListener("keydown", e => {
    if (e.key.toLowerCase() === "m" && !e.ctrlKey && !e.metaKey && !/input|textarea/i.test(document.activeElement.tagName)) { e.preventDefault(); micBtn.click(); }
  });
}
qInput.dataset.ph = qInput.placeholder;

// ---------- 起動 ----------
fetch("index.json").then(r => r.json()).then(d => {
  D = d;
  D.inds.forEach(i => byId.set(i.id, i));
  countryByCode = new Map(D.countries.map(c => [c.code, c]));
  buildCountryNames();
  $("#updated").textContent = `最終更新: ${new Date(d.updated).toLocaleString("ja-JP", {dateStyle: "medium", timeStyle: "short"})}`;
  window.addEventListener("hashchange", router);
  router();
}).catch(() => { view.innerHTML = `<p class="empty">データを読み込めませんでした。時間をおいて再読み込みしてください。</p>`; });
