// Kernel Hub frontend logic (zero-backend GitHub Pages portal).
((root) => {
  const SOURCES = ["All", "AOSPA", "Evolution X", "PixelOS", "LineageOS", "crDroid", "InfinityX", "Shinkai", "Lunaris", "Bouquet", "Melt", "Custom"];
  const MANAGERS = ["All", "KernelSU-Next", "KernelSU", "SukiSU", "BakaSU", "Menu"];
  const IGNORED_TAGS = new Set(["melt-seed"]);

  const FALLBACK_SOURCES = [
    "aospa-shadedark",
    "crdroid",
    "evolutionx",
    "infinityx",
    "lineage",
    "lunaris",
    "pixelos",
    "shinkai",
  ];

  const FALLBACK_PRESETS = {
    daily: { description: "TCP BBR + F2FS compression + ZSTD + MGLRU", includes: ["bbr", "f2fs_compress", "zstd", "mglru"] },
    gaming: { description: "TCP BBR + NTSYNC + gamepads + LZ4 + uinput/uhid", includes: ["bbr", "ntsync", "gamepads", "lz4", "uinput_uhid"] },
    winlator: { description: "NTSYNC + gamepads + uinput/uhid + LZ4 + tmpfs xattr", includes: ["ntsync", "gamepads", "uinput_uhid", "lz4", "tmpfs_xattr"] },
    container: { description: "Docker/LXC + OverlayFS + tmpfs xattr + eBPF JIT + ZRAM writeback", includes: ["docker_lxc", "overlayfs", "tmpfs_xattr", "bpf_jit", "zram_writeback"] },
    otg_pro: { description: "NTFS3 + exFAT + USB-Serial + USB-Ethernet + HID gadget", includes: ["ntfs3", "exfat", "usb_serial", "usb_eth", "hid_gadget"] },
    bbr: { description: "TCP BBR congestion control", options: { TCP_CONG_BBR: "y" } },
    ntsync: { description: "Windows NT sync driver (/dev/ntsync)", options: { NTSYNC: "y" } },
    mglru: { description: "Multi-Gen LRU memory reclamation", options: { LRU_GEN: "y" } },
    ntfs3: { description: "NTFS3 filesystem", options: { NTFS3_FS: "y" } },
    zstd: { description: "ZSTD ZRAM compressor", options: { ZRAM_DEF_COMP_ZSTD: "y" } },
    lz4: { description: "LZ4 ZRAM compressor", options: { ZRAM_DEF_COMP_LZ4: "y" } },
    wireguard: { description: "In-kernel WireGuard VPN", options: { WIREGUARD: "y" } },
    gamepads: { description: "Xbox/PlayStation/Switch controllers", options: { JOYSTICK_XPAD: "y" } },
    uinput_uhid: { description: "Virtual input & HID (scrcpy/Moonlight)", options: { INPUT_UINPUT: "y", UHID: "y" } },
    usb_eth: { description: "USB-to-Ethernet OTG drivers", options: { USB_NET_CDC_NCM: "y" } },
    docker_lxc: { description: "Container/LXC/Docker essentials", options: { USER_NS: "y" } },
  };

  function fmtMiB(bytes) {
    if (!bytes || bytes <= 0) return "0 MiB";
    return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
  }

  function parseUname(body) {
    if (!body) return "";
    const m = body.match(/\*?\*?Kernel\s+`uname`\*?\*?\s*\|\s*`([^`]+)`/i);
    if (!m) return "";
    const val = m[1].trim();
    return val.toLowerCase() === "n/a" ? "" : val;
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

  function totalDownloads(rel) {
    const assets = (rel && rel.assets) || [];
    return assets.reduce((sum, a) => {
      if (a && /\.(zip|img)$/i.test(a.name || "")) {
        return sum + (Number(a.download_count) || 0);
      }
      return sum;
    }, 0);
  }

  function parseFeatureBadges(rel) {
    const bodyNoDetails = stripMarkers((rel && rel.body) || "").replace(/<details>[\s\S]*?<\/details>/gi, " ");
    const badges = [];
    const seen = new Set();
    const push = (label, kind = "feat") => {
      if (!seen.has(label)) {
        seen.add(label);
        badges.push({ label, kind });
      }
    };

    const uname = parseUname((rel && rel.body) || "");
    const verMatch = uname.match(/^(\d+\.\d+)\./);
    if (verMatch) push(`Linux ${verMatch[1]}`, "accent");

    const ltoMatch = bodyNoDetails.match(/\blto=(thin|full|none)\b/i);
    if (ltoMatch) push(`LTO=${ltoMatch[1].toLowerCase()}`);

    const susfsRow = bodyNoDetails.match(/\|\s*\*?\*?SUSFS\*?\*?\s*\|\s*([^\n|]+)/i);
    if ((susfsRow && !/\b(disabled|none)\b/i.test(susfsRow[1])) || /\bSUSFS=y\b/.test(bodyNoDetails)) {
      push("SUSFS", "accent");
    }

    const extraPatchesRow = bodyNoDetails.match(/\|\s*\*?\*?Extra Patches\*?\*?\s*\|\s*([^\n|]+)/i);
    const extraPatchesVal = extraPatchesRow ? extraPatchesRow[1] : "";
    const extraKconfigRow = bodyNoDetails.match(/\|\s*\*?\*?Extra Kconfig\*?\*?\s*\|\s*([^\n|]+)/i);
    const extraKconfigVal = extraKconfigRow ? extraKconfigRow[1] : "";
    const kconfigContext = `${extraPatchesVal} ${extraKconfigVal}`;

    const nomountRow = bodyNoDetails.match(/\|\s*\*?\*?NoMount\*?\*?\s*\|\s*([^\n|]+)/i);
    if (
      /\bNoMount=y\b/.test(bodyNoDetails) ||
      /\bNoMount\s*\(/i.test(extraPatchesVal) ||
      (nomountRow && !/\b(disabled|none)\b/i.test(nomountRow[1]))
    ) {
      push("NoMount");
    }

    const ntsyncDropped = /dropped:[^)]*\bCONFIG_NTSYNC\b/i.test(kconfigContext);
    const ntsyncDisabled = /\bCONFIG_NTSYNC=n\b/i.test(kconfigContext);
    const ntsyncInKconfig = /\b(?:ntsync|CONFIG_NTSYNC=[ym])\b/i.test(kconfigContext);
    if (/\bNTSYNC=y\b/.test(bodyNoDetails) || (ntsyncInKconfig && !ntsyncDropped && !ntsyncDisabled)) {
      push("NTSYNC", "accent");
    }

    if (/\bDroidspaces\b/i.test(extraPatchesVal) || /\bDroidspaces=y\b/i.test(bodyNoDetails)) {
      push("Droidspaces");
    }
    if (/\bMGLRU=y\b/i.test(bodyNoDetails)) {
      push("MGLRU");
    }
    const assets = (rel && rel.assets) || [];
    if (assets.some((a) => a && /\.img$/i.test(a.name || ""))) {
      push("boot.img");
    }
    return badges;
  }

  function shQuote(val) {
    const s = String(val);
    if (/^[A-Za-z0-9._/@:+-]+$/.test(s)) return s;
    return `'${s.replace(/'/g, "'\\''")}'`;
  }

  function buildGhWorkflowCommand(opts) {
    const wf = opts.workflow || "build-aospa.yml";
    const repo = opts.repo || "tekocheng/kernel-builder";
    const fields = [];
    const add = (k, v) => {
      const s = String(v == null ? "" : v).trim();
      if (s !== "") fields.push([k, s]);
    };

    if (wf === "build-aospa.yml") {
      const mgr = !opts.manager || opts.manager === "none" ? "kernelsu-next" : opts.manager;
      add("device", opts.device || "marble");
      add("manager", mgr);
      add("susfs", opts.susfs || "latest");
      add("nomount", opts.nomount || "none");
      if (opts.droidspaces) add("droidspaces", "true");
      if (opts.extraKconfig) add("extra_kconfig", opts.extraKconfig);
      add("lto", opts.lto || "thin");
      if (opts.kernelName) add("kernel_name", opts.kernelName);
      if (opts.unameHash === false) add("uname_hash", "false");
      if (opts.buildBootImg) add("build_boot_img", "true");
      if (opts.draftRelease) add("draft_release", "true");
    } else if (wf === "build-advanced.yml") {
      add("device", opts.device || "marble");
      add("kernel_source", opts.source || "evolutionx");
      const mgr = !opts.manager || opts.manager === "none" ? "kernelsu-next" : opts.manager;
      add("build_kernelsu", mgr === "kernelsu" ? "true" : "false");
      add("build_kernelsu_next", mgr === "kernelsu-next" ? "true" : "false");
      add("build_sukisu_nova", mgr === "sukisu-nova" ? "true" : "false");
      add("build_bakasu", mgr === "bakasu" ? "true" : "false");
      add("susfs", opts.susfs || "latest");
      add("nomount", opts.nomount || "none");
      if (opts.droidspaces) add("droidspaces", "true");
      if (opts.extraKconfig) add("extra_kconfig", opts.extraKconfig);
      add("lto", opts.lto || "thin");
      add("build_scope", opts.buildScope || "image-only");
      if (opts.kernelName) add("kernel_name", opts.kernelName);
      if (opts.unameHash === false) add("uname_hash", "false");
      if (opts.buildBootImg) add("build_boot_img", "true");
      if (opts.draftRelease) add("draft_release", "true");
    } else if (wf === "build-pzqqt.yml") {
      add("variant", opts.source === "melt" ? "melt" : "bouquet");
      add("susfs", opts.susfs || "latest");
      if (opts.extraKconfig) add("extra_kconfig", opts.extraKconfig);
      if (opts.kernelName) add("kernel_name", opts.kernelName);
      if (opts.unameHash === false) add("uname_hash", "false");
      if (opts.buildBootImg) add("build_boot_img", "true");
      if (opts.draftRelease) add("draft_release", "true");
    } else if (wf === "dry-run.yml") {
      add("device", opts.device || "marble");
      add("kernel_source", opts.source || "all");
      add("manager", opts.manager || "kernelsu-next");
      add("susfs", opts.susfs || "latest");
      add("nomount", opts.nomount || "none");
      if (opts.droidspaces) add("droidspaces", "true");
      if (opts.extraKconfig) add("extra_kconfig", opts.extraKconfig);
      add("lto", opts.lto || "thin");
      if (opts.sendTelegram) add("send_telegram", "true");
    }

    const args = fields.map(([k, v]) => `-f ${shQuote(`${k}=${v}`)}`);
    return `gh workflow run ${wf} -R ${shQuote(repo)}${args.length ? " \\\n  " + args.join(" \\\n  ") : ""}`;
  }

  function formatPresetSummary(entry) {
    if (!entry || typeof entry !== "object") return "";
    const parts = [];
    if (Array.isArray(entry.includes) && entry.includes.length) {
      parts.push("includes: " + entry.includes.join(" + "));
    }
    const opts = Object.entries(entry.options || {}).map(([sym, val]) => `${sym}=${val}`);
    if (opts.length) parts.push(opts.join(" "));
    return parts.join(" · ");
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
    totalDownloads,
    parseFeatureBadges,
    buildGhWorkflowCommand,
    formatPresetSummary,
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
  let activeTab = "releases";
  let catalogLoaded = false;
  let catalogLoading = false;
  let loadedSourcesData = null;
  let loadedPresetsData = FALLBACK_PRESETS;

  function syncUrlState() {
    try {
      const params = new URLSearchParams(window.location.search);
      if (activeTab !== "releases") params.set("tab", activeTab);
      else params.delete("tab");
      if (activeSource !== "All") params.set("source", activeSource);
      else params.delete("source");
      if (activeManager !== "All") params.set("manager", activeManager);
      else params.delete("manager");
      const q = (document.getElementById("search-input").value || "").trim();
      if (q) params.set("q", q);
      else params.delete("q");
      const qs = params.toString();
      const nextUrl = `${window.location.pathname}${qs ? "?" + qs : ""}`;
      window.history.replaceState(null, "", nextUrl);
    } catch {
      // Ignore history API restrictions in sandboxed viewers.
    }
  }

  function initFromUrlParams() {
    const params = new URLSearchParams(window.location.search);
    const src = params.get("source");
    if (src) {
      const found = SOURCES.find((s) => s.toLowerCase() === src.trim().toLowerCase());
      if (found) activeSource = found;
    }
    const mgr = params.get("manager");
    if (mgr) {
      const found = MANAGERS.find((m) => m.toLowerCase() === mgr.trim().toLowerCase());
      if (found) activeManager = found;
    }
    const q = params.get("q");
    if (q) document.getElementById("search-input").value = q;
    const tab = (params.get("tab") || "").trim().toLowerCase();
    if (tab === "composer" || tab === "catalog") activeTab = tab;
  }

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
      const romRels = allReleases.filter((r) => matchSource(classifySourceText(r), rom));
      const rel = romRels[0];
      if (!rel) continue;
      const romDl = romRels.reduce((sum, r) => sum + totalDownloads(r), 0);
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
      const dateStr = (rel.published_at || rel.created_at || "").slice(0, 10);
      dEl.textContent = romDl > 0 ? `${dateStr} · ↓ ${romDl}` : dateStr;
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
        syncUrlState();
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

    const totalDl = filtered.reduce((sum, r) => sum + totalDownloads(r), 0);
    status.textContent =
      `Showing ${filtered.length} of ${allReleases.length} release(s)` +
      (totalDl > 0 ? ` · ${totalDl} total downloads` : "");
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

      const featBadges = parseFeatureBadges(rel);
      if (featBadges.length) {
        const featRow = document.createElement("div");
        featRow.className = "feature-row";
        for (const fb of featBadges) {
          const b = document.createElement("span");
          b.className = fb.kind === "accent" ? "badge badge-accent" : "badge badge-feat";
          b.textContent = fb.label;
          featRow.appendChild(b);
        }
        card.appendChild(featRow);
      }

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

  // ---- Interactive Build Composer ----
  function getExtraTokens() {
    const raw = (document.getElementById("cmp-extra-kconfig").value || "").trim();
    if (!raw) return [];
    return raw.split(/[,\s]+/).map((t) => t.trim()).filter(Boolean);
  }

  function toggleExtraToken(name) {
    const tokens = getExtraTokens();
    const idx = tokens.findIndex((t) => t.toLowerCase() === name.toLowerCase());
    if (idx >= 0) tokens.splice(idx, 1);
    else tokens.push(name);
    document.getElementById("cmp-extra-kconfig").value = tokens.join(", ");
    renderComposerChips();
    updateComposerCommand();
  }

  function populateComposerSources() {
    const wf = document.getElementById("cmp-workflow").value;
    const sel = document.getElementById("cmp-source");
    const prev = sel.value;
    sel.textContent = "";

    let items = [];
    if (wf === "build-pzqqt.yml") {
      items = [
        ["bouquet", "Bouquet (AOSP, modules + DTB)"],
        ["melt", "Melt (HyperOS, modules + DTB / menu)"],
      ];
    } else {
      const keys = loadedSourcesData
        ? Object.keys(loadedSourcesData).filter((k) => k !== "custom").sort()
        : FALLBACK_SOURCES;
      if (wf === "dry-run.yml") {
        items.push(["all", "all (Parallel Compatibility Matrix)"]);
      }
      for (const k of keys) {
        const display = loadedSourcesData && loadedSourcesData[k] ? `${loadedSourcesData[k].display} (${k})` : k;
        items.push([k, display]);
      }
    }
    for (const [val, label] of items) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      sel.appendChild(opt);
    }
    if (items.some(([v]) => v === prev)) sel.value = prev;
  }

  function renderComposerChips() {
    const selected = new Set(getExtraTokens().map((t) => t.toLowerCase()));
    const bundleWrap = document.getElementById("cmp-bundle-chips");
    const presetWrap = document.getElementById("cmp-preset-chips");
    bundleWrap.textContent = "";
    presetWrap.textContent = "";

    for (const [name, entry] of Object.entries(loadedPresetsData || FALLBACK_PRESETS)) {
      const isBundle = Array.isArray(entry.includes) && entry.includes.length > 0;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pill" + (selected.has(name.toLowerCase()) ? " active" : "");
      btn.textContent = name;
      btn.title = entry.description || name;
      btn.addEventListener("click", () => toggleExtraToken(name));
      (isBundle ? bundleWrap : presetWrap).appendChild(btn);
    }
  }

  function updateComposerVisibility() {
    const wf = document.getElementById("cmp-workflow").value;
    const show = (id, vis) => document.getElementById(id).classList.toggle("hidden", !vis);
    show("wrap-source", wf !== "build-aospa.yml");
    show("wrap-manager", wf !== "build-pzqqt.yml");
    show("wrap-nomount", wf !== "build-pzqqt.yml");
    show("wrap-lto", wf !== "build-pzqqt.yml");
    show("wrap-scope", wf === "build-advanced.yml");
    show("wrap-kname", wf !== "dry-run.yml");
    show("wrap-uname-hash", wf !== "dry-run.yml");
    show("wrap-droidspaces", wf !== "build-pzqqt.yml");
    show("wrap-boot-img", wf !== "dry-run.yml");
    show("wrap-draft", wf !== "dry-run.yml");
    show("wrap-send-tg", wf === "dry-run.yml");
    const mgrSel = document.getElementById("cmp-manager");
    const noneOpt = mgrSel.querySelector('option[value="none"]');
    const allowNone = wf === "dry-run.yml";
    if (noneOpt) {
      noneOpt.disabled = !allowNone;
      noneOpt.hidden = !allowNone;
    }
    if (!allowNone && mgrSel.value === "none") {
      mgrSel.value = "kernelsu-next";
    }
    document.getElementById("composer-open-wf").href = `${repoUrl}/actions/workflows/${wf}`;
  }

  function updateComposerCommand() {
    const wf = document.getElementById("cmp-workflow").value;
    const cmd = buildGhWorkflowCommand({
      workflow: wf,
      repo,
      device: "marble",
      source: document.getElementById("cmp-source").value,
      manager: document.getElementById("cmp-manager").value,
      susfs: document.getElementById("cmp-susfs").value,
      nomount: document.getElementById("cmp-nomount").value,
      lto: document.getElementById("cmp-lto").value,
      buildScope: document.getElementById("cmp-scope").value,
      kernelName: document.getElementById("cmp-kname").value.trim(),
      unameHash: document.getElementById("cmp-uname-hash").checked,
      droidspaces: document.getElementById("cmp-droidspaces").checked,
      buildBootImg: document.getElementById("cmp-boot-img").checked,
      draftRelease: document.getElementById("cmp-draft").checked,
      sendTelegram: document.getElementById("cmp-send-tg").checked,
      extraKconfig: document.getElementById("cmp-extra-kconfig").value.trim(),
    });
    document.getElementById("cmp-cmd-out").textContent = cmd;
  }

  function initComposer() {
    populateComposerSources();
    updateComposerVisibility();
    renderComposerChips();
    updateComposerCommand();

    document.getElementById("cmp-workflow").addEventListener("change", () => {
      populateComposerSources();
      updateComposerVisibility();
      updateComposerCommand();
    });
    for (const id of [
      "cmp-source", "cmp-manager", "cmp-susfs", "cmp-nomount", "cmp-lto",
      "cmp-scope", "cmp-kname", "cmp-uname-hash", "cmp-droidspaces",
      "cmp-boot-img", "cmp-draft", "cmp-send-tg",
    ]) {
      document.getElementById(id).addEventListener("change", updateComposerCommand);
      document.getElementById(id).addEventListener("input", updateComposerCommand);
    }
    document.getElementById("cmp-extra-kconfig").addEventListener("input", () => {
      renderComposerChips();
      updateComposerCommand();
    });
    document.getElementById("composer-copy").addEventListener("click", () => {
      copyText(document.getElementById("cmp-cmd-out").textContent, "gh workflow command");
    });
    document.getElementById("composer-reset").addEventListener("click", () => {
      document.getElementById("cmp-workflow").value = "build-aospa.yml";
      document.getElementById("cmp-manager").value = "kernelsu-next";
      document.getElementById("cmp-susfs").value = "latest";
      document.getElementById("cmp-nomount").value = "none";
      document.getElementById("cmp-lto").value = "thin";
      document.getElementById("cmp-scope").value = "image-only";
      document.getElementById("cmp-kname").value = "";
      document.getElementById("cmp-extra-kconfig").value = "";
      document.getElementById("cmp-uname-hash").checked = true;
      document.getElementById("cmp-droidspaces").checked = false;
      document.getElementById("cmp-boot-img").checked = false;
      document.getElementById("cmp-draft").checked = false;
      document.getElementById("cmp-send-tg").checked = false;
      populateComposerSources();
      updateComposerVisibility();
      renderComposerChips();
      updateComposerCommand();
      showToast("Composer reset");
    });
  }

  function renderPresetCard(name, entry) {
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

    const summary = formatPresetSummary(entry);
    if (summary) {
      const opts = document.createElement("div");
      opts.className = "mini-tag";
      opts.textContent = summary;
      c.appendChild(opts);
    }
    return c;
  }

  async function loadCatalog() {
    if (catalogLoaded || catalogLoading) return;
    catalogLoading = true;
    const base = `https://raw.githubusercontent.com/${repo}/HEAD/config`;
    const srcGrid = document.getElementById("sources-grid");
    const bunGrid = document.getElementById("bundles-grid");
    const preGrid = document.getElementById("presets-grid");
    srcGrid.textContent = "Loading kernel trees...";
    bunGrid.textContent = "Loading Kconfig bundles...";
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
      loadedSourcesData = sources;
      loadedPresetsData = presets;
      populateComposerSources();
      renderComposerChips();
      updateComposerCommand();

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

      bunGrid.textContent = "";
      preGrid.textContent = "";
      for (const [name, entry] of Object.entries(presets)) {
        const isBundle = Array.isArray(entry.includes) && entry.includes.length > 0;
        (isBundle ? bunGrid : preGrid).appendChild(renderPresetCard(name, entry));
      }
      catalogLoaded = true;
    } catch {
      srcGrid.textContent = "Could not load config/sources.json from GitHub raw.";
      bunGrid.textContent = "Could not load config/kconfig-presets.json from GitHub raw.";
      preGrid.textContent = "Could not load config/kconfig-presets.json from GitHub raw.";
    } finally {
      catalogLoading = false;
    }
  }

  function switchTab(tab, updateUrl = true) {
    activeTab = tab;
    for (const key of ["releases", "composer", "catalog"]) {
      document.getElementById(`tab-${key}`).classList.toggle("active", tab === key);
      document.getElementById(`panel-${key}`).classList.toggle("hidden", tab !== key);
    }
    if (tab !== "releases") loadCatalog();
    if (updateUrl) syncUrlState();
  }

  document.getElementById("tab-releases").addEventListener("click", () => switchTab("releases"));
  document.getElementById("tab-composer").addEventListener("click", () => switchTab("composer"));
  document.getElementById("tab-catalog").addEventListener("click", () => switchTab("catalog"));

  document.getElementById("share-filter-btn").addEventListener("click", () => {
    syncUrlState();
    copyText(window.location.href, "filtered hub link");
  });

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

  document.getElementById("search-input").addEventListener("input", () => {
    syncUrlState();
    renderReleases();
  });

  initFromUrlParams();
  initComposer();
  renderFilters();
  switchTab(activeTab, false);
  loadReleases();
})(typeof globalThis !== "undefined" ? globalThis : window);
