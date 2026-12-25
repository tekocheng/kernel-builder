// KerneLab frontend logic (zero-backend GitHub Pages portal).
((root) => {
  const SOURCES = ["All", "AOSPA", "AOSPA LKM", "Bianca Project", "Evolution X", "PixelOS", "LineageOS", "crDroid", "InfinityX", "Lunaris", "Bouquet", "Melt", "Custom"];
  const MANAGERS = ["All", "KernelSU-Next", "KernelSU", "SukiSU", "BakaSU", "BreKSU", "Menu"];
  const IGNORED_TAGS = new Set(["melt-seed", "telegram-channel-state", "telegram-news-state"]);

  const FALLBACK_DEVICES = ["marble"];

  const FALLBACK_SOURCES = [
    "aospa-shadedark",
    "bianca",
    "crdroid",
    "evolutionx",
    "infinityx",
    "lineage",
    "lunaris",
    "pixelos",
  ];

  const FALLBACK_PRESETS = {
    daily: { description: "TCP BBR + F2FS compression + ZSTD + MGLRU", includes: ["bbr", "f2fs_compress", "zstd", "mglru"] },
    gaming: { description: "TCP BBR + NTSYNC + gamepads + LZ4 + uinput/uhid", includes: ["bbr", "ntsync", "gamepads", "lz4", "uinput_uhid"] },
    winlator: { description: "NTSYNC + gamepads + uinput/uhid + LZ4 + tmpfs xattr", includes: ["ntsync", "gamepads", "uinput_uhid", "lz4", "tmpfs_xattr"] },
    container: { description: "Docker/LXC + OverlayFS + tmpfs xattr + eBPF JIT + ZRAM writeback", includes: ["docker_lxc", "overlayfs", "tmpfs_xattr", "bpf_jit", "zram_writeback"] },
    otg_pro: { description: "NTFS3 + exFAT + USB-Serial + USB-Ethernet + HID gadget", includes: ["ntfs3", "exfat", "usb_serial", "usb_eth", "hid_gadget"] },
    bbr: { description: "TCP BBR congestion control", options: { TCP_CONG_BBR: "y" } },
    westwood: { description: "TCP Westwood+ congestion control", options: { TCP_CONG_WESTWOOD: "y" } },
    ntsync: { description: "Windows NT sync driver (/dev/ntsync)", options: { NTSYNC: "y" } },
    mglru: { description: "Multi-Gen LRU memory reclamation", options: { LRU_GEN: "y" } },
    ntfs3: { description: "NTFS3 filesystem", options: { NTFS3_FS: "y" } },
    erofs: { description: "EROFS compressed read-only filesystem", options: { EROFS_FS: "y", EROFS_FS_ZIP: "y" } },
    zstd: { description: "ZSTD ZRAM compressor", options: { ZRAM_DEF_COMP_ZSTD: "y" } },
    lz4: { description: "LZ4 ZRAM compressor", options: { ZRAM_DEF_COMP_LZ4: "y" } },
    wireguard: { description: "In-kernel WireGuard VPN", options: { WIREGUARD: "y" } },
    ttl_hl: { description: "Netfilter IPv4 TTL and IPv6 Hop Limit", options: { IP_NF_TARGET_TTL: "y", IP6_NF_TARGET_HL: "y" } },
    gamepads: { description: "Xbox/PlayStation/Switch controllers", options: { JOYSTICK_XPAD: "y" } },
    uinput_uhid: { description: "Virtual input & HID (scrcpy/Moonlight)", options: { INPUT_UINPUT: "y", UHID: "y" } },
    usb_eth: { description: "USB-to-Ethernet OTG drivers", options: { USB_NET_CDC_NCM: "y" } },
    cifs_smb: { description: "SMB/CIFS network share filesystem", options: { CIFS: "y" } },
    docker_lxc: { description: "Container/LXC/Docker essentials", options: { USER_NS: "y" } },
  };


  const isNodeEnv = typeof require === "function" && typeof module !== "undefined" && !!module.exports;
  const HUB_ASSET_VERSION = "20261218a";
  const HUB_MODULE_FILES = [
    ["tools", "js/tools_directory.js"],
    ["metrics", "js/metrics.js"],
    ["wizard", "js/wizard_compare.js"],
    ["composer", "js/composer_catalog.js"],
  ];
  const currentScriptSrc =
    !isNodeEnv && typeof document !== "undefined" && document.currentScript && document.currentScript.src
      ? String(document.currentScript.src)
      : "";
  const resolvedAssetVersion = (() => {
    if (currentScriptSrc && typeof URL === "function") {
      try {
        const base = typeof location !== "undefined" && location.href ? String(location.href) : undefined;
        const parsed = base ? new URL(currentScriptSrc, base) : new URL(currentScriptSrc);
        const v = (parsed.searchParams.get("v") || "").trim();
        if (v) return v;
      } catch {
        // Fallback to HUB_ASSET_VERSION.
      }
    }
    return HUB_ASSET_VERSION;
  })();
  let hubModulesLoading = false;
  let toolsMod = {};
  let metricsMod = {};
  let wizardMod = {};
  let composerMod = {};

  function noop() {}

  function makeFallbackControllerFactory(targetIds, methods) {
    return () => {
      const api = {};
      const showNotice = () => {
        if (typeof document === "undefined") return;
        for (const id of targetIds) {
          const el = document.getElementById(id);
          if (el) {
            el.textContent = hubModulesLoading
              ? "Loading section..."
              : "This section could not load (stale cache or network error). Hard-refresh the page.";
          }
        }
      };
      for (const m of methods) {
        api[m] = m.startsWith("render") || m.startsWith("load") ? showNotice : noop;
      }
      return api;
    };
  }

  function fmtMiB(bytes) {
    if (!bytes || bytes <= 0) return "0 MiB";
    return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
  }

  function parseUname(body) {
    if (!body) return "";
    const m =
      body.match(/\*?\*?Kernel\s+`uname`\*?\*?\s*\|\s*`([^`]+)`/i) ||
      body.match(/^\s*-\s*\*?\*?Vermagic:?\*?\*?\s*`([^`]+)`/im);
    if (!m) return "";
    const val = m[1].trim();
    return val.toLowerCase() === "n/a" ? "" : val;
  }

  function parseShaMap(body) {
    const map = {};
    if (!body) return map;
    const sections = body.split(/^###\s+`/m).slice(1);
    for (const sec of sections) {
      const nameMatch = sec.match(/^([^`]+)`/);
      if (nameMatch) {
        const zipRow = sec.match(/\|\s*\*?\*?ZIP\s*(?:&|and)\s*SHA-256\*?\*?\s*\|\s*[^\n]*?`([0-9a-f]{64})`/i);
        const fallbackSha = sec.match(/\b([0-9a-f]{64})\b/i);
        const shaVal = zipRow ? zipRow[1] : (!/Fastboot\s+`boot\.img`/i.test(sec) && fallbackSha ? fallbackSha[1] : "");
        if (shaVal) map[nameMatch[1]] = shaVal.toLowerCase();
      }
      const bootRegex = /`([^`\s]+\.img)`[^\n]*?`([0-9a-f]{64})`/gi;
      let bm;
      while ((bm = bootRegex.exec(sec)) !== null) {
        map[bm[1]] = bm[2].toLowerCase();
      }
    }
    // Parse sha256sum lines (`<64-hex>  <filename>`) used in AOSPA LKM release notes.
    const shaSumRegex = /^[ \t]*([0-9a-f]{64})[ \t]+\*?([^\s`]+)[ \t]*$/gim;
    let sm;
    while ((sm = shaSumRegex.exec(body)) !== null) {
      if (!map[sm[2]]) map[sm[2]] = sm[1].toLowerCase();
    }
    // Also parse fallback `### Artifacts` bullet lists (`- `file.zip` ... `64-hex``).
    const bulletRegex = /`([^`\s]+\.(?:zip|img))`[^\n]*?`([0-9a-f]{64})`/gi;
    let m;
    while ((m = bulletRegex.exec(body)) !== null) {
      if (!map[m[1]]) map[m[1]] = m[2].toLowerCase();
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
    if (source === "AOSPA LKM") {
      return haystack.includes("aospa-lkm") || haystack.includes("kernelsu.ko") || haystack.includes("nomount.ko") || /\blkm\b/.test(haystack);
    }
    if (source === "AOSPA") {
      if (haystack.includes("bianca") || haystack.includes("aospa-lkm") || haystack.includes("kernelsu.ko") || haystack.includes("nomount.ko") || /\blkm\b/.test(haystack)) {
        return false;
      }
      return haystack.includes("aospa") || haystack.includes("calcite");
    }
    const map = {
      "Bianca Project": ["bianca", "bianca project", "bianca-project"],
      "Evolution X": ["evolutionx", "evolution x", "evox"],
      "PixelOS": ["pixelos", "pixel os"],
      "LineageOS": ["lineage"],
      "crDroid": ["crdroid"],
      "InfinityX": ["infinityx"],
      "Lunaris": ["lunaris"],
      "Bouquet": ["bouquet"],
      "Melt": ["melt", "glow"],
      "Custom": ["custom"],
    };
    return (map[source] || [source.toLowerCase()]).some((tok) => haystack.includes(tok));
  }

  function matchManager(haystack, mgr) {
    if (mgr === "All") return true;
    const h = String(haystack || "").toLowerCase();
    if (mgr === "KernelSU-Next") return h.includes("kernelsu-next") || h.includes("ksunext");
    if (mgr === "KernelSU") {
      const cleaned = h.replace(/\bkernelsu-lkm-/g, "lkm-").replace(/\bkernelsu\.ko\b/g, "lkm.ko");
      return /\bkernelsu\b(?!-next)/.test(cleaned);
    }
    if (mgr === "SukiSU") return h.includes("sukisu");
    if (mgr === "BakaSU") return h.includes("bakasu");
    if (mgr === "BreKSU") return haystack.includes("breksu") || haystack.includes("bre");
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
      add("build_kernelsu", mgr === "kernelsu" ? "true" : "false");
      add("build_kernelsu_next", mgr === "kernelsu-next" ? "true" : "false");
      add("build_sukisu_nova", mgr === "sukisu-nova" ? "true" : "false");
      add("build_bakasu", mgr === "bakasu" ? "true" : "false");
      add("build_breksu", mgr === "breksu" ? "true" : "false");
      add("susfs", opts.susfs || "latest");
      add("nomount", opts.nomount || "none");
      if (opts.droidspaces) add("droidspaces", "true");
      if (opts.extraKconfig) add("extra_kconfig", opts.extraKconfig);
      add("lto", opts.lto || "thin");
      add("build_scope", opts.buildScope || "image-only");
      if (opts.kernelName) add("kernel_name", opts.kernelName);
      if (opts.unameHash === false) add("uname_hash", "false");
      if (opts.buildBootImg) add("build_boot_img", "true");
      if (opts.postBootTweaks) add("post_boot_tweaks", "true");
      if (opts.draftRelease) add("draft_release", "true");
    } else if (wf === "build-aosp.yml") {
      add("device", opts.device || "marble");
      const src = !opts.source || opts.source === "aospa-shadedark" ? "evolutionx" : opts.source;
      add("kernel_source", src);
      const mgr = !opts.manager || opts.manager === "none" ? "kernelsu-next" : opts.manager;
      add("build_kernelsu", mgr === "kernelsu" ? "true" : "false");
      add("build_kernelsu_next", mgr === "kernelsu-next" ? "true" : "false");
      add("build_sukisu_nova", mgr === "sukisu-nova" ? "true" : "false");
      add("build_bakasu", mgr === "bakasu" ? "true" : "false");
      add("build_breksu", mgr === "breksu" ? "true" : "false");
      add("susfs", opts.susfs || "latest");
      add("nomount", opts.nomount || "none");
      if (opts.droidspaces) add("droidspaces", "true");
      if (opts.extraKconfig) add("extra_kconfig", opts.extraKconfig);
      add("lto", opts.lto || "thin");
      add("build_scope", opts.buildScope || "image-only");
      if (opts.kernelName) add("kernel_name", opts.kernelName);
      if (opts.unameHash === false) add("uname_hash", "false");
      if (opts.buildBootImg) add("build_boot_img", "true");
      if (opts.postBootTweaks) add("post_boot_tweaks", "true");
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
    } else if (wf === "preflight.yml") {
      add("device", opts.device || "marble");
      add("kernel_source", opts.source || "evolutionx");
      add("susfs", opts.susfs || "latest");
      if (opts.extraKconfig) add("extra_kconfig", opts.extraKconfig);
      add("notify_telegram", opts.sendTelegram === false ? "false" : "true");
    }

    const args = fields.map(([k, v]) => `-f ${shQuote(`${k}=${v}`)}`);
    return `gh workflow run ${wf} -R ${shQuote(repo)}${args.length ? " \\\n  " + args.join(" \\\n  ") : ""}`;
  }


  let FALLBACK_DIRECTORY_TOOLS = [];
  let selectDirectoryFeeds = () => [];
  let pickToolDownloadAsset = () => null;
  let formatToolDirectoryCardData = () => null;
  let createToolsDirectoryController = makeFallbackControllerFactory(["tools-status", "tools-grid"], ["renderToolsDirectoryCards", "loadToolsDirectory"]);

  let parseDurationText = () => null;
  let fmtDuration = () => "";
  let parseAuditMarker = () => null;
  let parseVerifiedStamp = () => null;
  let SOURCE_KEY_TO_LABEL = {};
  let detectReleaseSourceLabel = () => "";
  let parseBuildMetrics = () => null;
  let parseKmiInfo = () => null;
  let computeChartPoints = () => [];
  let createStatsController = makeFallbackControllerFactory(["stats-kpis", "stats-charts"], ["renderBuildStats"]);

  let parseWizardUname = () => null;
  let formatKmiStatusLabel = () => "N/A";
  let pickPrimaryAsset = () => null;
  let detectInstallMethod = () => "";
  let recommendWizardRelease = () => null;
  let formatSignedDelta = () => "";
  let buildReleaseComparison = () => null;
  let createWizardCompareController = makeFallbackControllerFactory(
    ["wiz-result", "compare-result"],
    ["openCompareWithRelease", "renderWizard", "initWizard", "populateCompareSelectors", "renderCompare", "initCompare"]
  );

  let formatPresetSummary = () => "";
  let createComposerCatalogController = makeFallbackControllerFactory(["cmp-cmd-out", "sources-grid"], ["initComposer", "loadCatalog"]);

  function syncHubModules() {
    const kbMods = root.KBHubModules || {};
    toolsMod = (isNodeEnv ? require("./js/tools_directory.js") : kbMods.tools) || {};
    metricsMod = (isNodeEnv ? require("./js/metrics.js") : kbMods.metrics) || {};
    wizardMod = (isNodeEnv ? require("./js/wizard_compare.js") : kbMods.wizard) || {};
    composerMod = (isNodeEnv ? require("./js/composer_catalog.js") : kbMods.composer) || {};

    ({
      FALLBACK_DIRECTORY_TOOLS = [],
      selectDirectoryFeeds = () => [],
      pickToolDownloadAsset = () => null,
      formatToolDirectoryCardData = () => null,
      createToolsDirectoryController = makeFallbackControllerFactory(["tools-status", "tools-grid"], ["renderToolsDirectoryCards", "loadToolsDirectory"]),
    } = toolsMod);

    ({
      parseDurationText = () => null,
      fmtDuration = () => "",
      parseAuditMarker = () => null,
      parseVerifiedStamp = () => null,
      SOURCE_KEY_TO_LABEL = {},
      detectReleaseSourceLabel = () => "",
      parseBuildMetrics = () => null,
      parseKmiInfo = () => null,
      computeChartPoints = () => [],
      createStatsController = makeFallbackControllerFactory(["stats-kpis", "stats-charts"], ["renderBuildStats"]),
    } = metricsMod);

    ({
      parseWizardUname = () => null,
      formatKmiStatusLabel = () => "N/A",
      pickPrimaryAsset = () => null,
      detectInstallMethod = () => "",
      recommendWizardRelease = () => null,
      formatSignedDelta = () => "",
      buildReleaseComparison = () => null,
      createWizardCompareController = makeFallbackControllerFactory(
        ["wiz-result", "compare-result"],
        ["openCompareWithRelease", "renderWizard", "initWizard", "populateCompareSelectors", "renderCompare", "initCompare"]
      ),
    } = wizardMod);

    ({
      formatPresetSummary = () => "",
      createComposerCatalogController = makeFallbackControllerFactory(["cmp-cmd-out", "sources-grid"], ["initComposer", "loadCatalog"]),
    } = composerMod);

    if (typeof toolsMod.initToolsCore === "function") toolsMod.initToolsCore({ fmtMiB });
    if (typeof metricsMod.initMetricsCore === "function") metricsMod.initMetricsCore({ SOURCES, classifySourceText, matchSource, stripMarkers });
    if (typeof wizardMod.initWizardCore === "function") {
      wizardMod.initWizardCore({
        fmtMiB,
        shQuote,
        parseUname,
        parseShaMap,
        classifyText,
        classifySourceText,
        matchSource,
        matchManager,
        totalDownloads,
        parseFeatureBadges,
        detectReleaseSourceLabel,
        fmtDuration,
        parseAuditMarker,
        parseBuildMetrics,
        parseKmiInfo,
        parseVerifiedStamp,
      });
    }
  }

  syncHubModules();

  const helpers = {
    SOURCES,
    MANAGERS,
    IGNORED_TAGS,
    fmtMiB,
    fmtDuration,
    parseDurationText,
    parseAuditMarker,
    parseVerifiedStamp,
    parseKmiInfo,
    parseBuildMetrics,
    computeChartPoints,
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
    parseWizardUname,
    formatKmiStatusLabel,
    pickPrimaryAsset,
    detectInstallMethod,
    recommendWizardRelease,
    formatSignedDelta,
    buildReleaseComparison,
    FALLBACK_DIRECTORY_TOOLS,
    selectDirectoryFeeds,
    pickToolDownloadAsset,
    formatToolDirectoryCardData,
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
  document.getElementById("hub-title").textContent =
    repo === "tekocheng/kernel-builder" ? "KerneLab" : `${repo.split("/")[1]} Hub`;

  function matchReleaseSource(rel, source) {
    if (source === "All") return true;
    const marker = parseAuditMarker((rel && rel.body) || "");
    const srcKey = marker && typeof marker.source === "string" ? marker.source.trim().toLowerCase() : "";
    if (srcKey && SOURCE_KEY_TO_LABEL[srcKey]) {
      return SOURCE_KEY_TO_LABEL[srcKey] === source;
    }
    return matchSource(classifySourceText(rel || {}), source);
  }

  document.getElementById("theme-toggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const isLight =
      cur === "light" ||
      (!cur && typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: light)").matches);
    document.documentElement.setAttribute("data-theme", isLight ? "dark" : "light");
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
  let releasesLoaded = false;
  let releasesError = "";
  let activeSource = "All";
  let activeManager = "All";
  let activeTab = "releases";
  let compareTagA = "";
  let compareTagB = "";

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
      if (activeTab === "compare" && compareTagA) params.set("compareA", compareTagA);
      else params.delete("compareA");
      if (activeTab === "compare" && compareTagB) params.set("compareB", compareTagB);
      else params.delete("compareB");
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
    const cmpA = (params.get("compareA") || "").trim();
    const cmpB = (params.get("compareB") || "").trim();
    if (cmpA) compareTagA = cmpA;
    if (cmpB) compareTagB = cmpB;
    const tab = (params.get("tab") || "").trim().toLowerCase();
    if (tab === "wizard" || tab === "compare" || tab === "stats" || tab === "composer" || tab === "catalog" || tab === "tools") {
      activeTab = tab;
    }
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



  const getConfigBaseUrl = () => `https://raw.githubusercontent.com/${repo}/HEAD/config`;

  const boundRealModules = { tools: false, metrics: false, wizard: false, composer: false };
  let renderToolsDirectoryCards = noop;
  let loadToolsDirectory = noop;
  let renderBuildStats = noop;
  let openCompareWithRelease = noop;
  let renderWizard = noop;
  let initWizard = noop;
  let populateCompareSelectors = noop;
  let renderCompare = noop;
  let initCompare = noop;
  let initComposer = noop;
  let loadCatalog = noop;

  function bindHubControllers(isRebind = false) {
    const hasTools = typeof toolsMod.createToolsDirectoryController === "function";
    if (!isRebind || (!boundRealModules.tools && hasTools)) {
      ({ renderToolsDirectoryCards, loadToolsDirectory } = createToolsDirectoryController({
        getRepo: () => repo,
        createLink,
        createButton,
        openQrModal,
      }));
      boundRealModules.tools = hasTools;
    }

    const hasMetrics = typeof metricsMod.createStatsController === "function";
    if (!isRebind || (!boundRealModules.metrics && hasMetrics)) {
      ({ renderBuildStats } = createStatsController({
        getReleases: () => allReleases,
        getReleasesLoaded: () => releasesLoaded,
        getReleasesError: () => releasesError,
        getSources: () => SOURCES,
        buildPills,
      }));
      boundRealModules.metrics = hasMetrics;
    }

    const hasWizard = typeof wizardMod.createWizardCompareController === "function";
    const newlyBoundWizard = isRebind && !boundRealModules.wizard && hasWizard;
    if (!isRebind || newlyBoundWizard) {
      ({
        openCompareWithRelease,
        renderWizard,
        initWizard,
        populateCompareSelectors,
        renderCompare,
        initCompare,
      } = createWizardCompareController({
        getReleases: () => allReleases,
        getReleasesLoaded: () => releasesLoaded,
        getReleasesError: () => releasesError,
        getCompareTagA: () => compareTagA,
        setCompareTagA: (v) => { compareTagA = v; },
        getCompareTagB: () => compareTagB,
        setCompareTagB: (v) => { compareTagB = v; },
        getFallbackDevices: () => FALLBACK_DEVICES,
        createLink,
        createButton,
        openQrModal,
        copyText,
        showToast,
        switchTab: (tab, updateUrl) => switchTab(tab, updateUrl),
        syncUrlState,
      }));
      boundRealModules.wizard = hasWizard;
      if (newlyBoundWizard) {
        initWizard();
        initCompare();
      }
    }

    const hasComposer = typeof composerMod.createComposerCatalogController === "function";
    const newlyBoundComposer = isRebind && !boundRealModules.composer && hasComposer;
    if (!isRebind || newlyBoundComposer) {
      ({ initComposer, loadCatalog } = createComposerCatalogController({
        getRepo: () => repo,
        getRepoUrl: () => repoUrl,
        getConfigBaseUrl,
        getFallbackDevices: () => FALLBACK_DEVICES,
        getFallbackSources: () => FALLBACK_SOURCES,
        getFallbackPresets: () => FALLBACK_PRESETS,
        buildGhWorkflowCommand,
        createButton,
        copyText,
        showToast,
      }));
      boundRealModules.composer = hasComposer;
      if (newlyBoundComposer) {
        initComposer();
      }
    }
  }

  function resolveModuleUrl(relPath) {
    const versioned = `${relPath}?v=${encodeURIComponent(resolvedAssetVersion)}`;
    try {
      const base = currentScriptSrc || (typeof location !== "undefined" && location.href ? String(location.href) : "");
      if (base && typeof URL === "function") {
        return new URL(versioned, base).href;
      }
    } catch {
      // Fallback to relative path.
    }
    return versioned;
  }

  function autoloadMissingModules() {
    if (typeof document === "undefined" || !document.head || typeof document.head.appendChild !== "function") {
      return;
    }
    const kbMods = root.KBHubModules || {};
    const missing = HUB_MODULE_FILES.filter(([key]) => !kbMods[key]);
    if (!missing.length) return;

    hubModulesLoading = true;
    let remaining = missing.length;
    const onDone = () => {
      remaining -= 1;
      if (remaining > 0) return;
      hubModulesLoading = false;
      syncHubModules();
      bindHubControllers(true);
      if (releasesLoaded) {
        renderLatestStrip();
        renderReleases();
      }
      renderBuildStats();
      populateCompareSelectors();
      renderWizard();
      renderCompare();
      if (activeTab === "composer" || activeTab === "catalog") {
        loadCatalog();
      } else if (activeTab === "tools") {
        loadToolsDirectory();
      }
    };

    for (const [key, relPath] of missing) {
      const script = document.createElement("script");
      script.src = resolveModuleUrl(relPath);
      script.async = false;
      script.setAttribute("data-kb-autoload", key);
      script.onload = onDone;
      script.onerror = onDone;
      document.head.appendChild(script);
    }
  }

  bindHubControllers(false);

  function renderLatestStrip() {
    const sec = document.getElementById("latest-section");
    const strip = document.getElementById("latest-strip");
    strip.textContent = "";
    const romList = SOURCES.filter((s) => s !== "All" && s !== "Custom");
    const cards = [];

    for (const rom of romList) {
      const romRels = allReleases.filter((r) => matchReleaseSource(r, rom));
      const rel = romRels[0];
      if (!rel) continue;
      const romDl = romRels.reduce((sum, r) => sum + totalDownloads(r), 0);
      const isRestoreZip = (name) => /^restore-boot-/i.test(name || "");
      const isNoMountZip = (name) => /^NoMount-/i.test(name || "");
      const isKsuLkmZip = (name) => /^kernelsu-lkm-/i.test(name || "");
      const nonRestoreZips = (rel.assets || []).filter((a) => a && a.name && a.name.endsWith(".zip") && !isRestoreZip(a.name));
      const hasKsuLkm = nonRestoreZips.some((a) => isKsuLkmZip(a.name));
      const zip =
        (hasKsuLkm ? nonRestoreZips.find((a) => !isNoMountZip(a.name)) : nonRestoreZips[0]) ||
        nonRestoreZips[0] ||
        (rel.assets || []).find((a) => a && a.name && a.name.endsWith(".zip"));
      const ota = (rel.assets || []).find((a) => a.name === "ota.json");
      const card = document.createElement("div");
      card.className = "mini-card";

      const head = document.createElement("div");
      head.className = "mini-card-head";
      const leftHead = document.createElement("span");
      leftHead.className = "status-actions";
      const rEl = document.createElement("span");
      rEl.className = "mini-rom";
      rEl.textContent = rom;
      leftHead.appendChild(rEl);
      const miniVerified = parseVerifiedStamp(rel.body);
      if (miniVerified) {
        const vEl = document.createElement("span");
        vEl.className = "badge badge-verified";
        vEl.textContent = "Verified";
        vEl.title = miniVerified.note || "Tested on device";
        leftHead.appendChild(vEl);
      }
      const dEl = document.createElement("span");
      dEl.className = "mini-date";
      const dateStr = (rel.published_at || rel.created_at || "").slice(0, 10);
      dEl.textContent = romDl > 0 ? `${dateStr} · ↓ ${romDl}` : dateStr;
      head.appendChild(leftHead);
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

  function buildPills(containerId, label, items, getActive, onSelect, afterSelect) {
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
        if (typeof afterSelect === "function") {
          afterSelect();
        } else {
          syncUrlState();
          renderFilters();
          renderReleases();
        }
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
      if (!matchReleaseSource(rel, activeSource)) return false;
      const srcHay = classifySourceText(rel);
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
      const verified = parseVerifiedStamp(rel.body);
      if (verified) {
        const vb = document.createElement("span");
        vb.className = "badge badge-verified";
        vb.textContent = "Verified";
        vb.title =
          `Tested on ${verified.device || "device"}` +
          (verified.date ? ` (${verified.date})` : "") +
          (verified.note ? `: ${verified.note}` : "");
        meta.appendChild(vb);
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
      if (allReleases.length >= 2) {
        topActions.appendChild(createButton("Compare", () => openCompareWithRelease(rel)));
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

      if (verified && (verified.note || verified.device || verified.date)) {
        const vNote = document.createElement("div");
        vNote.className = "verified-note";
        vNote.textContent =
          `Tested on ${verified.device || "device"}` +
          (verified.date ? ` (${verified.date})` : "") +
          (verified.note ? ` — ${verified.note}` : "");
        card.appendChild(vNote);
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
          const isRestore = /^restore-boot-/i.test(asset.name || "");
          const isPrimaryZip = asset.name.endsWith(".zip") && !isRestore;
          actions.appendChild(createLink(isRestore ? "Restore ZIP" : "Download", asset.browser_download_url, isPrimaryZip));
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
              copyText(`gh attestation verify ${shQuote(asset.name)} -R ${shQuote(repo)}`, "SLSA verify command")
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

  // ---- Pure-SVG Build Stats Dashboard (XSS-safe DOM/SVG nodes only) ----

  function switchTab(tab, updateUrl = true) {
    activeTab = tab;
    for (const key of ["releases", "wizard", "compare", "stats", "composer", "catalog", "tools"]) {
      const btn = document.getElementById(`tab-${key}`);
      const panel = document.getElementById(`panel-${key}`);
      if (btn) btn.classList.toggle("active", tab === key);
      if (panel) panel.classList.toggle("hidden", tab !== key);
    }
    if (tab === "composer" || tab === "catalog") loadCatalog();
    if (tab === "tools") loadToolsDirectory(false);
    if (tab === "stats") renderBuildStats();
    if (tab === "wizard") renderWizard();
    if (tab === "compare") {
      populateCompareSelectors();
      renderCompare();
    }
    if (updateUrl) syncUrlState();
  }

  document.getElementById("tab-releases").addEventListener("click", () => switchTab("releases"));
  document.getElementById("tab-wizard").addEventListener("click", () => switchTab("wizard"));
  document.getElementById("tab-compare").addEventListener("click", () => switchTab("compare"));
  document.getElementById("tab-stats").addEventListener("click", () => switchTab("stats"));
  document.getElementById("tab-composer").addEventListener("click", () => switchTab("composer"));
  document.getElementById("tab-catalog").addEventListener("click", () => switchTab("catalog"));
  document.getElementById("tab-tools").addEventListener("click", () => switchTab("tools"));
  document.getElementById("tools-refresh-btn").addEventListener("click", () => loadToolsDirectory(true));

  document.getElementById("share-filter-btn").addEventListener("click", () => {
    syncUrlState();
    copyText(window.location.href, "filtered hub link");
  });

  async function loadReleases() {
    const status = document.getElementById("status-text");
    try {
      const resp = await fetch(`https://api.github.com/repos/${repo}/releases?per_page=100`, {
        headers: { Accept: "application/vnd.github+json" },
      });
      if (!resp.ok) throw new Error(`GitHub API returned HTTP ${resp.status}`);
      const data = await resp.json();
      allReleases = (Array.isArray(data) ? data : []).filter(
        (rel) => !rel.draft && !IGNORED_TAGS.has(String(rel.tag_name || "").toLowerCase())
      );
      releasesLoaded = true;
      releasesError = "";
      renderLatestStrip();
      renderReleases();
      renderBuildStats();
      populateCompareSelectors();
      renderWizard();
      renderCompare();
    } catch (err) {
      releasesLoaded = false;
      releasesError = err && err.message ? err.message : "network error";
      status.textContent = `Could not load releases (${releasesError}).`;
      const grid = document.getElementById("releases-grid");
      grid.textContent = "";
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "GitHub API rate limit or network error. Use the 'All Releases' button above to browse directly on GitHub.";
      grid.appendChild(empty);
      renderBuildStats();
      renderWizard();
      renderCompare();
    }
  }

  document.getElementById("search-input").addEventListener("input", () => {
    syncUrlState();
    renderReleases();
  });

  function initPwaSupport() {
    if (typeof navigator !== "undefined" && navigator.serviceWorker && typeof navigator.serviceWorker.register === "function") {
      try {
        navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).catch(() => {});
      } catch {
        // Ignore in sandboxed or file:// contexts.
      }
    }
    if (typeof window === "undefined" || typeof window.addEventListener !== "function") return;
    let deferredPrompt = null;
    const installBtn = document.getElementById("pwa-install-btn");
    window.addEventListener("beforeinstallprompt", (ev) => {
      ev.preventDefault();
      deferredPrompt = ev;
      if (installBtn) installBtn.classList.remove("hidden");
    });
    window.addEventListener("appinstalled", () => {
      deferredPrompt = null;
      if (installBtn) installBtn.classList.add("hidden");
      showToast("KerneLab PWA installed");
    });
    if (installBtn) {
      installBtn.addEventListener("click", async () => {
        if (!deferredPrompt) return;
        try {
          deferredPrompt.prompt();
          await deferredPrompt.userChoice;
        } catch {
          // Ignore prompt dismissal errors.
        }
        deferredPrompt = null;
        installBtn.classList.add("hidden");
      });
    }
  }

  autoloadMissingModules();
  initPwaSupport();
  initFromUrlParams();
  initComposer();
  initWizard();
  initCompare();
  renderFilters();
  switchTab(activeTab, false);
  loadReleases();
})(typeof globalThis !== "undefined" ? globalThis : window);
