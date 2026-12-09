const COLORS = ["#2a78d6", "#d0702a", "#2f9e6e", "#a05cc6"];
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

const recessionPlugin = {
  id: "rec",
  beforeDatasetsDraw(chart, _a, opts) {
    const {ctx, chartArea: a, scales: {x}} = chart;
    ctx.save(); ctx.fillStyle = "rgba(128,128,128,0.18)";
    for (const [s, e] of opts.periods || []) {
      const x0 = Math.max(x.getPixelForValue(new Date(s)), a.left), x1 = Math.min(x.getPixelForValue(new Date(e)), a.right);
      if (x1 > x0) ctx.fillRect(x0, a.top, x1 - x0, a.bottom - a.top);
    }
    ctx.restore();
  }
};

fetch("data.json").then(r => r.json()).then(d => {
  document.getElementById("updated").textContent = ` 最終更新: ${new Date(d.updated).toLocaleString("ja-JP")}`;
  const rel = document.getElementById("release");
  if (d.release_url) rel.href = d.release_url;

  const root = document.getElementById("charts"), nav = document.getElementById("themes");
  let theme = null;
  d.charts.forEach((c, i) => {
    if (c.theme !== theme) {
      theme = c.theme;
      root.insertAdjacentHTML("beforeend", `<h2 class="theme-h" id="t-${i}">${esc(theme)}</h2>`);
      nav.insertAdjacentHTML("beforeend", `<a href="#t-${i}">${esc(theme)}</a>`);
    }
    root.insertAdjacentHTML("beforeend",
      `<div class="card"><h3>${esc(c.title)}</h3><p>${esc(c.desc)}</p><div class="canvas"><canvas id="c${i}"></canvas></div></div>`);
    new Chart(document.getElementById(`c${i}`), {
      type: "line",
      data: {datasets: c.series.map((s, k) => ({
        label: s.label, data: s.data.map(([x, y]) => ({x, y})),
        borderColor: COLORS[k % COLORS.length], backgroundColor: COLORS[k % COLORS.length],
        borderWidth: 1.5, pointRadius: 0, tension: 0
      }))},
      options: {
        responsive: true, maintainAspectRatio: false, animation: false, parsing: false,
        interaction: {mode: "nearest", axis: "x", intersect: false},
        scales: {x: {type: "time", time: {unit: "year"}, grid: {display: false}}},
        plugins: {legend: {display: c.series.length > 1}, rec: {periods: d.recessions}}
      },
      plugins: [recessionPlugin]
    });
  });

  const st = document.querySelector("#status tbody");
  for (const m of Object.values(d.manifests)) {
    for (const [name, r] of Object.entries(m.sources || m)) {
      if (typeof r !== "object") continue;
      st.insertAdjacentHTML("beforeend",
        `<tr><td>${esc(name)}</td><td>${r.status === "ok" ? "✅ 取得" : "⚠️ 失敗"}</td><td>${r.rows ? Number(r.rows).toLocaleString() : ""}</td></tr>`);
    }
  }

  const tb = document.querySelector("#inds tbody"), q = document.getElementById("q");
  const render = () => {
    const k = q.value.trim().toLowerCase();
    const rows = d.indicators.filter(r => !k || Object.values(r).join(" ").toLowerCase().includes(k));
    document.getElementById("count").textContent = `${rows.length.toLocaleString()} 件`;
    tb.innerHTML = rows.slice(0, 1500).map(r =>
      `<tr><td>${esc(r.theme)}</td><td>${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.name || r.indicator)}</a>` : esc(r.name || r.indicator)}</td>` +
      `<td>${esc(r.source)}</td><td>${esc(String(r.first).slice(0, 4))}〜${esc(String(r.last).slice(0, 4))}</td><td>${Number(r.rows).toLocaleString()}</td></tr>`).join("");
  };
  q.addEventListener("input", render); render();
});
