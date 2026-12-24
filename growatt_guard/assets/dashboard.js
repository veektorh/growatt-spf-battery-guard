    (function () {
      /* ---------- shared chart helpers (SVG, coloured from CSS variables) ---------- */
      const isNum = function (v) { return typeof v === "number" && isFinite(v); };
      const esc = function (v) {
        return String(v === null || v === undefined ? "" : v).replace(/[&<>"]/g, function (c) {
          return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
        });
      };
      const clamp = function (v, lo, hi) { return Math.max(lo, Math.min(hi, v)); };
      const fmtKwh = function (v) { return isNum(v) ? v.toFixed(1) + " kWh" : "--"; };
      const fmtPct = function (v) { return isNum(v) ? Math.round(v) + "%" : "--"; };
      const fmtWatts = function (v) {
        if (!isNum(v)) return "--";
        return Math.abs(v) >= 1000 ? (v / 1000).toFixed(1) + " kW" : Math.round(v) + " W";
      };
      const fmtCount = function (v) { return isNum(v) ? String(Math.round(v)) : "--"; };

      function readJson(id, fallback) {
        const el = document.getElementById(id);
        if (!el) return fallback;
        try { return JSON.parse(el.textContent); } catch (e) { return fallback; }
      }

      function niceMax(value) {
        const steps = [1, 2, 4, 5, 6, 8, 10, 20, 30, 40, 50, 60, 80, 100];
        for (let i = 0; i < steps.length; i++) if (value <= steps[i]) return steps[i];
        /* Above 100, round up to 1, 2, 2.5 or 5 times a power of ten so the midline stays readable. */
        const scale = Math.pow(10, Math.floor(Math.log10(value)));
        const mults = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];
        for (let i = 0; i < mults.length; i++) if (value <= mults[i] * scale) return mults[i] * scale;
        return 10 * scale;
      }

      /* The most gridline steps (5 down to 2) that divide max into round 1, 2, 2.5, 3, 4 or 5 x 10^n numbers. */
      function niceSteps(max) {
        for (let k = 5; k >= 2; k--) {
          const step = max / k, mag = Math.pow(10, Math.floor(Math.log10(step))), lead = step / mag;
          if ([1, 2, 2.5, 3, 4, 5].some(function (v) { return Math.abs(lead - v) < 1e-9; })) return k;
        }
        return 2;
      }

      function tipHtml(title, rows) {
        return "<strong>" + esc(title) + "</strong>" + rows.map(function (r) {
          const swatch = r.c ? '<i style="background:var(--' + r.c + ')"></i>' : "";
          return "<div>" + swatch + "<span>" + esc(r.n) + "</span><b>" + esc(r.v) + "</b></div>";
        }).join("");
      }

      function placeTip(host, tip, px) {
        tip.hidden = false;
        const w = tip.offsetWidth, W = host.clientWidth;
        tip.style.left = clamp(px + 12 + w > W ? px - w - 12 : px + 12, 0, Math.max(0, W - w)) + "px";
      }

      function showEmpty(host) {
        host.innerHTML = '<p class="chart-empty">No local history yet</p>';
      }

      function drawLineChart(id, labels, series, options) {
        const host = document.getElementById(id);
        if (!host) return;
        const W = host.clientWidth, H = host.clientHeight;
        if (!W) return;
        const n = labels.length;
        const hasValues = series.some(function (s) { return s.values.some(isNum); });
        if (n < 2 || !hasValues) { showEmpty(host); return; }
        const m = { l: 36, r: 8, t: 8, b: 20 };
        const x = function (i) { return m.l + (W - m.l - m.r) * i / (n - 1); };
        const y = function (v) { return m.t + (H - m.t - m.b) * (1 - clamp(v, 0, options.yMax) / options.yMax); };
        let s = "";
        options.ticks.forEach(function (t) {
          s += '<line class="' + (t === 0 ? "axisline" : "gridline") + '" x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + y(t) + '" y2="' + y(t) + '"/>';
          s += '<text x="' + (m.l - 6) + '" y="' + (y(t) + 4) + '" text-anchor="end">' + esc(options.tickFmt(t)) + "</text>";
        });
        let prevHour = null;
        labels.forEach(function (label, i) {
          const hour = parseInt(String(label).slice(0, 2), 10);
          if (hour !== prevHour && hour % 4 === 0 && i > 2 && i < n - 3) {
            s += '<text x="' + x(i) + '" y="' + (H - 4) + '" text-anchor="middle">' + String(hour).padStart(2, "0") + ":00</text>";
          }
          prevHour = hour;
        });
        if (options.ref && isNum(options.ref.value)) {
          const ry = y(options.ref.value);
          s += '<line x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + ry + '" y2="' + ry + '" stroke="var(--ink-3)" stroke-width="1" stroke-dasharray="3 4"/>';
          s += '<text x="' + (W - m.r) + '" y="' + (ry - 5) + '" text-anchor="end">' + esc(options.ref.label) + "</text>";
        }
        series.forEach(function (se) {
          let d = "", pen = false, first = null, last = null;
          se.values.forEach(function (v, i) {
            if (!isNum(v)) { pen = false; return; }
            d += (pen ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1);
            pen = true;
            if (first === null) first = i;
            last = i;
          });
          if (last === null) return;
          if (options.area) {
            s += '<path d="' + d + "L" + x(last).toFixed(1) + " " + y(0) + "L" + x(first).toFixed(1) + " " + y(0) + 'Z" fill="var(--' + se.c + ')" opacity=".14"/>';
          }
          s += '<path d="' + d + '" fill="none" stroke="var(--' + se.c + ')" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>';
          s += '<circle cx="' + x(last) + '" cy="' + y(se.values[last]) + '" r="4" fill="var(--' + se.c + ')" stroke="var(--surface)" stroke-width="2"/>';
        });
        s += '<line data-cross y1="' + m.t + '" y2="' + (H - m.b) + '" stroke="var(--ink-3)" stroke-width="1" visibility="hidden"/>';
        host.innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(options.label) + '">' + s + '</svg><div class="chart-tip" hidden></div>';
        const svg = host.firstChild, cross = svg.querySelector("[data-cross]"), tip = host.lastChild;
        svg.addEventListener("pointermove", function (e) {
          const px = e.clientX - svg.getBoundingClientRect().left;
          const i = clamp(Math.round((px - m.l) / (W - m.l - m.r) * (n - 1)), 0, n - 1);
          cross.setAttribute("x1", x(i));
          cross.setAttribute("x2", x(i));
          cross.setAttribute("visibility", "visible");
          const rows = series.map(function (se) { return { c: se.c, n: se.name, v: options.fmt(se.values[i]) }; });
          (options.extraRows ? options.extraRows(i) : []).forEach(function (row) { rows.push(row); });
          tip.innerHTML = tipHtml(labels[i], rows);
          placeTip(host, tip, x(i));
        });
        svg.addEventListener("pointerleave", function () {
          tip.hidden = true;
          cross.setAttribute("visibility", "hidden");
        });
      }

      /* options.mode is "stack" or "group"; options.tick is an optional series drawn as a line across each bar
         (options.tick.c colours it, default ink). options.yTicks sets how many gridline steps sit above zero
         (default 2) and options.unit labels the axis. */
      function drawBarChart(id, labels, series, options) {
        const host = document.getElementById(id);
        if (!host) return;
        const W = host.clientWidth, H = host.clientHeight;
        if (!W) return;
        const n = labels.length;
        const hasValues = series.some(function (s) { return s.values.some(isNum); });
        if (n === 0 || !hasValues) { showEmpty(host); return; }
        const fmt = options.fmt || fmtKwh;
        const m = { l: Math.max(30, String(Math.round(options.yMax)).length * 7 + 10), r: 6, t: options.unit ? 24 : 8, b: 20 }, band = (W - m.l - m.r) / n;
        const y = function (v) { return m.t + (H - m.t - m.b) * (1 - clamp(v, 0, options.yMax) / options.yMax); };
        const base = y(0);
        /* A bar from y0 (bottom) up to y1 (top) with rounded top corners. */
        const bar = function (bx, y0, y1, bw, r) {
          const h = y0 - y1;
          if (h <= 0.5) return "";
          r = Math.min(r, h, bw / 2);
          return "M" + bx + " " + y0 + "V" + (y1 + r) + "Q" + bx + " " + y1 + " " + (bx + r) + " " + y1 +
            "H" + (bx + bw - r) + "Q" + (bx + bw) + " " + y1 + " " + (bx + bw) + " " + (y1 + r) + "V" + y0 + "Z";
        };
        let s = "";
        const steps = options.yTicks || 2;
        for (let k = 0; k <= steps; k++) {
          const t = options.yMax * k / steps;
          s += '<line class="' + (t === 0 ? "axisline" : "gridline") + '" x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + y(t) + '" y2="' + y(t) + '"/>';
          s += '<text x="' + (m.l - 6) + '" y="' + (y(t) + 4) + '" text-anchor="end">' + Number(t.toFixed(1)) + "</text>";
        }
        if (options.unit) s += '<text x="' + (m.l - 6) + '" y="' + (m.t - 14) + '" text-anchor="end">' + esc(options.unit) + "</text>";
        /* Narrow bands (a month of days on a phone) label every few bars instead of overlapping. */
        const labelEvery = Math.max(1, Math.ceil(22 / band));
        labels.forEach(function (label, i) {
          const cx = m.l + band * i + band / 2;
          const emphasis = options.emphasizeLast && i === n - 1 ? ' style="fill:var(--ink);font-weight:500"' : "";
          if (i % labelEvery === 0) {
            s += '<text x="' + cx + '" y="' + (H - 4) + '" text-anchor="middle"' + emphasis + ">" + esc(label) + "</text>";
          }
          if (options.mode === "stack") {
            const bw = Math.min(26, band * 0.5);
            const live = series.filter(function (se) { return isNum(se.values[i]) && se.values[i] > 0; });
            let acc = 0;
            live.forEach(function (se, k) {
              const y0 = y(acc);
              acc += se.values[i];
              const isTop = k === live.length - 1;
              const y1 = y(acc) + (isTop ? 0 : 2);
              s += isTop
                ? '<path d="' + bar(cx - bw / 2, y0, y1, bw, 4) + '" fill="var(--' + se.c + ')"/>'
                : '<rect x="' + (cx - bw / 2) + '" y="' + y1 + '" width="' + bw + '" height="' + Math.max(0, y0 - y1) + '" fill="var(--' + se.c + ')"/>';
            });
            if (options.tick && isNum(options.tick.values[i])) {
              const ty = y(options.tick.values[i]), reach = Math.min(bw / 2 + 5, band / 2 - 1);
              s += '<line x1="' + (cx - reach) + '" x2="' + (cx + reach) + '" y1="' + ty + '" y2="' + ty + '" stroke="var(--' + (options.tick.c || "ink") + ')" stroke-width="2"/>';
            }
          } else {
            /* Keep about 40% of each band empty so neighbouring groups read as separate days. */
            const k = series.length, gap = Math.min(3, Math.max(1, band * 0.04));
            const bw = Math.max(1.5, Math.min(14, (band * 0.6 - gap * (k - 1)) / k)), total = bw * k + gap * (k - 1);
            series.forEach(function (se, j) {
              const v = se.values[i];
              if (isNum(v) && v > 0) s += '<path d="' + bar(cx - total / 2 + j * (bw + gap), base, y(v), bw, 4) + '" fill="var(--' + se.c + ')"/>';
            });
          }
          s += '<rect data-i="' + i + '" x="' + (m.l + band * i) + '" y="' + m.t + '" width="' + band + '" height="' + (H - m.t - m.b) + '" fill="transparent"/>';
        });
        host.innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(options.label) + '">' + s + '</svg><div class="chart-tip" hidden></div>';
        const svg = host.firstChild, tip = host.lastChild;
        svg.addEventListener("pointermove", function (e) {
          const raw = e.target && e.target.getAttribute ? e.target.getAttribute("data-i") : null;
          if (raw === null) { tip.hidden = true; return; }
          const i = Number(raw);
          const rows = series.map(function (se) { return { c: se.c, n: se.name, v: fmt(se.values[i]) }; });
          if (options.tick) rows.push({ c: options.tick.c || "ink", n: options.tick.name, v: fmt(options.tick.values[i]) });
          tip.innerHTML = tipHtml(options.titles ? options.titles[i] : labels[i], rows);
          placeTip(host, tip, m.l + band * i + band / 2);
        });
        svg.addEventListener("pointerleave", function () { tip.hidden = true; });
      }

      /* ---------- chart data ---------- */
      const history = readJson("metric-history-data", {});
      const power = history.power || {}, socHistory = history.soc || {}, daily = history.daily || {};
      const automation = readJson("chart-data", {});
      const forecasts = readJson("forecast-history-data", []);
      const loadProfile = readJson("load-profile-data", {});
      const generatedAt = new Date(document.body.dataset.generatedAt || Date.now());
      const maxOf = function (lists) {
        return Math.max.apply(null, [0].concat(lists.map(function (list) {
          return Math.max.apply(null, [0].concat((list || []).filter(isNum)));
        })));
      };

      /* Daily history labels are "MM-DD"; show weekdays and keep the full date for the tooltip. */
      function dayLabels(labels) {
        const short = [], long = [];
        (labels || []).forEach(function (label, i) {
          const match = /^(\d{2})-(\d{2})$/.exec(String(label));
          if (!match) { short.push(String(label)); long.push(String(label)); return; }
          const date = new Date(generatedAt.getFullYear(), Number(match[1]) - 1, Number(match[2]));
          if (date.getTime() - generatedAt.getTime() > 2 * 86400000) date.setFullYear(date.getFullYear() - 1);
          short.push(i === labels.length - 1 ? "Today" : date.toLocaleDateString("en-GB", { weekday: "short" }));
          long.push(date.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "short" }));
        });
        return { short: short, long: long };
      }

      /* ---------- Energy Trend: one chart, grouped by day, month or year ---------- */
      const energyHistory = readJson("energy-history-data", {});
      const ledgerDays = (energyHistory.days || []).filter(function (row) {
        return row && /^\d{4}-\d{2}-\d{2}$/.test(String(row.date));
      });
      const liveToday = energyHistory.today;
      const todayDate = liveToday && /^\d{4}-\d{2}-\d{2}$/.test(String(liveToday.date)) ? String(liveToday.date) : null;
      const ledgerByDate = {};
      ledgerDays.forEach(function (row) { ledgerByDate[row.date] = row; });
      /* Today's live counters stand in for the ledger row that finalizes after midnight. */
      if (todayDate && !ledgerByDate[todayDate] &&
          [liveToday.solar_kwh, liveToday.load_kwh, liveToday.utility_kwh].some(isNum)) {
        const row = { date: todayDate, solar_kwh: liveToday.solar_kwh, load_kwh: liveToday.load_kwh, utility_kwh: liveToday.utility_kwh, live: true };
        ledgerDays.push(row);
        ledgerByDate[todayDate] = row;
      }
      const currentMonth = /^\d{4}-\d{2}$/.test(String(energyHistory.month || ""))
        ? String(energyHistory.month)
        : generatedAt.toISOString().slice(0, 7);
      const TREND_VIEWS = ["day", "month", "year"];
      const trend = { view: "day", period: null };
      try {
        const saved = localStorage.getItem("energy-trend-view");
        if (TREND_VIEWS.indexOf(saved) >= 0) trend.view = saved;
      } catch (e) {}

      const sumOrNull = function (values) {
        const nums = values.filter(isNum);
        return nums.length ? nums.reduce(function (a, b) { return a + b; }, 0) : null;
      };
      const pad2 = function (v) { return String(v).padStart(2, "0"); };
      const monthName = function (ym, style) {
        return new Date(ym + "-01T12:00").toLocaleDateString("en-GB", { month: style, year: "numeric" });
      };

      /* The periods a view can step through: months for Day, years for Month, one span for Year. */
      function trendPeriods(view) {
        const seen = {};
        ledgerDays.forEach(function (row) {
          seen[view === "day" ? row.date.slice(0, 7) : row.date.slice(0, 4)] = true;
        });
        seen[view === "day" ? currentMonth : currentMonth.slice(0, 4)] = true;
        return view === "year" ? ["all"] : Object.keys(seen).sort();
      }

      function trendSeries(view, period) {
        const metric = function (rows, key) { return sumOrNull(rows.map(function (row) { return row[key]; })); };
        const buckets = [];
        if (view === "day") {
          const parts = period.split("-"), count = new Date(Number(parts[0]), Number(parts[1]), 0).getDate();
          for (let d = 1; d <= count; d++) {
            const date = period + "-" + pad2(d), row = ledgerByDate[date];
            buckets.push({
              label: String(d),
              title: new Date(date + "T12:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }) +
                (row && row.live ? " · so far today" : ""),
              rows: row ? [row] : []
            });
          }
        } else if (view === "month") {
          for (let mo = 1; mo <= 12; mo++) {
            const ym = period + "-" + pad2(mo);
            const rows = ledgerDays.filter(function (row) { return row.date.slice(0, 7) === ym; });
            buckets.push({
              label: new Date(ym + "-01T12:00").toLocaleDateString("en-GB", { month: "short" }),
              title: monthName(ym, "long") + (rows.length ? " · " + rows.length + (rows.length === 1 ? " day" : " days") : "") +
                (ym === currentMonth ? " so far" : ""),
              rows: rows
            });
          }
        } else {
          trendPeriods("month").forEach(function (year) {
            const rows = ledgerDays.filter(function (row) { return row.date.slice(0, 4) === year; });
            buckets.push({
              label: year,
              title: year + (rows.length ? " · " + rows.length + (rows.length === 1 ? " day" : " days") : "") +
                (year === currentMonth.slice(0, 4) ? " so far" : ""),
              rows: rows
            });
          });
        }
        const all = [].concat.apply([], buckets.map(function (b) { return b.rows; }));
        return {
          labels: buckets.map(function (b) { return b.label; }),
          titles: buckets.map(function (b) { return b.title; }),
          solar: buckets.map(function (b) { return metric(b.rows, "solar_kwh"); }),
          utility: buckets.map(function (b) { return metric(b.rows, "utility_kwh"); }),
          load: buckets.map(function (b) { return metric(b.rows, "load_kwh"); }),
          totals: { solar: metric(all, "solar_kwh"), utility: metric(all, "utility_kwh"), load: metric(all, "load_kwh") },
          periodLabel: view === "day" ? monthName(period, "short") : (view === "month" ? period : "All years")
        };
      }

      function drawEnergyTrend() {
        const panel = document.getElementById("energy-trend");
        if (!panel) return;
        const periods = trendPeriods(trend.view);
        if (periods.indexOf(trend.period) < 0) trend.period = periods[periods.length - 1];
        const at = periods.indexOf(trend.period);
        const data = trendSeries(trend.view, trend.period);
        panel.querySelectorAll("[data-trend-view]").forEach(function (button) {
          button.setAttribute("aria-pressed", button.dataset.trendView === trend.view ? "true" : "false");
        });
        panel.querySelector("[data-trend-step='-1']").disabled = at <= 0;
        panel.querySelector("[data-trend-step='1']").disabled = at >= periods.length - 1;
        panel.querySelector("[data-trend-period]").textContent = data.periodLabel;
        ["solar", "utility", "load"].forEach(function (key) {
          const el = panel.querySelector("[data-trend-total='" + key + "']");
          if (el) el.textContent = fmtKwh(data.totals[key]);
        });
        const firstMeasured = ledgerDays.find(function (row) { return isNum(row.load_kwh) || isNum(row.utility_kwh); });
        const note = panel.querySelector("[data-trend-note]");
        if (note) {
          note.textContent = "Past days come from the finalized daily ledger; today is live so far." + (firstMeasured
            ? " Load and Utility are recorded from " + new Date(firstMeasured.date + "T12:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) + "."
            : " Load and Utility are not recorded yet.");
        }
        /* Three side-by-side bars need about 20px a period; narrower (a month of days on a phone),
           stack Solar and Utility and mark Load as a line so each period stays one readable column. */
        const host = document.getElementById("energy-trend-chart");
        const compact = host && (host.clientWidth - 40) / Math.max(1, data.labels.length) < 20;
        const supply = [
          { name: "Solar", c: "solar", values: data.solar },
          { name: "Utility", c: "grid-c", values: data.utility }
        ];
        const loadSeries = { name: "Load", c: "load-c", values: data.load };
        const stackTotals = data.labels.map(function (_, i) {
          return (isNum(data.solar[i]) ? data.solar[i] : 0) + (isNum(data.utility[i]) ? data.utility[i] : 0);
        });
        const yMax = niceMax(Math.max(1, maxOf([data.solar, data.utility, data.load, compact ? stackTotals : []])));
        drawBarChart("energy-trend-chart", data.labels, compact ? supply : supply.concat([loadSeries]), {
          label: "Solar, Utility and load energy for " + data.periodLabel + ", grouped by " + trend.view + ", in kWh",
          mode: compact ? "stack" : "group", titles: data.titles,
          tick: compact ? loadSeries : null, yTicks: niceSteps(yMax), unit: "kWh", yMax: yMax
        });
        renderEnergySummary(panel, trend.view, trend.period);
      }

      function monthStats(ym) {
        const rows = ledgerDays.filter(function (row) {
          return !row.live && row.date.slice(0, 7) === ym &&
            isNum(row.solar_kwh) && isNum(row.utility_kwh) && isNum(row.load_kwh) && row.load_kwh > 0;
        });
        if (!rows.length) return null;
        const solar = rows.reduce(function (a, r) { return a + r.solar_kwh; }, 0);
        const utility = rows.reduce(function (a, r) { return a + r.utility_kwh; }, 0);
        const load = rows.reduce(function (a, r) { return a + r.load_kwh; }, 0);
        const n = rows.length;
        return {
          ym: ym,
          label: monthName(ym, "short"),
          days: n,
          solar: solar,
          utility: utility,
          load: load,
          solarPerDay: solar / n,
          utilPerDay: utility / n,
          loadPerDay: load / n,
          gridSharePct: (utility / load) * 100,
          overheadPct: ((solar + utility - load) / load) * 100
        };
      }

      function prevCalendarMonth(ym) {
        const parts = ym.split("-");
        let y = Number(parts[0]), m = Number(parts[1]) - 1;
        if (m < 1) { m = 12; y -= 1; }
        return y + "-" + pad2(m);
      }

      function signedNum(v, decimals) {
        const abs = Math.abs(v).toFixed(decimals);
        return (v >= 0 ? "+" : "\u2212") + abs;
      }

      function renderEnergySummary(panel, view, period) {
        const box = panel.querySelector("[data-trend-summary]");
        if (!box) return;
        const measuredMonths = [];
        const seenMonths = {};
        ledgerDays.forEach(function (row) {
          if (!row.live && isNum(row.solar_kwh) && isNum(row.utility_kwh) && isNum(row.load_kwh) && row.load_kwh > 0) {
            const ym = row.date.slice(0, 7);
            if (!seenMonths[ym]) { seenMonths[ym] = true; measuredMonths.push(ym); }
          }
        });
        measuredMonths.sort();
        if (!measuredMonths.length) { box.hidden = true; return; }

        let targetYm = null;
        if (view === "day") {
          targetYm = seenMonths[period] ? period : measuredMonths[measuredMonths.length - 1];
        } else if (view === "month") {
          const inYear = measuredMonths.filter(function (ym) { return ym.slice(0, 4) === period; });
          targetYm = inYear.length ? inYear[inYear.length - 1] : measuredMonths[measuredMonths.length - 1];
        } else {
          targetYm = measuredMonths[measuredMonths.length - 1];
        }

        const cur = monthStats(targetYm);
        if (!cur) { box.hidden = true; return; }
        const prev = monthStats(prevCalendarMonth(targetYm));

        const setStat = function (key, label, value, sub) {
          const lEl = box.querySelector("[data-trend-stat-label='" + key + "']");
          const vEl = box.querySelector("[data-trend-stat='" + key + "']");
          const sEl = box.querySelector("[data-trend-stat-sub='" + key + "']");
          if (lEl && label) lEl.textContent = label;
          if (vEl) vEl.textContent = value;
          if (sEl) sEl.textContent = sub || "";
        };

        setStat(
          "grid-share",
          "Grid Share (" + cur.label + ")",
          cur.gridSharePct.toFixed(1) + "%",
          cur.utilPerDay.toFixed(1) + " kWh/d" + (prev ? " \u00b7 vs " + prev.gridSharePct.toFixed(1) + "% in " + prev.label : " \u00b7 " + cur.days + "d")
        );

        if (prev) {
          const dUtil = cur.utilPerDay - prev.utilPerDay;
          const dSolar = cur.solarPerDay - prev.solarPerDay;
          const dLoad = cur.loadPerDay - prev.loadPerDay;
          const dUtilPct = prev.utilPerDay > 0 ? (dUtil / prev.utilPerDay) * 100 : null;
          setStat(
            "vs-prev",
            cur.label + " vs " + prev.label,
            signedNum(dUtil, 1) + " kWh/d" + (dUtilPct !== null ? " (" + signedNum(dUtilPct, 0) + "%)" : ""),
            "Solar " + signedNum(dSolar, 1) + " \u00b7 Load " + signedNum(dLoad, 1) + " kWh/d"
          );
          setStat(
            "overhead",
            "System Overhead",
            cur.overheadPct.toFixed(1) + "%",
            "vs " + prev.overheadPct.toFixed(1) + "% in " + prev.label + " (" + cur.days + "d vs " + prev.days + "d)"
          );

          const dOver = cur.overheadPct - prev.overheadPct;
          const verdictEl = box.querySelector("[data-trend-verdict]");
          if (verdictEl) {
            let msg;
            if (dUtil > 0.3) {
              if (dOver <= 1.0 && dSolar < -0.5) {
                msg = cur.label + " used " + signedNum(dUtil, 1) + " kWh/d more Utility than " + prev.label +
                  " because solar fell (" + signedNum(dSolar, 1) + " kWh/d), not higher overhead (" +
                  cur.overheadPct.toFixed(1) + "% vs " + prev.overheadPct.toFixed(1) + "%).";
              } else if (dOver <= 1.0 && dLoad > 0.5) {
                msg = cur.label + " used " + signedNum(dUtil, 1) + " kWh/d more Utility than " + prev.label +
                  " due to higher load (" + signedNum(dLoad, 1) + " kWh/d); overhead stayed steady (" +
                  cur.overheadPct.toFixed(1) + "% vs " + prev.overheadPct.toFixed(1) + "%).";
              } else if (dOver > 1.0) {
                msg = cur.label + " used " + signedNum(dUtil, 1) + " kWh/d more Utility than " + prev.label +
                  " with higher system overhead (" + cur.overheadPct.toFixed(1) + "% vs " + prev.overheadPct.toFixed(1) + "%).";
              } else {
                msg = cur.label + " used " + signedNum(dUtil, 1) + " kWh/d more Utility than " + prev.label +
                  " (overhead " + cur.overheadPct.toFixed(1) + "% vs " + prev.overheadPct.toFixed(1) + "%).";
              }
            } else if (dUtil < -0.3) {
              msg = cur.label + " used " + signedNum(dUtil, 1) + " kWh/d less Utility than " + prev.label +
                " (solar " + signedNum(dSolar, 1) + " kWh/d; overhead " +
                cur.overheadPct.toFixed(1) + "% vs " + prev.overheadPct.toFixed(1) + "%).";
            } else {
              msg = "Utility/day stayed flat vs " + prev.label + " (" + signedNum(dUtil, 1) + " kWh/d; overhead " +
                cur.overheadPct.toFixed(1) + "% vs " + prev.overheadPct.toFixed(1) + "%).";
            }
            verdictEl.textContent = msg;
          }
        } else {
          setStat(
            "vs-prev",
            "Daily Averages (" + cur.label + ")",
            cur.utilPerDay.toFixed(1) + " kWh/d Utility",
            "Solar " + cur.solarPerDay.toFixed(1) + " \u00b7 Load " + cur.loadPerDay.toFixed(1) + " kWh/d"
          );
          setStat(
            "overhead",
            "System Overhead",
            cur.overheadPct.toFixed(1) + "%",
            "Across " + cur.days + " completed day" + (cur.days === 1 ? "" : "s")
          );
          const verdictEl = box.querySelector("[data-trend-verdict]");
          if (verdictEl) {
            verdictEl.textContent = "No earlier completed month to compare against " + cur.label + " yet.";
          }
        }
        box.hidden = false;
      }

      (function () {
        const panel = document.getElementById("energy-trend");
        if (!panel) return;
        panel.querySelectorAll("[data-trend-view]").forEach(function (button) {
          button.addEventListener("click", function () {
            trend.view = button.dataset.trendView;
            trend.period = null;
            try { localStorage.setItem("energy-trend-view", trend.view); } catch (e) {}
            drawEnergyTrend();
          });
        });
        panel.querySelectorAll("[data-trend-step]").forEach(function (button) {
          button.addEventListener("click", function () {
            const periods = trendPeriods(trend.view);
            const at = periods.indexOf(trend.period) + Number(button.dataset.trendStep);
            if (at >= 0 && at < periods.length) { trend.period = periods[at]; drawEnergyTrend(); }
          });
        });
      })();

      function drawCharts() {
        const powerMax = Math.max(1, niceMax(maxOf([power.pv_w, power.load_w, power.grid_w]) / 1000)) * 1000;
        drawLineChart("power-trend-chart", power.labels || [], [
          { name: "Solar", c: "solar", values: power.pv_w || [] },
          { name: "Load", c: "load-c", values: power.load_w || [] },
          { name: "Grid", c: "grid-c", values: power.grid_w || [] }
        ], {
          label: "Solar, load and grid power over the last 24 hours",
          yMax: powerMax, ticks: [0, powerMax / 2, powerMax],
          tickFmt: function (t) { return (t / 1000) + " kW"; }, fmt: fmtWatts,
          extraRows: function (i) {
            const rows = [];
            const net = (power.battery_net_w || [])[i];
            if (isNum(net)) rows.push({ n: "Battery", v: fmtWatts(Math.abs(net)) + (net > 0 ? " out" : net < 0 ? " in" : "") });
            const mode = (power.mode || [])[i];
            if (mode) rows.push({ n: "Mode", v: mode });
            return rows;
          }
        });
        const socHost = document.getElementById("soc-trend-chart");
        const reference = socHost ? parseFloat(socHost.dataset.reference) : NaN;
        drawLineChart("soc-trend-chart", socHistory.labels || [], [
          { name: "SOC", c: "battery", values: socHistory.soc || [] }
        ], {
          label: "Battery state of charge over the last 24 hours",
          yMax: 100, ticks: [0, 50, 100], tickFmt: function (t) { return t + "%"; }, fmt: fmtPct, area: true,
          ref: isNum(reference) ? { value: reference, label: "reserve " + fmtPct(reference) } : null
        });
        const days = dayLabels(daily.labels);
        const supplyTotals = (daily.pv_kwh || []).map(function (v, i) {
          return (isNum(v) ? v : 0) + (isNum((daily.grid_kwh || [])[i]) ? daily.grid_kwh[i] : 0);
        });
        drawBarChart("supply-energy-chart", days.short, [
          { name: "Solar", c: "solar", values: daily.pv_kwh || [] },
          { name: "Grid", c: "grid-c", values: daily.grid_kwh || [] }
        ], {
          label: "Daily solar and grid supply with load, last 7 days, in kWh", mode: "stack", titles: days.long,
          emphasizeLast: true, yMax: niceMax(Math.max(1, maxOf([supplyTotals, daily.load_kwh]))),
          tick: { name: "Load", values: daily.load_kwh || [] }
        });
        drawEnergyTrend();
        drawBarChart("battery-energy-chart", days.short, [
          { name: "Charge", c: "battery", values: daily.charge_kwh || [] },
          { name: "Discharge", c: "neutral-mark", values: daily.discharge_kwh || [] }
        ], {
          label: "Battery energy charged and discharged per day, in kWh", mode: "group", titles: days.long,
          emphasizeLast: true, yMax: niceMax(Math.max(1, maxOf([daily.charge_kwh, daily.discharge_kwh])))
        });
        const forecastDate = function (row, options) {
          const date = new Date(String(row.forecast_date) + "T12:00");
          return isNaN(date.getTime()) ? String(row.forecast_date) : date.toLocaleDateString("en-GB", options);
        };
        const predicted = forecasts.map(function (row) { return row.predicted_kwh; });
        const actual = forecasts.map(function (row) { return row.actual_kwh; });
        drawBarChart("forecast-accuracy-chart", forecasts.map(function (row) { return forecastDate(row, { weekday: "short" }); }), [
          { name: "Forecast", c: "neutral-mark", values: predicted },
          { name: "Actual", c: "solar", values: actual }
        ], {
          label: "Forecast and actual solar generation per day, in kWh", mode: "group",
          titles: forecasts.map(function (row) {
            return forecastDate(row, { weekday: "long", day: "numeric", month: "short" }) + (row.weather_category ? " · " + row.weather_category : "");
          }),
          yMax: niceMax(Math.max(1, maxOf([predicted, actual])))
        });
        const loadHours = [];
        for (let h = 0; h < 24; h++) loadHours.push(loadProfile[String(h)] || {});
        const toKw = function (key) {
          return loadHours.map(function (row) { return isNum(row[key]) ? row[key] / 1000 : null; });
        };
        const fmtKw = function (v) { return isNum(v) ? v.toFixed(2) + " kW" : "--"; };
        const loadMedian = toKw("median_w"), loadHigh = toKw("high_w");
        drawBarChart("load-profile-chart", loadHours.map(function (_, h) { return String(h).padStart(2, "0"); }), [
          { name: "Typical", c: "load-c", values: loadMedian }
        ], {
          label: "Typical household load for each hour of the day, with the 80th percentile, in kW", mode: "stack",
          titles: loadHours.map(function (row, h) {
            return String(h).padStart(2, "0") + ":00 · " + (row.days || 0) + " days" + (row.ready ? "" : " (learning)");
          }),
          fmt: fmtKw, yMax: niceMax(Math.max(1, maxOf([loadHigh]))),
          tick: { name: "High", values: loadHigh }
        });
        const counts = [automation.preserve_checks, automation.utility_switches, automation.watchdog_repairs];
        drawBarChart("history-chart", (automation.labels || []).map(function (l) { return String(l).slice(0, 3); }), [
          { name: "Preserve checks", c: "battery", values: automation.preserve_checks || [] },
          { name: "Utility switches", c: "grid-c", values: automation.utility_switches || [] },
          { name: "Watchdog repairs", c: "solar", values: automation.watchdog_repairs || [] }
        ], {
          label: "Preserve checks, utility switches and watchdog repairs per day", mode: "group",
          titles: automation.labels || [], fmt: fmtCount,
          yMax: Math.max(4, Math.ceil(maxOf(counts) / 2) * 2)
        });
      }

      /* ---------- tabs: one panel at a time, chosen by the URL hash ---------- */
      const TABS = ["now", "energy", "automation", "system"];
      const ENERGY_SUBVIEWS = ["overview", "history", "units"];
      function setEnergySubview(view, persist) {
        const chosen = ENERGY_SUBVIEWS.indexOf(view) >= 0 ? view : "overview";
        document.querySelectorAll("[data-energy-panel]").forEach(function (panel) {
          panel.classList.toggle("active", panel.dataset.energyPanel === chosen);
        });
        document.querySelectorAll("[data-energy-subview]").forEach(function (btn) {
          btn.setAttribute("aria-pressed", btn.dataset.energySubview === chosen ? "true" : "false");
        });
        if (persist) {
          try { localStorage.setItem("energy-subview", chosen); } catch (e) {}
        }
        drawCharts();
      }
      document.querySelectorAll("[data-energy-subview]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          setEnergySubview(btn.dataset.energySubview, true);
        });
      });
      const diagDrawer = document.getElementById("energy-diagnostics");
      if (diagDrawer) {
        diagDrawer.addEventListener("toggle", function () {
          if (diagDrawer.open) drawCharts();
        });
      }
      (function initEnergySubview() {
        let saved = "overview";
        try { saved = localStorage.getItem("energy-subview") || "overview"; } catch (e) {}
        setEnergySubview(saved, false);
      })();

      function showTab() {
        const wanted = location.hash.slice(1);
        let current = TABS.indexOf(wanted) >= 0 ? wanted : "now";
        if (wanted.indexOf("energy-") === 0) {
          const sub = wanted.slice("energy-".length);
          if (ENERGY_SUBVIEWS.indexOf(sub) >= 0) {
            current = "energy";
            setEnergySubview(sub, true);
          }
        }
        document.querySelectorAll("[data-tab-panel]").forEach(function (panel) {
          panel.classList.toggle("active", panel.dataset.tabPanel === current);
        });
        document.querySelectorAll(".tabs a[data-tab]").forEach(function (link) {
          const active = link.dataset.tab === current;
          link.classList.toggle("active", active);
          if (active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
        });
        drawCharts();
      }
      document.documentElement.classList.add("js-tabs");
      window.addEventListener("hashchange", showTab);
      let resizeTimer = null;
      window.addEventListener("resize", function () {
        window.clearTimeout(resizeTimer);
        resizeTimer = window.setTimeout(drawCharts, 120);
      });
      showTab();
    })();
    (function () {
      /* ---------- reload a tab the browser kept frozen in the background ----------
         Phones and home-screen apps freeze background tabs and show them again
         without reloading, and the meta refresh timer is paused while frozen, so
         a returning tab could show a days-old page (even an older design) until
         the timer ran out. Reload when the tab comes back and is older than one
         refresh interval. If the server's copy is just as old (the dashboard has
         stopped regenerating), the reload returns the same generated time and
         the session marker stops a second reload for it. */
      const generatedAt = new Date(document.body.dataset.generatedAt || "");
      if (Number.isNaN(generatedAt.getTime())) return;
      const meta = document.querySelector('meta[http-equiv="refresh"]');
      const refreshMs = (parseInt(meta ? meta.content : "", 10) || 300) * 1000;
      const stamp = document.body.dataset.generatedAt;
      function reloadIfOld() {
        if (document.visibilityState !== "visible") return;
        if (Date.now() - generatedAt.getTime() <= refreshMs) return;
        try {
          if (sessionStorage.getItem("dash-reloaded-for") === stamp) return;
          sessionStorage.setItem("dash-reloaded-for", stamp);
        } catch (e) {
          return; /* without a marker a stale server could loop; the meta refresh still applies */
        }
        location.reload();
      }
      document.addEventListener("visibilitychange", reloadIfOld);
      window.addEventListener("pageshow", function (event) { if (event.persisted) reloadIfOld(); });
    })();
    (function () {
      /* ---------- data freshness: badge, age text and the stale alert ---------- */
      const badge = document.querySelector("[data-refresh-badge]");
      const ageNodes = Array.from(document.querySelectorAll("[data-refresh-age]"));
      const staleAlert = document.querySelector("[data-stale-alert]");
      if (!badge || ageNodes.length === 0) return;

      const generatedAt = new Date(badge.dataset.generatedAt);
      const staleMinutes = Number(badge.dataset.staleMinutes || "30");

      function plural(value, unit) {
        return value + " " + unit + (value === 1 ? "" : "s");
      }

      function formatAge(milliseconds) {
        const totalSeconds = Math.max(0, Math.floor(milliseconds / 1000));
        if (totalSeconds < 60) return plural(totalSeconds, "second");
        const totalMinutes = Math.floor(totalSeconds / 60);
        if (totalMinutes < 60) return plural(totalMinutes, "minute");
        const hours = Math.floor(totalMinutes / 60);
        const minutes = totalMinutes % 60;
        return minutes ? plural(hours, "hour") + " " + plural(minutes, "minute") : plural(hours, "hour");
      }

      function updateRefreshHealth() {
        if (Number.isNaN(generatedAt.getTime())) {
          badge.textContent = "UNKNOWN";
          badge.className = "badge badge-warn";
          ageNodes.forEach(function (node) { node.textContent = "Generated time could not be read."; });
          return;
        }
        const ageMs = Date.now() - generatedAt.getTime();
        const stale = ageMs > staleMinutes * 60 * 1000;
        badge.textContent = stale ? "STALE" : "OK";
        badge.className = "badge " + (stale ? "badge-warn" : "badge-ok");
        if (staleAlert) staleAlert.hidden = !stale;
        ageNodes.forEach(function (node) {
          node.textContent = node.dataset.refreshAge === "short"
            ? "Updated " + formatAge(ageMs) + " ago"
            : "Generated " + formatAge(ageMs) + " ago; stale after " + staleMinutes + " minutes.";
        });
      }

      updateRefreshHealth();
      window.setInterval(updateRefreshHealth, 30000);
    })();
    function toggleDashTheme() {
      const html = document.documentElement;
      const btn = document.getElementById('theme-toggle-btn');
      const isLight = html.classList.toggle('theme-light');
      try { localStorage.setItem('dash-theme', isLight ? 'light' : 'dark'); } catch(e) {}
      if (btn) btn.textContent = isLight ? 'Dark' : 'Light';
    }
    (function() {
      try {
        if (localStorage.getItem('dash-theme') === 'light') {
          document.documentElement.classList.add('theme-light');
          const btn = document.getElementById('theme-toggle-btn');
          if (btn) btn.textContent = 'Dark';
        }
      } catch(e) {}
    })();
    (function() {
      const card = document.getElementById('estate-profile');
      if (!card) return;
      const labelEl = document.getElementById('profile-label');
      const descEl = document.getElementById('profile-description');
      const outagesEl = document.getElementById('profile-outages');
      const buttonsEl = document.getElementById('profile-buttons');
      const dialog = document.getElementById('profile-confirm');
      const form = document.getElementById('profile-confirm-form');
      const nameInput = document.getElementById('profile-confirm-name');
      const titleEl = document.getElementById('profile-confirm-title');
      const dialogDesc = document.getElementById('profile-confirm-desc');
      const dialogOutages = document.getElementById('profile-confirm-outages');
      const jobList = document.getElementById('profile-confirm-jobs');
      const cancelBtn = document.getElementById('profile-confirm-cancel');
      let profiles = {};

      function openConfirm(name) {
        const profile = profiles[name];
        if (!profile || !form || !nameInput) return;
        nameInput.value = name;
        if (titleEl) titleEl.textContent = 'Switch to ' + profile.label;
        if (dialogDesc) dialogDesc.textContent = profile.description || '';
        if (dialogOutages) dialogOutages.textContent = profile.outages_text || 'none';
        if (jobList) {
          jobList.textContent = '';
          (profile.jobs || []).forEach(function(job) {
            const item = document.createElement('li');
            item.textContent = job.when + ' — ' + job.name;
            jobList.appendChild(item);
          });
        }
        if (dialog && typeof dialog.showModal === 'function') {
          dialog.showModal();
        } else if (window.confirm('Switch to ' + profile.label + '?')) {
          form.submit();
        }
      }

      function renderProfile(data) {
        if (!data || !data.active_profile) return;
        if (labelEl) labelEl.textContent = data.label || data.active_profile;
        if (descEl) descEl.textContent = data.description || '';
        if (outagesEl) outagesEl.textContent = 'Outages: ' + (data.outages_text || 'none');
        profiles = {};
        (data.profiles || []).forEach(function(profile) {
          profiles[profile.name] = profile;
        });
        if (!buttonsEl) return;
        buttonsEl.textContent = '';
        (data.profiles || []).forEach(function(profile) {
          const button = document.createElement('button');
          button.type = 'button';
          button.className = 'pill profile-button';
          button.dataset.profile = profile.name;
          button.textContent = profile.active ? profile.label + ' · active' : profile.label;
          if (profile.active) {
            button.disabled = true;
          } else {
            button.addEventListener('click', function() { openConfirm(profile.name); });
          }
          buttonsEl.appendChild(button);
        });
      }

      if (cancelBtn && dialog) {
        cancelBtn.addEventListener('click', function() { dialog.close(); });
      }

      fetch('/api/profile', { cache: 'no-store' })
        .then(function(response) { return response.ok ? response.json() : null; })
        .then(renderProfile)
        .catch(function() {});
    })();
    (function() {
      function showStatus(text) {
        const el = document.getElementById('utility-units-status');
        if (el) el.textContent = text;
      }
      function bindForms() {
        bindMeterForm();
        bindTariffForm();
      }
      function submit(body) {
        const panel = document.getElementById('utility-units');
        const details = panel ? panel.querySelector('details') : null;
        const keepOpen = details ? details.open : false;
        fetch('/api/utility-units', { method: 'POST', body: body })
          .then(function(response) {
            return response.json().then(function(data) {
              return { ok: response.ok, data: data };
            });
          })
          .then(function(result) {
            if (!result.ok) {
              showStatus(result.data.message || 'Could not record that.');
              return;
            }
            const holder = document.createElement('div');
            holder.innerHTML = result.data.html || '';
            const next = holder.firstElementChild;
            if (!panel || !next) return;
            const nextDetails = next.querySelector('details');
            if (nextDetails) nextDetails.open = keepOpen;
            panel.replaceWith(next);
            showStatus(result.data.message || 'Saved.');
            bindForms();
          })
          .catch(function() {
            showStatus('Recording needs the served dashboard; this page is a file.');
          });
      }
      function bindMeterForm() {
        const form = document.getElementById('utility-units-form');
        if (!form || form.dataset.bound === '1') return;
        form.dataset.bound = '1';
        form.addEventListener('submit', function(event) {
          event.preventDefault();
          const submitter = event.submitter;
          const kind = submitter ? submitter.value : 'reading';
          const body = new URLSearchParams();
          body.set('kind', kind);
          if (kind === 'topup') {
            body.set('units', form.units.value);
            if (form.cost && form.cost.value) body.set('cost', form.cost.value);
          } else {
            body.set('balance', form.balance.value);
          }
          submit(body);
        });
      }
      function bindTariffForm() {
        const form = document.getElementById('utility-tariff-form');
        if (!form || form.dataset.bound === '1') return;
        form.dataset.bound = '1';
        form.addEventListener('submit', function(event) {
          event.preventDefault();
          const body = new URLSearchParams();
          body.set('kind', 'tariff');
          body.set('rate', form.rate.value);
          body.set('fixed', form.fixed.value);
          if (form.from.value) body.set('from', form.from.value);
          if (form.note.value) body.set('note', form.note.value);
          submit(body);
        });
      }
      bindForms();
    })();

    (function() {
      const panel = document.getElementById('energy-rankings');
      const tbody = document.getElementById('energy-rankings-body');
      if (!panel || !tbody) return;
      const buttons = Array.from(panel.querySelectorAll('[data-rank-sort]'));
      function sortRows(mode) {
        const rows = Array.from(tbody.querySelectorAll('tr'));
        rows.sort(function(a, b) {
          if (mode === 'month') {
            return String(b.dataset.month || '').localeCompare(String(a.dataset.month || ''));
          }
          const av = parseFloat(a.dataset[mode]);
          const bv = parseFloat(b.dataset[mode]);
          const an = Number.isFinite(av) ? av : -1;
          const bn = Number.isFinite(bv) ? bv : -1;
          if (bn !== an) return bn - an;
          return String(b.dataset.month || '').localeCompare(String(a.dataset.month || ''));
        });
        rows.forEach(function(row, idx) {
          const rankCell = row.querySelector('[data-rank-num]');
          if (rankCell) rankCell.textContent = String(idx + 1);
          tbody.appendChild(row);
        });
        buttons.forEach(function(btn) {
          btn.setAttribute('aria-pressed', btn.dataset.rankSort === mode ? 'true' : 'false');
        });
      }
      buttons.forEach(function(btn) {
        btn.addEventListener('click', function() {
          sortRows(btn.dataset.rankSort || 'solar');
        });
      });
    })();

    (function() {
      const panel = document.getElementById('dashboard-controls');
      const refreshBtn = document.getElementById('refresh-now-btn');
      if (!panel && !refreshBtn) return;

      const statusEl = document.getElementById('controls-status');
      const pausePill = document.getElementById('ctrl-pause-state');
      const resumeBtn = document.getElementById('ctrl-resume-btn');
      const topupPill = document.getElementById('ctrl-topup-state');
      const cancelTopupBtn = document.getElementById('ctrl-topup-cancel-btn');
      const alertsPill = document.getElementById('ctrl-alerts-state');
      const batMuteBtn = document.getElementById('ctrl-toggle-battery-mute');
      const wasteMuteBtn = document.getElementById('ctrl-toggle-waste-mute');
      const outageGroup = document.getElementById('ctrl-outage-group');
      const dialog = document.getElementById('control-confirm');
      const dialogDesc = document.getElementById('control-confirm-desc');
      const dialogOk = document.getElementById('control-confirm-ok');
      const dialogCancel = document.getElementById('control-confirm-cancel');
      let currentState = null;
      let pendingAction = null;
      let busy = false;

      function setStatus(text) {
        if (statusEl) statusEl.textContent = text;
      }

      function setBusy(nextBusy) {
        busy = nextBusy;
        if (refreshBtn) refreshBtn.disabled = nextBusy;
        if (!panel) return;
        panel.querySelectorAll('button, input').forEach(function(el) {
          if (el.id === 'ctrl-topup-cancel-btn' && !nextBusy && currentState) {
            el.disabled = !currentState.topup_active;
            return;
          }
          el.disabled = nextBusy;
        });
      }

      function renderState(state) {
        if (!state || typeof state !== 'object') return;
        currentState = state;
        if (pausePill) {
          pausePill.textContent = state.paused ? 'Paused' : 'Active';
          pausePill.title = state.pause_message || '';
        }
        if (resumeBtn) resumeBtn.disabled = busy || !state.paused;
        if (topupPill) {
          topupPill.textContent = state.topup_active
            ? (state.topup_target_soc ? 'Active · ' + state.topup_target_soc + '%' : 'Active')
            : 'Idle';
          topupPill.title = state.topup_reason || '';
        }
        if (cancelTopupBtn) cancelTopupBtn.disabled = busy || !state.topup_active;
        if (outageGroup) {
          const mode = state.outage_days_mode || 'auto';
          outageGroup.querySelectorAll('[data-ctrl-outage]').forEach(function(btn) {
            btn.setAttribute('aria-pressed', btn.dataset.ctrlOutage === mode ? 'true' : 'false');
          });
        }
        if (batMuteBtn) {
          batMuteBtn.textContent = state.battery_alert_muted ? 'Unmute Battery' : 'Mute Battery';
        }
        if (wasteMuteBtn) {
          wasteMuteBtn.textContent = state.waste_alert_muted ? 'Unmute Waste' : 'Mute Waste';
        }
        if (alertsPill) {
          const notes = [];
          if (state.battery_alert_muted) notes.push('Battery muted');
          if (state.waste_alert_muted) notes.push('Waste muted');
          else if (state.waste_alert_snoozed) notes.push('Waste snoozed');
          alertsPill.textContent = notes.length ? notes.join(' · ') : 'All enabled';
        }
      }

      function runControl(params, label) {
        if (busy) return;
        setBusy(true);
        setStatus('Running ' + (label || params.action) + '…');
        const body = new URLSearchParams();
        Object.keys(params).forEach(function(key) {
          if (params[key] !== undefined && params[key] !== null && params[key] !== '') {
            body.set(key, String(params[key]));
          }
        });
        fetch('/api/control', { method: 'POST', body: body })
          .then(function(response) {
            return response.json().then(function(data) {
              return { ok: response.ok, data: data };
            });
          })
          .then(function(result) {
            const data = result.data || {};
            if (data.state) renderState(data.state);
            setStatus(data.message || (result.ok ? 'Done.' : 'Command failed.'));
            if (result.ok && data.reload) {
              window.setTimeout(function() { window.location.reload(); }, 800);
            }
          })
          .catch(function() {
            setStatus('Controls need the served dashboard; this page is a file.');
          })
          .finally(function() {
            setBusy(false);
            if (currentState) renderState(currentState);
          });
      }

      function confirmAndRun(message, params, label) {
        if (!message) {
          runControl(params, label);
          return;
        }
        if (dialog && typeof dialog.showModal === 'function') {
          pendingAction = { params: params, label: label };
          if (dialogDesc) dialogDesc.textContent = message;
          dialog.showModal();
        } else if (window.confirm(message)) {
          runControl(params, label);
        }
      }

      if (dialogCancel && dialog) {
        dialogCancel.addEventListener('click', function() {
          pendingAction = null;
          dialog.close();
        });
      }
      if (dialogOk && dialog) {
        dialogOk.addEventListener('click', function() {
          const next = pendingAction;
          pendingAction = null;
          dialog.close();
          if (next) runControl(next.params, next.label);
        });
      }

      if (refreshBtn) {
        refreshBtn.addEventListener('click', function() {
          const orig = refreshBtn.textContent;
          refreshBtn.textContent = 'Refreshing…';
          runControl({ action: 'refresh' }, 'refresh');
          window.setTimeout(function() {
            if (!busy) refreshBtn.textContent = orig;
          }, 1500);
        });
      }

      if (panel) {
        panel.querySelectorAll('[data-ctrl-action]').forEach(function(btn) {
          btn.addEventListener('click', function() {
            const params = { action: btn.dataset.ctrlAction };
            if (btn.dataset.ctrlHours) params.hours = btn.dataset.ctrlHours;
            if (btn.dataset.ctrlDuration) params.duration = btn.dataset.ctrlDuration;
            if (btn.dataset.ctrlTarget) params.target = btn.dataset.ctrlTarget;
            confirmAndRun(btn.dataset.ctrlConfirm || '', params, btn.textContent.trim());
          });
        });

        if (outageGroup) {
          outageGroup.querySelectorAll('[data-ctrl-outage]').forEach(function(btn) {
            btn.addEventListener('click', function() {
              runControl({ action: 'outage_days', mode: btn.dataset.ctrlOutage }, 'outage days');
            });
          });
        }

        [batMuteBtn, wasteMuteBtn].forEach(function(btn) {
          if (!btn) return;
          btn.addEventListener('click', function() {
            const target = btn.dataset.ctrlMuteTarget;
            const isMuted = currentState && (target === 'battery' ? currentState.battery_alert_muted : currentState.waste_alert_muted);
            runControl({ action: isMuted ? 'unmute_alert' : 'mute_alert', target: target }, btn.textContent.trim());
          });
        });

        const pauseForm = document.getElementById('ctrl-pause-form');
        if (pauseForm) {
          pauseForm.addEventListener('submit', function(event) {
            event.preventDefault();
            runControl({
              action: 'pause',
              hours: pauseForm.hours.value,
              reason: pauseForm.reason.value
            }, 'pause');
          });
        }

        const topupForm = document.getElementById('ctrl-topup-form');
        if (topupForm) {
          topupForm.addEventListener('submit', function(event) {
            event.preventDefault();
            const mins = topupForm.minutes.value.trim();
            const target = topupForm.target_soc.value.trim();
            const desc = target
              ? 'Start top-up to ' + target + '% SOC (switches to Utility first and auto-returns to SBU)?'
              : 'Start top-up for ' + (mins || '?') + ' minute(s) (switches to Utility first and auto-returns to SBU)?';
            confirmAndRun(desc, {
              action: 'topup_start',
              minutes: mins,
              target_soc: target
            }, 'top-up');
          });
        }

        const adoptForm = document.getElementById('ctrl-adopt-form');
        if (adoptForm) {
          adoptForm.addEventListener('submit', function(event) {
            event.preventDefault();
            const target = adoptForm.target_soc.value.trim();
            confirmAndRun(
              'Claim Guard ownership of current Utility mode and auto-return to SBU at ' + (target || '?') + '% SOC?',
              { action: 'adopt_utility', target_soc: target },
              'adopt utility'
            );
          });
        }

        fetch('/api/control', { cache: 'no-store' })
          .then(function(response) { return response.ok ? response.json() : null; })
          .then(renderState)
          .catch(function() {});
      }
    })();
