/**
 * Release metrics, verification marker parsing, KMI badges, and Build Stats SVG charts.
 */
(function (root, factory) {
  const api = factory(root);
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.KBHubModules = root.KBHubModules || {};
    root.KBHubModules.metrics = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : window, function () {
  "use strict";

  let _core = {
    SOURCES: [],
    classifySourceText: () => "",
    matchSource: () => false,
    stripMarkers: (s) => String(s || ""),
  };

  function initMetricsCore(core) {
    if (core && typeof core === "object") _core = { ..._core, ...core };
  }

  function parseDurationText(raw) {
    const s = String(raw || "").trim();
    if (!s) return null;
    const h = s.match(/(\d+)\s*h\b/i);
    const m = s.match(/(\d+)\s*m\b/i);
    const sec = s.match(/(\d+)\s*s\b/i);
    if (!h && !m && !sec) return null;
    return (h ? Number(h[1]) * 3600 : 0) + (m ? Number(m[1]) * 60 : 0) + (sec ? Number(sec[1]) : 0);
  }

  function fmtDuration(seconds) {
    if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "n/a";
    const total = Math.round(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
    if (m > 0) return `${m}m ${String(s).padStart(2, "0")}s`;
    return `${s}s`;
  }

  function parseAuditMarker(body) {
    const m = String(body || "").match(/<!--\s*release-audit:\s*(\{.*?\})\s*-->/);
    if (!m) return null;
    try {
      const parsed = JSON.parse(m[1]);
      return parsed && typeof parsed === "object" ? parsed : null;
    } catch {
      return null;
    }
  }

  function parseVerifiedStamp(body) {
    const m = String(body || "").match(/<!--\s*kb-verified:\s*(\{[\s\S]*?\})\s*-->/);
    if (!m) return null;
    try {
      const parsed = JSON.parse(m[1]);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
      return {
        verified: true,
        date: String(parsed.date || "").trim().slice(0, 10),
        device: String(parsed.device || "").trim().slice(0, 32),
        note: String(parsed.note || "").trim().slice(0, 140),
      };
    } catch {
      return null;
    }
  }

  const SOURCE_KEY_TO_LABEL = {
    "aospa-shadedark": "AOSPA",
    aospa: "AOSPA",
    "aospa-lkm": "AOSPA LKM",
    evolutionx: "Evolution X",
    pixelos: "PixelOS",
    lineage: "LineageOS",
    crdroid: "crDroid",
    infinityx: "InfinityX",
    lunaris: "Lunaris",
    bouquet: "Bouquet",
    melt: "Melt",
    glow: "Melt",
    custom: "Custom",
  };

  function detectReleaseSourceLabel(rel, marker) {
    const srcKey = marker && typeof marker.source === "string" ? marker.source.trim().toLowerCase() : "";
    if (srcKey && SOURCE_KEY_TO_LABEL[srcKey]) return SOURCE_KEY_TO_LABEL[srcKey];
    const hay = _core.classifySourceText(rel || {});
    for (const src of _core.SOURCES) {
      if (src !== "All" && _core.matchSource(hay, src)) return src;
    }
    return "Other";
  }

  function parseBuildMetrics(rel) {
    const body = String((rel && rel.body) || "");
    const bodyNoDetails = _core.stripMarkers(body).replace(/<details>[\s\S]*?<\/details>/gi, " ");
    const marker = parseAuditMarker(body);
    const firstEntry = marker && Array.isArray(marker.entries) && marker.entries.length ? marker.entries[0] : null;

    let durationSeconds =
      firstEntry && typeof firstEntry.duration_seconds === "number" ? firstEntry.duration_seconds : null;
    if (durationSeconds == null) {
      const durM = bodyNoDetails.match(/duration\s+`([^`]+)`/i);
      if (durM) durationSeconds = parseDurationText(durM[1]);
    }

    let imageMiB =
      firstEntry && typeof firstEntry.image_size_bytes === "number" && firstEntry.image_size_bytes > 0
        ? Number((firstEntry.image_size_bytes / (1024 * 1024)).toFixed(2))
        : null;
    if (imageMiB == null) {
      const imgM = bodyNoDetails.match(/\bImage(?:\.gz(?:-dtb)?)?\s+([0-9]+(?:\.[0-9]+)?)\s*MiB\b/i);
      if (imgM) imageMiB = Number(imgM[1]);
    }

    let ccachePct =
      firstEntry && typeof firstEntry.ccache_hit_rate_pct === "number" ? firstEntry.ccache_hit_rate_pct : null;
    if (ccachePct == null) {
      const ccM = bodyNoDetails.match(/ccache\s+`([0-9]+(?:\.[0-9]+)?)%`/i);
      if (ccM) ccachePct = Number(ccM[1]);
    }

    let zipBytes =
      firstEntry && typeof firstEntry.zip_size_bytes === "number" && firstEntry.zip_size_bytes > 0
        ? firstEntry.zip_size_bytes
        : 0;
    if (!zipBytes && Array.isArray(rel && rel.assets)) {
      const isRestore = (name) => /^restore-boot-/i.test(String(name || ""));
      const z =
        rel.assets.find((a) => a && /\.zip$/i.test(String(a.name || "")) && !isRestore(a.name) && Number(a.size) > 0) ||
        rel.assets.find((a) => a && /\.zip$/i.test(String(a.name || "")) && Number(a.size) > 0);
      if (z) zipBytes = Number(z.size);
    }
    const zipMiB = zipBytes > 0 ? Number((zipBytes / (1024 * 1024)).toFixed(2)) : null;
    const kmi = parseKmiInfo(rel, marker);

    return {
      tag: String((rel && rel.tag_name) || ""),
      name: String((rel && (rel.name || rel.tag_name)) || ""),
      date: String((rel && (rel.published_at || rel.created_at)) || "").slice(0, 10),
      source: detectReleaseSourceLabel(rel, marker),
      durationSeconds,
      imageMiB,
      zipMiB,
      ccachePct,
      kmiStatus: kmi ? kmi.status : "",
      kmiChanged: kmi ? kmi.changedCount : 0,
      kmiRemoved: kmi ? kmi.removedCount : 0,
      kmiDigest: kmi ? kmi.digest : "",
    };
  }

  function parseKmiInfo(rel, preParsedMarker) {
    const marker = preParsedMarker !== undefined ? preParsedMarker : parseAuditMarker((rel && rel.body) || "");
    const entries = marker && Array.isArray(marker.entries) ? marker.entries : [];
    for (const entry of entries) {
      if (entry && entry.kmi && typeof entry.kmi === "object" && entry.kmi.status) {
        const k = entry.kmi;
        return {
          status: String(k.status).toLowerCase(),
          baseSymbols: Number(k.base_symbols || 0),
          changedCount: Number(k.changed_count || 0),
          removedCount: Number(k.removed_count || 0),
          addedCount: Number(k.added_count || 0),
          digest: String(k.digest || ""),
        };
      }
    }
    return null;
  }

  function computeChartPoints(values, width, height, pad, fixedMin, fixedMax) {
    if (!values.length) return { points: [], minVal: 0, maxVal: 0 };
    let minVal = fixedMin != null ? fixedMin : Math.min(...values);
    let maxVal = fixedMax != null ? fixedMax : Math.max(...values);
    if (minVal === maxVal) {
      const bump = minVal === 0 ? 1 : Math.abs(minVal) * 0.15;
      minVal = Math.max(0, minVal - bump);
      maxVal = maxVal + bump;
    }
    const innerW = Math.max(1, width - pad.left - pad.right);
    const innerH = Math.max(1, height - pad.top - pad.bottom);
    const span = maxVal - minVal || 1;
    const points = values.map((v, idx) => {
      const x = values.length === 1 ? pad.left + innerW / 2 : pad.left + (innerW * idx) / (values.length - 1);
      const y = pad.top + innerH - ((v - minVal) / span) * innerH;
      return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)), value: v };
    });
    return { points, minVal, maxVal };
  }

  function createStatsController(ctx) {
    let activeStatsSource = "All";

    const SVG_NS = "http://www.w3.org/2000/svg";

    function svgEl(tag, attrs, text) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      el.setAttribute(k, String(v));
    }
    if (text != null) el.textContent = String(text);
    return el;
    }

    function buildLineChartCard(title, rows, valueGetter, fmtVal, colorVar, fixedMin, fixedMax) {
    const card = document.createElement("div");
    card.className = "chart-card";

    const valid = rows
      .map((r) => ({ row: r, val: valueGetter(r) }))
      .filter((item) => item.val != null && Number.isFinite(item.val));

    const head = document.createElement("div");
    head.className = "chart-head";
    const h3 = document.createElement("h3");
    h3.className = "chart-title";
    h3.textContent = title;
    const meta = document.createElement("span");
    meta.className = "chart-meta";
    meta.textContent = valid.length ? `${valid.length} release(s) · latest ${fmtVal(valid[valid.length - 1].val)}` : "no data";
    head.appendChild(h3);
    head.appendChild(meta);
    card.appendChild(head);

    if (!valid.length) {
      const emp = document.createElement("div");
      emp.className = "asset-size";
      emp.textContent = "No build stats recorded yet for this filter.";
      card.appendChild(emp);
      return card;
    }

    const W = 440;
    const H = 180;
    const pad = { top: 14, right: 16, bottom: 26, left: 48 };
    const values = valid.map((item) => item.val);
    const { points, minVal, maxVal } = computeChartPoints(values, W, H, pad, fixedMin, fixedMax);

    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart-svg", role: "img", "aria-label": title });

    const gridSteps = 3;
    for (let i = 0; i <= gridSteps; i += 1) {
      const frac = i / gridSteps;
      const y = Number((pad.top + (H - pad.top - pad.bottom) * frac).toFixed(1));
      const tickVal = maxVal - (maxVal - minVal) * frac;
      svg.appendChild(svgEl("line", { x1: pad.left, y1: y, x2: W - pad.right, y2: y, class: "chart-grid-line" }));
      svg.appendChild(svgEl("text", { x: pad.left - 6, y: y + 3, "text-anchor": "end", class: "chart-axis-label" }, fmtVal(tickVal)));
    }

    const baseY = H - pad.bottom;
    if (points.length >= 2) {
      const linePath = points.map((p, i) => `${i === 0 ? "M" : "L"}${p.x},${p.y}`).join(" ");
      const areaPath = `${linePath} L${points[points.length - 1].x},${baseY} L${points[0].x},${baseY} Z`;
      svg.appendChild(svgEl("path", { d: areaPath, fill: `var(${colorVar})`, "fill-opacity": "0.14" }));
      svg.appendChild(svgEl("path", { d: linePath, fill: "none", stroke: `var(${colorVar})`, "stroke-width": "2.2", "stroke-linejoin": "round", "stroke-linecap": "round" }));
    }

    points.forEach((p, idx) => {
      const item = valid[idx];
      const detail = `${item.row.tag} (${item.row.source} · ${item.row.date}): ${fmtVal(item.val)}`;
      const dot = svgEl("circle", { cx: p.x, cy: p.y, r: points.length > 12 ? 3.5 : 4.5, fill: `var(${colorVar})`, class: "chart-dot" });
      dot.appendChild(svgEl("title", {}, detail));
      dot.addEventListener("click", () => {
        meta.textContent = detail;
      });
      svg.appendChild(dot);
    });

    const firstRow = valid[0].row;
    const lastRow = valid[valid.length - 1].row;
    svg.appendChild(svgEl("text", { x: pad.left, y: H - 6, "text-anchor": "start", class: "chart-axis-label" }, firstRow.date || firstRow.tag));
    if (valid.length > 1) {
      svg.appendChild(svgEl("text", { x: W - pad.right, y: H - 6, "text-anchor": "end", class: "chart-axis-label" }, lastRow.date || lastRow.tag));
    }

    card.appendChild(svg);
    return card;
    }

    function renderBuildStats() {
    const filterWrap = document.getElementById("stats-source-filters");
    const kpiWrap = document.getElementById("stats-kpis");
    const chartsWrap = document.getElementById("stats-charts");
    filterWrap.textContent = "";
    kpiWrap.textContent = "";
    chartsWrap.textContent = "";

    if (!ctx.getReleasesLoaded()) {
      const msg = document.createElement("div");
      msg.className = "empty";
      msg.textContent = ctx.getReleasesError()
        ? `Could not load build statistics (${ctx.getReleasesError()}).`
        : "Loading build statistics...";
      chartsWrap.appendChild(msg);
      return;
    }

    const metrics = ctx.getReleases()
      .map(parseBuildMetrics)
      .filter((m) => m.durationSeconds != null || m.imageMiB != null || m.ccachePct != null);

    const availableSources = ["All"];
    for (const s of ctx.getSources()) {
      if (s !== "All" && metrics.some((m) => m.source === s)) availableSources.push(s);
    }
    if (!availableSources.includes(activeStatsSource)) activeStatsSource = "All";

    ctx.buildPills(
      "stats-source-filters",
      "Source",
      availableSources,
      () => activeStatsSource,
      (v) => {
        activeStatsSource = v;
      },
      renderBuildStats
    );

    const filtered = (activeStatsSource === "All" ? metrics : metrics.filter((m) => m.source === activeStatsSource))
      .slice(0, 20)
      .reverse();

    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "No build statistics found in recent releases yet.";
      chartsWrap.appendChild(empty);
      return;
    }

    const avg = (arr) => (arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : null);
    const durs = filtered.map((m) => m.durationSeconds).filter((v) => v != null);
    const imgs = filtered.map((m) => m.imageMiB).filter((v) => v != null);
    const ccs = filtered.map((m) => m.ccachePct).filter((v) => v != null);

    const kpis = [
      ["Avg Duration", fmtDuration(avg(durs)), durs.length ? `latest ${fmtDuration(durs[durs.length - 1])}` : "no samples"],
      ["Latest Image Size", imgs.length ? `${imgs[imgs.length - 1].toFixed(2)} MiB` : "n/a", imgs.length ? `avg ${avg(imgs).toFixed(2)} MiB` : "no samples"],
      ["Avg ccache Hit Rate", ccs.length ? `${avg(ccs).toFixed(1)}%` : "n/a", ccs.length ? `latest ${ccs[ccs.length - 1].toFixed(1)}%` : "no samples"],
      ["Sampled Releases", String(filtered.length), activeStatsSource === "All" ? "across all sources" : activeStatsSource],
    ];
    for (const [label, value, sub] of kpis) {
      const c = document.createElement("div");
      c.className = "kpi-card";
      const l = document.createElement("span");
      l.className = "kpi-label";
      l.textContent = label;
      const v = document.createElement("span");
      v.className = "kpi-value";
      v.textContent = value;
      const s = document.createElement("span");
      s.className = "kpi-sub";
      s.textContent = sub;
      c.appendChild(l);
      c.appendChild(v);
      c.appendChild(s);
      kpiWrap.appendChild(c);
    }

    chartsWrap.appendChild(
      buildLineChartCard("Build Duration (minutes)", filtered, (r) => (r.durationSeconds != null ? Number((r.durationSeconds / 60).toFixed(1)) : null), (v) => `${v.toFixed(1)}m`, "--accent", 0, null)
    );
    chartsWrap.appendChild(
      buildLineChartCard("Kernel Image Size (MiB)", filtered, (r) => r.imageMiB, (v) => `${v.toFixed(1)}M`, "--green", null, null)
    );
    chartsWrap.appendChild(
      buildLineChartCard("ccache Hit Rate (%)", filtered, (r) => r.ccachePct, (v) => `${v.toFixed(0)}%`, "--amber", 0, 100)
    );
    }

    // ---- Interactive Build Composer ----

    return { renderBuildStats };
  }

  return {
    initMetricsCore,
    parseDurationText,
    fmtDuration,
    parseAuditMarker,
    parseVerifiedStamp,
    SOURCE_KEY_TO_LABEL,
    detectReleaseSourceLabel,
    parseBuildMetrics,
    parseKmiInfo,
    computeChartPoints,
    createStatsController,
  };
});
