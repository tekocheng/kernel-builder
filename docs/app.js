// Kernel Hub frontend logic (zero-backend GitHub Pages portal).
((root) => {
  const SOURCES = ["All", "AOSPA", "Evolution X", "PixelOS", "LineageOS", "crDroid", "InfinityX", "Shinkai", "Lunaris", "Bouquet", "Melt", "Custom"];
  const MANAGERS = ["All", "KernelSU-Next", "KernelSU", "SukiSU", "BakaSU", "Menu"];
  const IGNORED_TAGS = new Set(["melt-seed"]);

  function fmtMiB(bytes) {
    if (!bytes || bytes <= 0) return "0 MiB";
    return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
  }

  function parseUname(body) {
    if (!body) return "";
    const m = body.match(/Kernel\s+`uname`\s*\|\s*`([^`]+)`/i);
    return m ? m[1] : "";
  }

  function parseShaMap(body) {
    const map = {};
    if (!body) return map;
    const sections = body.split(/^###\s+`/m);
    for (const sec of sections) {
      const nameMatch = sec.match(/^([^`]+)`/);
      const shaMatch = sec.match(/\b([0-9a-f]{64})\b/i);
      if (nameMatch && shaMatch) map[nameMatch[1]] = shaMatch[1].toLowerCase();
      const bootRegex = /`([^`\s]+\.img)`[^\n]*?`([0-9a-f]{64})`/gi;
      let bm;
      while ((bm = bootRegex.exec(sec)) !== null) {
        map[bm[1]] = bm[2].toLowerCase();
      }
    }
    return map;
  }

  function stripMarkers(body) {
    return (body || "").replace(/<!--[\s\S]*?-->/g, "").trim();
  }

  function classifyText(rel) {
    const assets = (rel.assets || []).map((a) => a.name).join(" ");
    return `${rel.tag_name || ""} ${rel.name || ""} ${assets} ${rel.body || ""}`.toLowerCase();
  }

  function classifySourceText(rel) {
    const assets = (rel.assets || []).map((a) => a.name).join(" ");
    const bodyNoDetails = stripMarkers(rel.body || "").replace(/<details>[\s\S]*?<\/details>/gi, " ");
    return `${rel.tag_name || ""} ${rel.name || ""} ${assets} ${bodyNoDetails}`.toLowerCase();
  }

  function matchSource(haystack, source) {
    if (source === "All") return true;
    const map = {
      "AOSPA": ["aospa", "calcite"],
      "Evolution X": ["evolutionx", "evolution x", "evox"],
      "PixelOS": ["pixelos", "pixel os"],
      "LineageOS": ["lineage"],
      "crDroid": ["crdroid"],
      "InfinityX": ["infinityx"],
      "Shinkai": ["shinkai"],
      "Lunaris": ["lunaris"],
      "Bouquet": ["bouquet"],
      "Melt": ["melt"],
      "Custom": ["custom"],
    };
    return (map[source] || [source.toLowerCase()]).some((tok) => haystack.includes(tok));
  }

  function matchManager(haystack, mgr) {
    if (mgr === "All") return true;
    if (mgr === "KernelSU-Next") return haystack.includes("kernelsu-next") || haystack.includes("ksunext");
    if (mgr === "KernelSU") return /\bkernelsu\b(?!-next)/.test(haystack);
    if (mgr === "SukiSU") return haystack.includes("sukisu");
    if (mgr === "BakaSU") return haystack.includes("bakasu");
    if (mgr === "Menu") return haystack.includes("menu") || haystack.includes("image-menu");
    return true;
  }

  const helpers = {
    SOURCES,
    MANAGERS,
    IGNORED_TAGS,
    fmtMiB,
    parseUname,
    parseShaMap,
    stripMarkers,
    classifyText,
    classifySourceText,
    matchSource,
    matchManager,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = helpers;
    return;
  }

  const QR = root.KernelHubQR;

  function detectRepo() {
    const params = new URLSearchParams(window.location.search);
    const q = (params.get("repo") || "").trim();
    if (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(q)) return q;
    const host = window.location.hostname || "";
    if (host.endsWith(".github.io")) {
      const owner = host.slice(0, -".github.io".length);
      const seg = (window.location.pathname || "").split("/").filter(Boolean)[0];
      if (owner && seg) return `${owner}/${seg}`;
    }
    return "tekocheng/kernel-builder";
  }

  const repo = detectRepo();
  const repoUrl = `https://github.com/${repo}`;
  document.getElementById("repo-link").href = repoUrl;
  document.getElementById("releases-link").href = `${repoUrl}/releases`;
  document.getElementById("repo-pill").textContent = repo;
  document.getElementById("hub-title").textContent = `${repo.split("/")[1]} Hub`;

  document.getElementById("theme-toggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme");
    document.documentElement.setAttribute("data-theme", cur === "light" ? "dark" : "light");
  });

  let toastTimer = null;
  function showToast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
  }

  async function copyText(text, label) {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`Copied ${label}`);
    } catch {
      showToast(`Copy failed — ${label}`);
    }
  }

  let currentQrUrl = "";
  function openQrModal(title, url) {
    currentQrUrl = url;
    document.getElementById("qr-title").textContent = title;
    document.getElementById("qr-url").textContent = url;
    const box = document.getElementById("qr-box");
    box.textContent = "";
    const svg = QR ? QR.toSvg(url) : null;
    if (svg) {
      box.appendChild(svg);
    } else {
      const p = document.createElement("span");
      p.style.color = "#111";
      p.textContent = "URL is too long for compact QR — use Copy URL below.";
      box.appendChild(p);
    }
    document.getElementById("qr-modal").classList.remove("hidden");
  }

  function closeQrModal() {
    document.getElementById("qr-modal").classList.add("hidden");
  }

  document.getElementById("qr-close").addEventListener("click", closeQrModal);
  document.getElementById("qr-copy").addEventListener("click", () => copyText(currentQrUrl, "URL"));
  document.getElementById("qr-modal").addEventListener("click", (e) => {
    if (e.target.id === "qr-modal") closeQrModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeQrModal();
  });

  let allReleases = [];
  let activeSource = "All";
  let activeManager = "All";
  let catalogLoaded = false;
  let catalogLoading = false;

  function createButton(label, onClick, primary = false) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = primary ? "btn btn-primary" : "btn";
    btn.textContent = label;
    btn.addEventListener("click", onClick);
    return btn;
  }

  function createLink(label, href, primary = false) {
    const a = document.createElement("a");
    a.className = primary ? "btn btn-primary" : "btn";
    a.textContent = label;
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener";
    return a;
  }

  function renderLatestStrip() {
    const sec = document.getElementById("latest-section");
    const strip = document.getElementById("latest-strip");
    strip.textContent = "";
    const romList = SOURCES.filter((s) => s !== "All" && s !== "Custom");
    const cards = [];

    for (const rom of romList) {
      const rel = allReleases.find((r) => matchSource(classifySourceText(r), rom));
      if (!rel) continue;
      const zip = (rel.assets || []).find((a) => a.name.endsWith(".zip"));
      const ota = (rel.assets || []).find((a) => a.name === "ota.json");
      const card = document.createElement("div");
      card.className = "mini-card";

      const head = document.createElement("div");
      head.className = "mini-card-head";
      const rEl = document.createElement("span");
      rEl.className = "mini-rom";
      rEl.textContent = rom;
      const dEl = document.createElement("span");
      dEl.className = "mini-date";
      dEl.textContent = (rel.published_at || rel.created_at || "").slice(0, 10);
      head.appendChild(rEl);
      head.appendChild(dEl);
      card.appendChild(head);

      const tagEl = document.createElement("div");
      tagEl.className = "mini-tag";
      tagEl.textContent = zip ? `${zip.name} (${fmtMiB(zip.size)})` : rel.tag_name;
      card.appendChild(tagEl);

      const acts = document.createElement("div");
      acts.className = "asset-actions";
      if (zip) {
        acts.appendChild(createLink("Download", zip.browser_download_url, true));
        acts.appendChild(createButton("QR", () => openQrModal(`${rom} ZIP`, zip.browser_download_url)));
      }
      if (ota) {
        acts.appendChild(createButton("OTA", () => copyText(ota.browser_download_url, `${rom} OTA URL`)));
      }
      card.appendChild(acts);
      cards.push(card);
    }

    if (cards.length) {
      cards.forEach((c) => strip.appendChild(c));
      sec.classList.remove("hidden");
    } else {
      sec.classList.add("hidden");
    }
  }

  function buildPills(containerId, label, items, getActive, onSelect) {
    const rootEl = document.getElementById(containerId);
    rootEl.textContent = "";
    const lbl = document.createElement("span");
    lbl.className = "filter-label";
    lbl.textContent = label;
    rootEl.appendChild(lbl);
    for (const item of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pill" + (getActive() === item ? " active" : "");
      btn.textContent = item;
      btn.addEventListener("click", () => {
        onSelect(item);
        renderFilters();
        renderReleases();
      });
      rootEl.appendChild(btn);
    }
  }

  function renderFilters() {
    buildPills("source-filters", "Source", SOURCES, () => activeSource, (v) => { activeSource = v; });
    buildPills("manager-filters", "Manager", MANAGERS, () => activeManager, (v) => { activeManager = v; });
  }

  function renderReleases() {
    const grid = document.getElementById("releases-grid");
    const status = document.getElementById("status-text");
    const query = (document.getElementById("search-input").value || "").trim().toLowerCase();

    const filtered = allReleases.filter((rel) => {
      const srcHay = classifySourceText(rel);
      if (!matchSource(srcHay, activeSource)) return false;
      if (!matchManager(srcHay, activeManager)) return false;
      if (query && !classifyText(rel).includes(query)) return false;
      return true;
    });

    status.textContent = `Showing ${filtered.length} of ${allReleases.length} release(s)`;
    grid.textContent = "";

    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = allReleases.length
        ? "No releases match the current filters."
        : "No public kernel releases published yet. Publish a release on GitHub to see it here automatically.";
      grid.appendChild(empty);
      return;
    }

    filtered.forEach((rel, idx) => {
      const card = document.createElement("article");
      card.className = "card";

      const top = document.createElement("div");
      top.className = "card-top";
      const titleWrap = document.createElement("div");

      const h2 = document.createElement("h2");
      h2.className = "card-title";
      h2.textContent = rel.name || rel.tag_name;
      titleWrap.appendChild(h2);

      const meta = document.createElement("div");
      meta.className = "card-meta";
      const tagBadge = document.createElement("span");
      tagBadge.className = "badge";
      tagBadge.textContent = rel.tag_name;
      meta.appendChild(tagBadge);

      if (idx === 0 && activeSource === "All" && activeManager === "All" && !query) {
        const latest = document.createElement("span");
        latest.className = "badge badge-latest";
        latest.textContent = "Latest";
        meta.appendChild(latest);
      }
      if (rel.prerelease) {
        const pre = document.createElement("span");
        pre.className = "badge badge-pre";
        pre.textContent = "Pre-release";
        meta.appendChild(pre);
      }
      const dateSpan = document.createElement("span");
      const pub = rel.published_at || rel.created_at || "";
      dateSpan.textContent = pub ? pub.slice(0, 10) : "";
      meta.appendChild(dateSpan);

      titleWrap.appendChild(meta);
      top.appendChild(titleWrap);

      const topActions = document.createElement("div");
      topActions.className = "asset-actions";
      const otaAsset = (rel.assets || []).find((a) => a.name === "ota.json");
      if (otaAsset) {
        topActions.appendChild(createButton("Copy OTA URL", () => copyText(otaAsset.browser_download_url, "OTA JSON URL")));
        topActions.appendChild(createButton("OTA QR", () => openQrModal("FKM / Horizon OTA JSON", otaAsset.browser_download_url)));
      }
      topActions.appendChild(createLink("GitHub Release", rel.html_url));
      top.appendChild(topActions);
      card.appendChild(top);

      const uname = parseUname(rel.body || "");
      if (uname) {
        const unameEl = document.createElement("div");
        unameEl.className = "uname-line";
        unameEl.textContent = `uname: ${uname}`;
        card.appendChild(unameEl);
      }

      const shaMap = parseShaMap(rel.body || "");
      const downloadables = (rel.assets || []).filter((a) => a.name.endsWith(".zip") || a.name.endsWith(".img"));
      if (downloadables.length) {
        const list = document.createElement("div");
        list.className = "asset-list";
        for (const asset of downloadables) {
          const row = document.createElement("div");
          row.className = "asset-row";

          const info = document.createElement("div");
          info.className = "asset-info";
          const nameEl = document.createElement("div");
          nameEl.className = "asset-name";
          nameEl.textContent = asset.name;
          const sizeEl = document.createElement("div");
          sizeEl.className = "asset-size";
          sizeEl.textContent = `${fmtMiB(asset.size)} · ${asset.download_count || 0} downloads`;
          info.appendChild(nameEl);
          info.appendChild(sizeEl);
          row.appendChild(info);

          const actions = document.createElement("div");
          actions.className = "asset-actions";
          actions.appendChild(createLink("Download", asset.browser_download_url, asset.name.endsWith(".zip")));
          actions.appendChild(createButton("QR", () => openQrModal(asset.name, asset.browser_download_url)));

          if (shaMap[asset.name]) {
            actions.appendChild(createButton("SHA-256", () => copyText(shaMap[asset.name], "SHA-256")));
          }
          const stem = asset.name.replace(/\.(zip|img)$/i, "");
          const perOta = (rel.assets || []).find((a) => a.name === `ota-${stem}.json`);
          if (perOta) {
            actions.appendChild(createButton("OTA JSON", () => copyText(perOta.browser_download_url, "variant OTA URL")));
          }
          actions.appendChild(
            createButton("SLSA Verify", () =>
              copyText(`gh attestation verify ${asset.name} -R ${repo}`, "SLSA verify command")
            )
          );
          row.appendChild(actions);
          list.appendChild(row);
        }
        card.appendChild(list);
      }

      const cleanNotes = stripMarkers(rel.body || "");
      if (cleanNotes) {
        const det = document.createElement("details");
        const sum = document.createElement("summary");
        sum.textContent = "Release notes & changelog";
        const pre = document.createElement("pre");
        pre.className = "notes-pre";
        pre.textContent = cleanNotes;
        det.appendChild(sum);
        det.appendChild(pre);
        card.appendChild(det);
      }

      grid.appendChild(card);
    });
  }

  async function loadCatalog() {
    if (catalogLoaded || catalogLoading) return;
    catalogLoading = true;
    const base = `https://raw.githubusercontent.com/${repo}/HEAD/config`;
    const srcGrid = document.getElementById("sources-grid");
    const preGrid = document.getElementById("presets-grid");
    srcGrid.textContent = "Loading kernel trees...";
    preGrid.textContent = "Loading Kconfig presets...";

    try {
      const [sResp, pResp] = await Promise.all([
        fetch(`${base}/sources.json`),
        fetch(`${base}/kconfig-presets.json`),
      ]);
      if (!sResp.ok || !pResp.ok) {
        throw new Error(`HTTP ${sResp.status}/${pResp.status}`);
      }
      const sources = await sResp.json();
      const presets = await pResp.json();

      const allSources = {
        ...sources,
        bouquet: {
          display: "Bouquet",
          rom: "Pzqqt Bouquet (AOSP, modules + DTB)",
          repo: "Pzqqt/android_kernel_xiaomi_marble",
          ref: "bouquet_ci",
          toolchain: "llvm-slim-23.1.7",
        },
        melt: {
          display: "Melt",
          rom: "Pzqqt Melt (HyperOS, modules + DTB / menu)",
          repo: "Pzqqt/android_kernel_xiaomi_marble",
          ref: "melt-rebase-4LazyGoogle",
          toolchain: "llvm-slim-23.1.7",
        },
      };

      srcGrid.textContent = "";
      for (const [key, entry] of Object.entries(allSources)) {
        if (key === "custom") continue;
        const c = document.createElement("div");
        c.className = "mini-card";
        const head = document.createElement("div");
        head.className = "mini-card-head";
        const title = document.createElement("span");
        title.className = "mini-rom";
        title.textContent = `${entry.display || key} (${key})`;
        const tc = document.createElement("span");
        tc.className = "badge";
        tc.textContent = entry.toolchain || "auto";
        head.appendChild(title);
        head.appendChild(tc);
        c.appendChild(head);

        const rom = document.createElement("div");
        rom.className = "asset-size";
        rom.textContent = entry.rom || "";
        c.appendChild(rom);

        const repoLine = document.createElement("div");
        repoLine.className = "mini-tag";
        const r = entry.repo || entry.manifest_repo || "";
        const ref = entry.ref || entry.manifest_ref || "";
        repoLine.textContent = r ? `${r} @ ${ref}` : "";
        c.appendChild(repoLine);
        srcGrid.appendChild(c);
      }

      preGrid.textContent = "";
      for (const [name, entry] of Object.entries(presets)) {
        const c = document.createElement("div");
        c.className = "mini-card";
        const head = document.createElement("div");
        head.className = "mini-card-head";
        const k = document.createElement("span");
        k.className = "mini-rom";
        k.textContent = name;
        head.appendChild(k);
        head.appendChild(createButton("Copy", () => copyText(name, `preset '${name}'`)));
        c.appendChild(head);

        const desc = document.createElement("div");
        desc.className = "asset-size";
        desc.textContent = entry.description || "";
        c.appendChild(desc);

        const opts = document.createElement("div");
        opts.className = "mini-tag";
        opts.textContent = Object.entries(entry.options || {})
          .map(([sym, val]) => `${sym}=${val}`)
          .join(" ");
        c.appendChild(opts);
        preGrid.appendChild(c);
      }
      catalogLoaded = true;
    } catch {
      srcGrid.textContent = "Could not load config/sources.json from GitHub raw.";
      preGrid.textContent = "Could not load config/kconfig-presets.json from GitHub raw.";
    } finally {
      catalogLoading = false;
    }
  }

  function switchTab(tab) {
    const isRel = tab === "releases";
    document.getElementById("tab-releases").classList.toggle("active", isRel);
    document.getElementById("tab-catalog").classList.toggle("active", !isRel);
    document.getElementById("panel-releases").classList.toggle("hidden", !isRel);
    document.getElementById("panel-catalog").classList.toggle("hidden", isRel);
    if (!isRel) loadCatalog();
  }

  document.getElementById("tab-releases").addEventListener("click", () => switchTab("releases"));
  document.getElementById("tab-catalog").addEventListener("click", () => switchTab("catalog"));

  async function loadReleases() {
    const status = document.getElementById("status-text");
    try {
      const resp = await fetch(`https://api.github.com/repos/${repo}/releases?per_page=30`, {
        headers: { Accept: "application/vnd.github+json" },
      });
      if (!resp.ok) throw new Error(`GitHub API returned HTTP ${resp.status}`);
      const data = await resp.json();
      allReleases = (Array.isArray(data) ? data : []).filter(
        (rel) => !rel.draft && !IGNORED_TAGS.has(String(rel.tag_name || "").toLowerCase())
      );
      renderLatestStrip();
      renderReleases();
    } catch (err) {
      status.textContent = `Could not load releases (${err.message}).`;
      const grid = document.getElementById("releases-grid");
      grid.textContent = "";
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "GitHub API rate limit or network error. Use the 'All Releases' button above to browse directly on GitHub.";
      grid.appendChild(empty);
    }
  }

  document.getElementById("search-input").addEventListener("input", renderReleases);
  renderFilters();
  loadReleases();
})(typeof globalThis !== "undefined" ? globalThis : window);
