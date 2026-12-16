// Kernel Hub frontend logic (zero-backend GitHub Pages portal).
((root) => {
  const SOURCES = ["All", "AOSPA", "AOSPA LKM", "Evolution X", "PixelOS", "LineageOS", "crDroid", "InfinityX", "Lunaris", "Bouquet", "Melt", "Custom"];
  const MANAGERS = ["All", "KernelSU-Next", "KernelSU", "SukiSU", "BakaSU", "Menu"];
  const IGNORED_TAGS = new Set(["melt-seed", "telegram-channel-state", "telegram-news-state"]);

  const FALLBACK_DEVICES = ["marble"];

  const FALLBACK_SOURCES = [
    "aospa-shadedark",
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

  const FALLBACK_DIRECTORY_TOOLS = [
    { id: "llvm", title: "LLVM Update", repo: "llvm/llvm-project", directory: true, extra_links: [{ label: "Slim LLVM toolchains", url: "https://mirrors.edge.kernel.org/pub/tools/llvm/files/" }] },
    { id: "kernelsu", title: "KernelSU Update", repo: "tiann/KernelSU", directory: true, highlight_apk: true },
    { id: "kernelsu-next", title: "KernelSU-Next Update", repo: "KernelSU-Next/KernelSU-Next", directory: true, highlight_apk: true },
    { id: "sukisu-nova", title: "SukiSU Nova Update", repo: "SukiSU-Nova/SukiSU-Nova", directory: true, highlight_apk: true, apk_regex: "(?i)(arm64-v8a|universal).*\\.apk$" },
    { id: "bakasu", title: "BakaSU Update", repo: "Baka-SU/BakaSU", directory: true, include_prerelease: true, highlight_apk: true, apk_regex: "(?i)(arm64-v8a|universal).*\\.apk$" },
    { id: "nomount", title: "NoMount Update", repo: "maxsteeel/nomount", directory: true },
    { id: "droidspaces", title: "Droidspaces Update", repo: "ravindu644/Droidspaces-OSS", directory: true, highlight_apk: true, apk_regex: "(?i)universal.*\\.apk$" },
    { id: "rezygisk", title: "ReZygisk Update", repo: "PerformanC/ReZygisk", directory: true },
    { id: "playintegrityfork", title: "PlayIntegrityFork Update", repo: "osm0sis/PlayIntegrityFork", directory: true },
    { id: "magisk", title: "Magisk Update", repo: "topjohnwu/Magisk", directory: true, highlight_apk: true, apk_regex: "(?i)^Magisk-v.*\\.apk$" },
    { id: "apatch", title: "APatch Update", repo: "bmax121/APatch", directory: true, highlight_apk: true, apk_regex: "(?i)release.*\\.apk$" },
  ];

  function selectDirectoryFeeds(newsConfig) {
    const rawFeeds = newsConfig && Array.isArray(newsConfig.feeds) ? newsConfig.feeds : [];
    const selected = rawFeeds.filter((f) => f && f.enabled !== false && Boolean(f.directory) && f.type === "github_release" && f.repo);
    return selected.length > 0 ? selected : FALLBACK_DIRECTORY_TOOLS;
  }

  function _stripInlineRegexFlags(pattern) {
    const raw = String(pattern || "").trim();
    if (!raw) return { source: "", flags: "" };
    const m = raw.match(/^\(\?([ims]+)\)(.*)$/);
    if (m) return { source: m[2], flags: m[1].includes("i") ? "i" : "" };
    return { source: raw, flags: "" };
  }

  function pickToolDownloadAsset(feed, release) {
    const assets = release && Array.isArray(release.assets)
      ? release.assets.filter((a) => a && a.name && /^https?:\/\//i.test(String(a.browser_download_url || "")))
      : [];
    const inlineMax = Number((feed && feed.assets_inline_max) || 5);
    const apks = assets.filter((a) => /\.apk$/i.test(String(a.name || "")));
    let picked = null;
    if (feed && feed.highlight_apk && apks.length > 0) {
      picked = apks[0];
      if (feed.apk_regex) {
        try {
          const { source, flags } = _stripInlineRegexFlags(feed.apk_regex);
          const re = new RegExp(source, flags);
          const matched = apks.find((a) => re.test(String(a.name || "")));
          if (matched) picked = matched;
        } catch {
          // ignore malformed optional regex
        }
      }
    } else if (assets.length > 0 && assets.length <= inlineMax) {
      picked = assets[0];
    } else if (feed && Array.isArray(feed.extra_links) && feed.extra_links.length > 0) {
      const firstExtra = feed.extra_links.find((x) => x && /^https?:\/\//i.test(String(x.url || "")));
      if (firstExtra) {
        return { name: String(firstExtra.label || "Download"), url: String(firstExtra.url), size: 0 };
      }
    }
    return picked ? { name: String(picked.name), url: String(picked.browser_download_url), size: Number(picked.size || 0) } : null;
  }

  function formatToolDirectoryCardData(feed, release) {
    const title = String((feed && feed.title) || (feed && feed.repo) || (feed && feed.id) || "Tool").replace(/\s+Update$/i, "");
    const repoSlug = String((feed && feed.repo) || "");
    const tag = release && release.tag_name ? String(release.tag_name) : "Latest releases";
    const pubDate = release && (release.published_at || release.created_at) ? String(release.published_at || release.created_at).slice(0, 10) : "";
    const fallbackUrl = repoSlug ? `https://github.com/${repoSlug}/releases` : "";
    const rawRelUrl = release && /^https?:\/\//i.test(String(release.html_url || "")) ? String(release.html_url) : fallbackUrl;
    const dl = release ? pickToolDownloadAsset(feed, release) : null;
    return {
      id: String((feed && feed.id) || title),
      title,
      repo: repoSlug,
      version: tag,
      date: pubDate,
      releaseUrl: rawRelUrl,
      downloadName: dl ? dl.name : "",
      downloadUrl: dl ? dl.url : "",
      downloadSize: dl && dl.size > 0 ? fmtMiB(dl.size) : "",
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
      if (haystack.includes("aospa-lkm") || haystack.includes("kernelsu.ko") || haystack.includes("nomount.ko") || /\blkm\b/.test(haystack)) {
        return false;
      }
      return haystack.includes("aospa") || haystack.includes("calcite");
    }
    const map = {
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
    const hay = classifySourceText(rel || {});
    for (const src of SOURCES) {
      if (src !== "All" && matchSource(hay, src)) return src;
    }
    return "Other";
  }

  function parseBuildMetrics(rel) {
    const body = String((rel && rel.body) || "");
    const bodyNoDetails = stripMarkers(body).replace(/<details>[\s\S]*?<\/details>/gi, " ");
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

  function parseWizardUname(raw) {
    const s = String(raw || "").trim();
    if (!s) {
      return { raw: "", valid: false, linuxVersion: "", kernelSeries: "", kmiTag: "", aospaBranch: "", commitSha: "" };
    }
    const verM = s.match(/\b(\d+\.\d+(?:\.\d+)?)\b/);
    const linuxVersion = verM ? verM[1] : "";
    const kernelSeries = linuxVersion ? linuxVersion.split(".").slice(0, 2).join(".") : "";
    const kmiM = s.match(/(?:^|-)(android\d+)(?:-|$)/i);
    const kmiTag = kmiM ? kmiM[1].toLowerCase() : "";
    const branchM = s.match(/\b(calcite|beryl|vauxite)\b/i);
    const aospaBranch = branchM ? branchM[1].toLowerCase() : "";
    const shaM =
      s.match(/(?:-g|\bg)([0-9a-f]{7,12})\b/i) ||
      s.match(/\b((?=[0-9a-f]*[a-f])[0-9a-f]{7,12})\b/i);
    const commitSha = shaM ? shaM[1].toLowerCase() : "";
    const valid = Boolean(linuxVersion || aospaBranch || commitSha);
    return { raw: s, valid, linuxVersion, kernelSeries, kmiTag, aospaBranch, commitSha };
  }

  function formatKmiStatusLabel(kmi) {
    if (!kmi || !kmi.status) return "KMI N/A";
    const st = String(kmi.status).toLowerCase();
    if (st === "ok") return "KMI OK";
    if (st === "mismatch" || kmi.changedCount > 0 || kmi.removedCount > 0) return "KMI MISMATCH";
    if (st === "skipped") return "KMI SKIPPED";
    return `KMI ${st.toUpperCase()}`;
  }

  function pickPrimaryAsset(rel, preferredManager) {
    const assets = Array.isArray(rel && rel.assets) ? rel.assets : [];
    const isRestore = (name) => /^restore-boot-/i.test(String(name || ""));
    const zips = assets.filter((a) => a && /\.zip$/i.test(String(a.name || "")) && !isRestore(a.name));
    const imgs = assets.filter((a) => a && /\.img$/i.test(String(a.name || "")));
    if (preferredManager && preferredManager !== "Any" && preferredManager !== "All") {
      const mgrZip = zips.find((a) => matchManager(String(a.name || "").toLowerCase(), preferredManager));
      if (mgrZip) return mgrZip;
    }
    return zips[0] || assets.find((a) => a && /\.zip$/i.test(String(a.name || ""))) || imgs[0] || null;
  }

  function detectInstallMethod(rel, primaryAsset) {
    const hay = classifySourceText(rel || {});
    const assetName = String((primaryAsset && primaryAsset.name) || "").toLowerCase();
    const isLkm = matchSource(hay, "AOSPA LKM") || assetName.includes("lkm");
    const isMenu = matchManager(assetName || hay, "Menu") || assetName.includes("-menu");
    const isBootImg = /\.img$/i.test(assetName) && !assetName.endsWith(".zip");

    if (isLkm) {
      return {
        method: "aospa-lkm",
        title: "AOSPA Stock Kernel LKM Module",
        backupChecklist: [
          "Verify your running AOSPA kernel commit with `uname -r` — LKM modules require an exact vermagic/SHA match.",
          "Back up your current `boot.img` or `init_boot.img` before loading kernel modules.",
          "Keep a copy of your stock AOSPA ROM ZIP or recovery boot image handy for quick rollback.",
        ],
        steps: [
          "Download the matched LKM ZIP and verify its SHA-256 checksum before flashing.",
          "Flash the LKM ZIP in custom recovery (TWRP / OrangeFox) or install the extracted `.ko` module via KernelSU Manager.",
          "Reboot to system and confirm root/module status in KernelSU Manager (no full kernel replacement required).",
        ],
      };
    }

    if (isBootImg) {
      return {
        method: "fastboot-boot",
        title: "Fastboot Direct boot.img Flash",
        backupChecklist: [
          "Back up your existing `boot.img` partition via recovery or `dd` before flashing.",
          "Confirm your bootloader is unlocked and platform-tools (`fastboot`) detects your device.",
        ],
        steps: [
          "Verify the `.img` SHA-256 checksum on your computer or Termux host.",
          "Reboot device to Fastboot mode (`adb reboot bootloader`).",
          `Run \`fastboot flash boot ${primaryAsset ? primaryAsset.name : "boot.img"}\` followed by \`fastboot reboot\`.`,
        ],
      };
    }

    if (isMenu) {
      return {
        method: "image-menu",
        title: "AnyKernel3 Interactive Vol+/Vol- Menu ZIP",
        backupChecklist: [
          "Back up `boot.img` (and `dtbo.img` / `vendor_boot.img` if present) in Recovery or FKM.",
          "Verify the ZIP SHA-256 checksum before flashing.",
          "Ensure hardware Volume Up / Volume Down buttons respond cleanly in recovery.",
        ],
        steps: [
          "Reboot to Recovery (TWRP / OrangeFox) or open Franco Kernel Manager / Horizon Kernel Flasher.",
          "Select the downloaded AnyKernel3 menu ZIP and start flashing.",
          "Follow the on-screen Volume Up / Volume Down prompts to pick your preferred root manager or post-boot options, then reboot.",
        ],
      };
    }

    return {
      method: "anykernel3",
      title: "AnyKernel3 Flashable ZIP",
      backupChecklist: [
        "Back up your current `boot.img` (plus `dtbo.img` and `vendor_boot.img` if flashing a full/module build).",
        "Verify the downloaded ZIP matches the published SHA-256 checksum below.",
        "Keep a known-good stock kernel ZIP or restore-boot ZIP on internal storage.",
      ],
      steps: [
        "Flash the ZIP via Franco Kernel Manager, Horizon Kernel Flasher, or custom Recovery (TWRP / OrangeFox).",
        "Wipe Dalvik/ART cache only if switching between different kernel trees; avoid wiping data.",
        "Reboot to Android and install/open the matching root manager app (KernelSU-Next / KernelSU / SukiSU / BakaSU).",
      ],
    };
  }

  function recommendWizardRelease(releases, opts) {
    const list = Array.isArray(releases) ? releases : [];
    const device = String((opts && opts.device) || "marble").trim().toLowerCase();
    const rom = String((opts && opts.rom) || "AOSPA").trim();
    const manager = String((opts && opts.manager) || "Any").trim();
    const unameInfo = parseWizardUname(opts && opts.uname);

    const scored = [];
    for (let idx = 0; idx < list.length; idx += 1) {
      const rel = list[idx];
      if (!rel) continue;
      const body = String(rel.body || "");
      const marker = parseAuditMarker(body);
      const srcLabel = detectReleaseSourceLabel(rel, marker);
      const hay = classifySourceText(rel);
      const fullHay = classifyText(rel);
      const relUname = parseUname(body);
      const relUnameInfo = parseWizardUname(relUname);
      const kmi = parseKmiInfo(rel, marker);

      const romMatches = rom === "All" || srcLabel === rom || matchSource(hay, rom);
      if (!romMatches) continue;

      let score = 1000 - Math.min(idx, 200);
      let matchQuality = "RECOMMENDED";
      const reasons = [];
      const warnings = [];

      const markerDevice = marker && typeof marker.device === "string" ? marker.device.trim().toLowerCase() : "";
      if (device && markerDevice && markerDevice !== device) {
        score -= 500;
        warnings.push(`Release targets device '${markerDevice}', not '${device}'.`);
      } else if (device && (markerDevice === device || hay.includes(device))) {
        score += 40;
      }

      const wantsMgr = manager && manager !== "Any" && manager !== "All";
      if (wantsMgr) {
        if (matchManager(hay, manager)) {
          score += 180;
          reasons.push(`Includes ${manager}`);
        } else {
          score -= 120;
          warnings.push(`Selected manager (${manager}) was not explicitly detected in this release.`);
        }
      }

      if (unameInfo.commitSha) {
        if (fullHay.includes(unameInfo.commitSha)) {
          score += 600;
          matchQuality = "EXACT SHA MATCH";
          reasons.push(`Exact commit SHA match (${unameInfo.commitSha})`);
        } else if (rom === "AOSPA LKM") {
          score -= 220;
          warnings.push(`No exact SHA match for '${unameInfo.commitSha}' — verify AOSPA vermagic before flashing LKM.`);
        }
      }

      if (unameInfo.aospaBranch) {
        if (fullHay.includes(unameInfo.aospaBranch)) {
          score += 220;
          if (matchQuality !== "EXACT SHA MATCH") matchQuality = "BRANCH MATCH";
          reasons.push(`Matches AOSPA branch '${unameInfo.aospaBranch}'`);
        } else if (rom === "AOSPA" || rom === "AOSPA LKM") {
          score -= 140;
          warnings.push(`Release does not mention AOSPA branch '${unameInfo.aospaBranch}'.`);
        }
      }

      if (unameInfo.kernelSeries && relUnameInfo.kernelSeries) {
        if (unameInfo.kernelSeries === relUnameInfo.kernelSeries) {
          score += 90;
          reasons.push(`Kernel series ${relUnameInfo.kernelSeries} compatible`);
        } else {
          score -= 280;
          warnings.push(`Kernel series mismatch: device is ${unameInfo.kernelSeries}, release is ${relUnameInfo.kernelSeries}.`);
        }
      }

      if (kmi) {
        if (kmi.status === "ok") {
          score += 35;
        } else if (kmi.status === "mismatch" || kmi.changedCount > 0 || kmi.removedCount > 0) {
          score -= 80;
          warnings.push(`KMI ABI mismatch (${kmi.changedCount} changed, ${kmi.removedCount} removed symbols).`);
        }
      }

      const verified = parseVerifiedStamp(body);
      if (verified) {
        score += 35;
        reasons.push(verified.date ? `Verified on device (${verified.date})` : "Verified on device");
      }

      if (!rel.prerelease) score += 20;

      const primaryAsset = pickPrimaryAsset(rel, wantsMgr ? manager : "");
      const shaMap = parseShaMap(body);
      const sha256 = primaryAsset && shaMap[primaryAsset.name] ? shaMap[primaryAsset.name] : "";
      const shaCommand =
        primaryAsset && sha256
          ? `echo "${sha256}  ${primaryAsset.name}" | sha256sum -c -`
          : primaryAsset
            ? `sha256sum "${primaryAsset.name}"`
            : "";

      scored.push({
        score,
        matchQuality,
        reasons,
        warnings,
        release: rel,
        source: srcLabel,
        uname: relUname,
        primaryAsset,
        sha256,
        shaCommand,
        kmi,
        installGuide: detectInstallMethod(rel, primaryAsset),
      });
    }

    scored.sort((a, b) => b.score - a.score);
    if (!scored.length) {
      return {
        matchQuality: "NO MATCH",
        unameInfo,
        release: null,
        primaryAsset: null,
        sha256: "",
        shaCommand: "",
        kmi: null,
        reasons: [],
        warnings: [`No published releases matched ROM '${rom}'. Try switching ROM or check All Releases on GitHub.`],
        installGuide: null,
        alternatives: [],
      };
    }

    const best = scored[0];
    return {
      ...best,
      unameInfo,
      alternatives: scored.slice(1, 4),
    };
  }

  function formatSignedDelta(delta, unit, digits = 2) {
    if (delta == null || !Number.isFinite(delta)) return "n/a";
    if (Math.abs(delta) < 1e-9) return `0${unit ? " " + unit : ""}`;
    const sign = delta > 0 ? "+" : "-";
    const formatted = digits > 0 ? Math.abs(delta).toFixed(digits) : String(Math.round(Math.abs(delta)));
    return `${sign}${formatted}${unit ? " " + unit : ""}`;
  }

  function buildReleaseComparison(relA, relB) {
    const metricsA = parseBuildMetrics(relA || {});
    const metricsB = parseBuildMetrics(relB || {});
    const unameA = parseUname((relA && relA.body) || "");
    const unameB = parseUname((relB && relB.body) || "");
    const kmiA = parseKmiInfo(relA);
    const kmiB = parseKmiInfo(relB);
    const dlA = totalDownloads(relA || {});
    const dlB = totalDownloads(relB || {});

    const imageDeltaMiB =
      metricsA.imageMiB != null && metricsB.imageMiB != null
        ? Number((metricsB.imageMiB - metricsA.imageMiB).toFixed(2))
        : null;
    const zipDeltaMiB =
      metricsA.zipMiB != null && metricsB.zipMiB != null
        ? Number((metricsB.zipMiB - metricsA.zipMiB).toFixed(2))
        : null;
    const durationDeltaSec =
      metricsA.durationSeconds != null && metricsB.durationSeconds != null
        ? Math.round(metricsB.durationSeconds - metricsA.durationSeconds)
        : null;
    const downloadsDelta = dlB - dlA;

    const imageGrowthWarn = imageDeltaMiB != null && imageDeltaMiB >= 2;
    const zipGrowthWarn = zipDeltaMiB != null && zipDeltaMiB >= 2;

    const statusA = kmiA ? kmiA.status : "";
    const statusB = kmiB ? kmiB.status : "";
    const digestA = kmiA ? kmiA.digest : "";
    const digestB = kmiB ? kmiB.digest : "";
    const digestChanged = Boolean(digestA && digestB && digestA !== digestB);
    const kmiRegression = Boolean(
      statusB === "mismatch" ||
        (kmiB && (kmiB.changedCount > (kmiA ? kmiA.changedCount : 0) || kmiB.removedCount > (kmiA ? kmiA.removedCount : 0)))
    );

    const badgesA = parseFeatureBadges(relA || {}).map((b) => b.label);
    const badgesB = parseFeatureBadges(relB || {}).map((b) => b.label);
    const setA = new Set(badgesA);
    const setB = new Set(badgesB);
    const featuresAdded = badgesB.filter((lbl) => !setA.has(lbl));
    const featuresRemoved = badgesA.filter((lbl) => !setB.has(lbl));
    const featuresShared = badgesB.filter((lbl) => setA.has(lbl));

    const warnings = [];
    if (kmiRegression) {
      warnings.push({
        code: "kmi_regression",
        severity: "err",
        message: `KMI ABI regression in ${metricsB.tag || "Target"} (${kmiB ? kmiB.changedCount : 0} changed, ${kmiB ? kmiB.removedCount : 0} removed symbols).`,
      });
    } else if (digestChanged) {
      warnings.push({
        code: "kmi_digest_changed",
        severity: "warn",
        message: `KMI symbol digest changed (${digestA.slice(0, 10)} → ${digestB.slice(0, 10)}).`,
      });
    }
    if (imageGrowthWarn) {
      warnings.push({
        code: "image_growth",
        severity: "warn",
        message: `Kernel image grew by ${formatSignedDelta(imageDeltaMiB, "MiB")} (≥ 2.00 MiB threshold).`,
      });
    }
    if (zipGrowthWarn) {
      warnings.push({
        code: "zip_growth",
        severity: "warn",
        message: `Primary ZIP grew by ${formatSignedDelta(zipDeltaMiB, "MiB")} (≥ 2.00 MiB threshold).`,
      });
    }

    return {
      a: { ...metricsA, uname: unameA, kmi: kmiA, downloads: dlA, badges: badgesA },
      b: { ...metricsB, uname: unameB, kmi: kmiB, downloads: dlB, badges: badgesB },
      imageDeltaMiB,
      zipDeltaMiB,
      durationDeltaSec,
      downloadsDelta,
      imageGrowthWarn,
      zipGrowthWarn,
      kmiTransition: {
        statusA,
        statusB,
        digestA,
        digestB,
        digestChanged,
        regression: kmiRegression,
      },
      featuresAdded,
      featuresRemoved,
      featuresShared,
      warnings,
    };
  }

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
  document.getElementById("hub-title").textContent = `${repo.split("/")[1]} Hub`;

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
  let activeStatsSource = "All";
  let activeTab = "releases";
  let compareTagA = "";
  let compareTagB = "";
  let catalogLoaded = false;
  let catalogLoading = false;
  let loadedSourcesData = null;
  let loadedPresetsData = FALLBACK_PRESETS;
  let toolsLoaded = false;
  let toolsLoading = false;
  const TOOLS_CACHE_KEY = "kb_hub_tools_cache_v1";
  const TOOLS_CACHE_TTL_MS = 30 * 60 * 1000;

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
      const zip =
        (rel.assets || []).find((a) => a.name.endsWith(".zip") && !isRestoreZip(a.name)) ||
        (rel.assets || []).find((a) => a.name.endsWith(".zip"));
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

    if (!releasesLoaded) {
      const msg = document.createElement("div");
      msg.className = "empty";
      msg.textContent = releasesError
        ? `Could not load build statistics (${releasesError}).`
        : "Loading build statistics...";
      chartsWrap.appendChild(msg);
      return;
    }

    const metrics = allReleases
      .map(parseBuildMetrics)
      .filter((m) => m.durationSeconds != null || m.imageMiB != null || m.ccachePct != null);

    const availableSources = ["All"];
    for (const s of SOURCES) {
      if (s !== "All" && metrics.some((m) => m.source === s)) availableSources.push(s);
    }
    if (!availableSources.includes(activeStatsSource)) activeStatsSource = "All";

    buildPills(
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
      const excluded = wf === "build-aosp.yml" ? new Set(["custom", "aospa-shadedark"]) : new Set(["custom"]);
      const keys = (loadedSourcesData ? Object.keys(loadedSourcesData) : FALLBACK_SOURCES)
        .filter((k) => !excluded.has(k))
        .sort();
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
    if (items.some(([v]) => v === prev)) {
      sel.value = prev;
    } else if (wf === "build-aosp.yml" && items.some(([v]) => v === "evolutionx")) {
      sel.value = "evolutionx";
    }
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
    const isDryOrPre = wf === "dry-run.yml" || wf === "preflight.yml";
    show("wrap-device", wf !== "build-pzqqt.yml");
    show("wrap-source", wf !== "build-aospa.yml");
    show("wrap-manager", wf !== "build-pzqqt.yml" && wf !== "preflight.yml");
    show("wrap-nomount", wf !== "build-pzqqt.yml" && wf !== "preflight.yml");
    show("wrap-lto", wf !== "build-pzqqt.yml" && wf !== "preflight.yml");
    show("wrap-scope", wf === "build-aospa.yml" || wf === "build-aosp.yml");
    show("wrap-kname", !isDryOrPre);
    show("wrap-uname-hash", !isDryOrPre);
    show("wrap-droidspaces", wf !== "build-pzqqt.yml" && wf !== "preflight.yml");
    show("wrap-boot-img", !isDryOrPre);
    show("wrap-post-boot-tweaks", !isDryOrPre && wf !== "build-pzqqt.yml");
    show("wrap-draft", !isDryOrPre);
    show("wrap-send-tg", isDryOrPre);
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
    const devEl = document.getElementById("cmp-device");
    const cmd = buildGhWorkflowCommand({
      workflow: wf,
      repo,
      device: devEl ? devEl.value || "marble" : "marble",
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
      postBootTweaks: document.getElementById("cmp-post-boot-tweaks").checked,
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
      "cmp-device", "cmp-source", "cmp-manager", "cmp-susfs", "cmp-nomount", "cmp-lto",
      "cmp-scope", "cmp-kname", "cmp-uname-hash", "cmp-droidspaces",
      "cmp-boot-img", "cmp-post-boot-tweaks", "cmp-draft", "cmp-send-tg",
    ]) {
      const el = document.getElementById(id);
      if (el) {
        el.addEventListener("change", updateComposerCommand);
        el.addEventListener("input", updateComposerCommand);
      }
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
      const devEl = document.getElementById("cmp-device");
      if (devEl) devEl.value = FALLBACK_DEVICES[0] || "marble";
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
      document.getElementById("cmp-post-boot-tweaks").checked = false;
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

  function openCompareWithRelease(targetRel) {
    if (!targetRel || !targetRel.tag_name) return;
    const targetSrc = detectReleaseSourceLabel(targetRel, parseAuditMarker(targetRel.body || ""));
    const sameRom = allReleases.filter(
      (r) => r.tag_name !== targetRel.tag_name && detectReleaseSourceLabel(r, parseAuditMarker(r.body || "")) === targetSrc
    );
    const baseline = sameRom[0] || allReleases.find((r) => r.tag_name !== targetRel.tag_name) || targetRel;
    compareTagA = baseline.tag_name;
    compareTagB = targetRel.tag_name;
    populateCompareSelectors();
    switchTab("compare");
    renderCompare();
  }

  function renderWizard() {
    const out = document.getElementById("wiz-result");
    const unameStatus = document.getElementById("wiz-uname-status");
    if (!out) return;

    const device = (document.getElementById("wiz-device").value || "marble").trim();
    const rom = (document.getElementById("wiz-rom").value || "AOSPA").trim();
    const manager = (document.getElementById("wiz-manager").value || "Any").trim();
    const unameRaw = (document.getElementById("wiz-uname").value || "").trim();
    const parsedUname = parseWizardUname(unameRaw);

    if (unameStatus) {
      unameStatus.textContent = "";
      if (!unameRaw) {
        unameStatus.textContent = "Tip: Run `uname -r` in Termux to auto-match exact AOSPA LKM commits or verify kernel series compatibility.";
      } else if (!parsedUname.valid) {
        unameStatus.textContent = "Could not detect Linux version, AOSPA branch, or commit SHA from input — using ROM & manager matching.";
      } else {
        const signals = [];
        if (parsedUname.linuxVersion) signals.push(`Linux ${parsedUname.linuxVersion}`);
        if (parsedUname.aospaBranch) signals.push(`AOSPA branch ${parsedUname.aospaBranch}`);
        if (parsedUname.commitSha) signals.push(`SHA ${parsedUname.commitSha}`);
        unameStatus.textContent = `Detected: ${signals.join(" · ")}`;
      }
    }

    out.textContent = "";
    if (!releasesLoaded) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = releasesError
        ? `Could not load releases (${releasesError}).`
        : "Loading releases to compute compatibility recommendation...";
      out.appendChild(empty);
      return;
    }

    const rec = recommendWizardRelease(allReleases, { device, rom, manager, uname: unameRaw });
    if (!rec.release) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = rec.warnings[0] || "No matching release found.";
      out.appendChild(empty);
      return;
    }

    const banner = document.createElement("div");
    banner.className = "wiz-match-banner";

    const left = document.createElement("div");
    const title = document.createElement("h3");
    title.className = "wiz-match-title";
    title.textContent = rec.release.name || rec.release.tag_name;
    left.appendChild(title);

    const meta = document.createElement("div");
    meta.className = "meta-line";
    const pubDate = (rec.release.published_at || rec.release.created_at || "").slice(0, 10) || "n/a";
    const metaParts = [rec.release.tag_name, rec.source, pubDate];
    if (rec.reasons.length) metaParts.push(rec.reasons.join(" · "));
    meta.textContent = metaParts.join(" · ");
    left.appendChild(meta);
    banner.appendChild(left);

    const statusGroup = document.createElement("div");
    statusGroup.className = "asset-actions";

    const mqTag = document.createElement("span");
    mqTag.className =
      "status-tag " +
      (rec.matchQuality === "EXACT SHA MATCH"
        ? "status-ok"
        : rec.matchQuality === "BRANCH MATCH"
          ? "status-info"
          : "status-info");
    mqTag.textContent = rec.matchQuality;
    statusGroup.appendChild(mqTag);

    const kmiTag = document.createElement("span");
    const kmiLbl = formatKmiStatusLabel(rec.kmi);
    if (kmiLbl === "KMI OK") {
      kmiTag.className = "status-tag status-ok";
    } else if (kmiLbl === "KMI MISMATCH") {
      kmiTag.className = "status-tag status-err";
    } else {
      kmiTag.className = "status-tag";
    }
    kmiTag.textContent = kmiLbl;
    statusGroup.appendChild(kmiTag);
    banner.appendChild(statusGroup);
    out.appendChild(banner);

    if (rec.warnings.length) {
      const warnWrap = document.createElement("div");
      warnWrap.className = "compare-alerts";
      for (const w of rec.warnings) {
        const row = document.createElement("div");
        row.className = "compare-alert compare-alert-warn";
        const tag = document.createElement("span");
        tag.className = "status-tag status-warn";
        tag.textContent = "CHECK";
        row.appendChild(tag);
        const txt = document.createElement("span");
        txt.textContent = w;
        row.appendChild(txt);
        warnWrap.appendChild(row);
      }
      out.appendChild(warnWrap);
    }

    if (rec.primaryAsset) {
      const aRow = document.createElement("div");
      aRow.className = "asset-row";

      const info = document.createElement("div");
      info.className = "asset-info";
      const nameEl = document.createElement("div");
      nameEl.className = "asset-name";
      nameEl.textContent = rec.primaryAsset.name;
      const sizeEl = document.createElement("div");
      sizeEl.className = "asset-size";
      sizeEl.textContent = `${fmtMiB(rec.primaryAsset.size)} · ${rec.primaryAsset.download_count || 0} downloads${rec.uname ? " · " + rec.uname : ""}`;
      info.appendChild(nameEl);
      info.appendChild(sizeEl);
      aRow.appendChild(info);

      const acts = document.createElement("div");
      acts.className = "asset-actions";
      acts.appendChild(createLink("Download", rec.primaryAsset.browser_download_url, true));
      acts.appendChild(createButton("QR", () => openQrModal(rec.primaryAsset.name, rec.primaryAsset.browser_download_url)));
      if (rec.sha256) {
        acts.appendChild(createButton("SHA-256", () => copyText(rec.sha256, "SHA-256")));
      }
      if (allReleases.length >= 2) {
        acts.appendChild(createButton("Compare", () => openCompareWithRelease(rec.release)));
      }
      aRow.appendChild(acts);
      out.appendChild(aRow);
    }

    if (rec.shaCommand) {
      const vBox = document.createElement("div");
      vBox.className = "wiz-verify-box";
      const head = document.createElement("div");
      head.className = "mini-card-head";
      const lbl = document.createElement("span");
      lbl.className = "field-label";
      lbl.textContent = "Checksum verification command (Termux / Linux)";
      head.appendChild(lbl);
      head.appendChild(createButton("Copy Verify Command", () => copyText(rec.shaCommand, "SHA-256 verify command")));
      vBox.appendChild(head);
      const pre = document.createElement("pre");
      pre.className = "notes-pre";
      pre.textContent = rec.shaCommand;
      vBox.appendChild(pre);
      out.appendChild(vBox);
    }

    if (rec.installGuide) {
      const guideGrid = document.createElement("div");
      guideGrid.className = "wiz-guide-grid";

      const backupSec = document.createElement("div");
      backupSec.className = "wiz-guide-section";
      const bTitle = document.createElement("h3");
      bTitle.textContent = "Pre-Flash Backup Checklist";
      backupSec.appendChild(bTitle);
      const bList = document.createElement("ul");
      bList.className = "wiz-checklist";
      for (const item of rec.installGuide.backupChecklist) {
        const li = document.createElement("li");
        li.textContent = item;
        bList.appendChild(li);
      }
      backupSec.appendChild(bList);
      guideGrid.appendChild(backupSec);

      const stepSec = document.createElement("div");
      stepSec.className = "wiz-guide-section";
      const sTitle = document.createElement("h3");
      sTitle.textContent = `Flashing Steps (${rec.installGuide.title})`;
      stepSec.appendChild(sTitle);
      const sList = document.createElement("ol");
      sList.className = "wiz-steps";
      for (const item of rec.installGuide.steps) {
        const li = document.createElement("li");
        li.textContent = item;
        sList.appendChild(li);
      }
      stepSec.appendChild(sList);
      guideGrid.appendChild(stepSec);

      out.appendChild(guideGrid);
    }

    if (rec.alternatives && rec.alternatives.length) {
      const altWrap = document.createElement("div");
      altWrap.className = "wiz-alt-list";
      const altLbl = document.createElement("span");
      altLbl.className = "field-label";
      altLbl.textContent = "Other Compatible Releases";
      altWrap.appendChild(altLbl);

      for (const alt of rec.alternatives) {
        const row = document.createElement("div");
        row.className = "wiz-alt-row";
        const leftTxt = document.createElement("div");
        leftTxt.className = "meta-line";
        const dStr = (alt.release.published_at || alt.release.created_at || "").slice(0, 10);
        leftTxt.textContent = `${alt.release.tag_name} · ${dStr}${alt.primaryAsset ? " · " + fmtMiB(alt.primaryAsset.size) : ""}`;
        row.appendChild(leftTxt);

        const acts = document.createElement("div");
        acts.className = "asset-actions";
        if (alt.primaryAsset) {
          acts.appendChild(createLink("Download", alt.primaryAsset.browser_download_url));
        }
        acts.appendChild(
          createButton("Compare vs Best", () => {
            compareTagA = alt.release.tag_name;
            compareTagB = rec.release.tag_name;
            populateCompareSelectors();
            switchTab("compare");
            renderCompare();
          })
        );
        row.appendChild(acts);
        altWrap.appendChild(row);
      }
      out.appendChild(altWrap);
    }
  }

  function initWizard() {
    const devSel = document.getElementById("wiz-device");
    if (devSel) {
      devSel.textContent = "";
      for (const dev of FALLBACK_DEVICES) {
        const opt = document.createElement("option");
        opt.value = dev;
        opt.textContent = dev;
        devSel.appendChild(opt);
      }
    }
    for (const id of ["wiz-device", "wiz-rom", "wiz-manager"]) {
      const el = document.getElementById(id);
      if (el) el.addEventListener("change", renderWizard);
    }
    const unameEl = document.getElementById("wiz-uname");
    if (unameEl) unameEl.addEventListener("input", renderWizard);

    const resetBtn = document.getElementById("wiz-reset");
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        document.getElementById("wiz-device").value = FALLBACK_DEVICES[0] || "marble";
        document.getElementById("wiz-rom").value = "AOSPA";
        document.getElementById("wiz-manager").value = "Any";
        document.getElementById("wiz-uname").value = "";
        renderWizard();
        showToast("Wizard reset");
      });
    }
  }

  function populateCompareSelectors() {
    const selA = document.getElementById("cmp-rel-a");
    const selB = document.getElementById("cmp-rel-b");
    if (!selA || !selB) return;

    selA.textContent = "";
    selB.textContent = "";

    for (const rel of allReleases) {
      const pubDate = (rel.published_at || rel.created_at || "").slice(0, 10);
      const src = detectReleaseSourceLabel(rel, parseAuditMarker(rel.body || ""));
      const label = `${rel.tag_name} (${src}${pubDate ? ", " + pubDate : ""})`;
      for (const sel of [selA, selB]) {
        const opt = document.createElement("option");
        opt.value = rel.tag_name;
        opt.textContent = label;
        sel.appendChild(opt);
      }
    }

    const tags = allReleases.map((r) => r.tag_name);
    if (!tags.length) return;
    if (!compareTagB || !tags.includes(compareTagB)) compareTagB = tags[0];
    if (!compareTagA || !tags.includes(compareTagA)) compareTagA = tags[1] || tags[0];
    selA.value = compareTagA;
    selB.value = compareTagB;
  }

  function renderCompare() {
    const out = document.getElementById("compare-result");
    if (!out) return;
    out.textContent = "";

    if (!releasesLoaded) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = releasesError
        ? `Could not load releases (${releasesError}).`
        : "Loading releases for comparison...";
      out.appendChild(empty);
      return;
    }

    if (allReleases.length < 2) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "Publish at least 2 kernel releases to compare builds side by side.";
      out.appendChild(empty);
      return;
    }

    const relA = allReleases.find((r) => r.tag_name === compareTagA) || allReleases[1] || allReleases[0];
    const relB = allReleases.find((r) => r.tag_name === compareTagB) || allReleases[0];
    const diff = buildReleaseComparison(relA, relB);

    if (diff.warnings.length) {
      const alertBox = document.createElement("div");
      alertBox.className = "compare-alerts";
      for (const w of diff.warnings) {
        const row = document.createElement("div");
        row.className = `compare-alert ${w.severity === "err" ? "compare-alert-err" : "compare-alert-warn"}`;
        const tag = document.createElement("span");
        tag.className = `status-tag ${w.severity === "err" ? "status-err" : "status-warn"}`;
        tag.textContent = w.severity === "err" ? "ABI ALERT" : "SIZE / KMI";
        row.appendChild(tag);
        const msg = document.createElement("span");
        msg.textContent = w.message;
        row.appendChild(msg);
        alertBox.appendChild(row);
      }
      out.appendChild(alertBox);
    }

    const wrap = document.createElement("div");
    wrap.className = "compare-table-wrap";
    const table = document.createElement("table");
    table.className = "compare-table";

    const thead = document.createElement("thead");
    const htr = document.createElement("tr");
    for (const hText of ["Metric", "Release A (Baseline)", "Release B (Target)", "Delta / Status"]) {
      const th = document.createElement("th");
      th.textContent = hText;
      htr.appendChild(th);
    }
    thead.appendChild(htr);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    const addRow = (metric, valA, valB, deltaText, deltaClass, mono = false) => {
      const tr = document.createElement("tr");
      const tdM = document.createElement("td");
      tdM.className = "compare-metric";
      tdM.textContent = metric;
      tr.appendChild(tdM);

      const tdA = document.createElement("td");
      if (mono) tdA.className = "compare-mono";
      tdA.textContent = valA;
      tr.appendChild(tdA);

      const tdB = document.createElement("td");
      if (mono) tdB.className = "compare-mono";
      tdB.textContent = valB;
      tr.appendChild(tdB);

      const tdD = document.createElement("td");
      tdD.className = deltaClass || "delta-neutral";
      tdD.textContent = deltaText;
      tr.appendChild(tdD);
      tbody.appendChild(tr);
    };

    addRow(
      "Release Tag",
      diff.a.tag || "n/a",
      diff.b.tag || "n/a",
      diff.a.tag === diff.b.tag ? "SAME TAG" : "DIFF",
      "delta-neutral",
      true
    );
    addRow("Published Date", diff.a.date || "n/a", diff.b.date || "n/a", "—", "delta-neutral", true);
    addRow(
      "ROM / Source",
      diff.a.source,
      diff.b.source,
      diff.a.source === diff.b.source ? "MATCH" : "CROSS-ROM",
      diff.a.source === diff.b.source ? "delta-pos" : "delta-warn"
    );
    addRow(
      "Kernel uname",
      diff.a.uname || "n/a",
      diff.b.uname || "n/a",
      diff.a.uname && diff.b.uname ? (diff.a.uname === diff.b.uname ? "IDENTICAL" : "UPDATED") : "n/a",
      "delta-neutral",
      true
    );
    addRow(
      "Kernel Image Size",
      diff.a.imageMiB != null ? `${diff.a.imageMiB.toFixed(2)} MiB` : "n/a",
      diff.b.imageMiB != null ? `${diff.b.imageMiB.toFixed(2)} MiB` : "n/a",
      formatSignedDelta(diff.imageDeltaMiB, "MiB"),
      diff.imageGrowthWarn
        ? "delta-warn"
        : diff.imageDeltaMiB != null && diff.imageDeltaMiB < 0
          ? "delta-pos"
          : "delta-neutral",
      true
    );
    addRow(
      "Primary ZIP Size",
      diff.a.zipMiB != null ? `${diff.a.zipMiB.toFixed(2)} MiB` : "n/a",
      diff.b.zipMiB != null ? `${diff.b.zipMiB.toFixed(2)} MiB` : "n/a",
      formatSignedDelta(diff.zipDeltaMiB, "MiB"),
      diff.zipGrowthWarn
        ? "delta-warn"
        : diff.zipDeltaMiB != null && diff.zipDeltaMiB < 0
          ? "delta-pos"
          : "delta-neutral",
      true
    );
    addRow(
      "Build Duration",
      fmtDuration(diff.a.durationSeconds),
      fmtDuration(diff.b.durationSeconds),
      diff.durationDeltaSec != null
        ? `${diff.durationDeltaSec >= 0 ? "+" : "-"}${fmtDuration(Math.abs(diff.durationDeltaSec))}`
        : "n/a",
      diff.durationDeltaSec != null && diff.durationDeltaSec < 0 ? "delta-pos" : "delta-neutral",
      true
    );

    const fmtKmiCell = (kmi) => {
      if (!kmi) return "n/a";
      const st = formatKmiStatusLabel(kmi);
      const extra =
        kmi.changedCount || kmi.removedCount ? ` (${kmi.changedCount} chg, ${kmi.removedCount} rem)` : "";
      const dig = kmi.digest ? ` · ${kmi.digest.slice(0, 10)}` : "";
      return `${st}${extra}${dig}`;
    };
    const kmiDeltaLabel = diff.kmiTransition.regression
      ? "REGRESSION"
      : diff.kmiTransition.digestChanged
        ? "DIGEST CHANGED"
        : diff.kmiTransition.statusB === "ok"
          ? "KMI OK"
          : diff.kmiTransition.statusB === "skipped"
            ? "KMI SKIPPED"
            : "n/a";
    const kmiDeltaCls = diff.kmiTransition.regression
      ? "delta-err"
      : diff.kmiTransition.digestChanged
        ? "delta-warn"
        : diff.kmiTransition.statusB === "ok"
          ? "delta-pos"
          : "delta-neutral";
    addRow("KMI / ABI Status", fmtKmiCell(diff.a.kmi), fmtKmiCell(diff.b.kmi), kmiDeltaLabel, kmiDeltaCls, true);

    addRow(
      "Total Downloads",
      String(diff.a.downloads),
      String(diff.b.downloads),
      formatSignedDelta(diff.downloadsDelta, "", 0),
      diff.downloadsDelta > 0 ? "delta-pos" : "delta-neutral",
      true
    );

    table.appendChild(tbody);
    wrap.appendChild(table);
    out.appendChild(wrap);

    const featGrid = document.createElement("div");
    featGrid.className = "feature-diff-grid";

    const addFeatCol = (titleText, items, prefix, cls) => {
      const col = document.createElement("div");
      col.className = "feature-diff-col";
      const lbl = document.createElement("span");
      lbl.className = "field-label";
      lbl.textContent = titleText;
      col.appendChild(lbl);

      const listEl = document.createElement("div");
      listEl.className = "feature-diff-list";
      if (!items.length) {
        const none = document.createElement("span");
        none.className = "delta-neutral";
        none.textContent = "None";
        listEl.appendChild(none);
      } else {
        for (const it of items) {
          const line = document.createElement("span");
          line.className = cls;
          line.textContent = `${prefix}${it}`;
          listEl.appendChild(line);
        }
      }
      col.appendChild(listEl);
      featGrid.appendChild(col);
    };

    addFeatCol("Added in Target (B)", diff.featuresAdded, "+ ", "delta-pos");
    addFeatCol("Removed from Baseline (A)", diff.featuresRemoved, "- ", "delta-err");
    addFeatCol("Shared Features", diff.featuresShared, "· ", "delta-neutral");
    out.appendChild(featGrid);
  }

  function initCompare() {
    const selA = document.getElementById("cmp-rel-a");
    const selB = document.getElementById("cmp-rel-b");
    if (selA) {
      selA.addEventListener("change", () => {
        compareTagA = selA.value;
        syncUrlState();
        renderCompare();
      });
    }
    if (selB) {
      selB.addEventListener("change", () => {
        compareTagB = selB.value;
        syncUrlState();
        renderCompare();
      });
    }
    const swapBtn = document.getElementById("cmp-swap-btn");
    if (swapBtn) {
      swapBtn.addEventListener("click", () => {
        const tmp = compareTagA;
        compareTagA = compareTagB;
        compareTagB = tmp;
        if (selA) selA.value = compareTagA;
        if (selB) selB.value = compareTagB;
        syncUrlState();
        renderCompare();
      });
    }
    const shareBtn = document.getElementById("cmp-share-btn");
    if (shareBtn) {
      shareBtn.addEventListener("click", () => {
        syncUrlState();
        copyText(window.location.href, "release comparison link");
      });
    }
  }

  function renderToolsDirectoryCards(items, updatedIso = "") {
    const grid = document.getElementById("tools-grid");
    const statusEl = document.getElementById("tools-status");
    if (!grid) return;
    grid.textContent = "";
    for (const item of items) {
      const c = document.createElement("div");
      c.className = "mini-card tool-card";

      const head = document.createElement("div");
      head.className = "mini-card-head";
      const nm = document.createElement("span");
      nm.className = "mini-rom";
      nm.textContent = item.title;
      head.appendChild(nm);
      const ver = document.createElement("span");
      ver.className = "mini-date";
      ver.textContent = item.date ? `${item.version} · ${item.date}` : item.version;
      head.appendChild(ver);
      c.appendChild(head);

      const repoLine = document.createElement("div");
      repoLine.className = "mini-tag";
      repoLine.textContent = item.repo || "-";
      c.appendChild(repoLine);

      if (item.downloadName) {
        const dlInfo = document.createElement("div");
        dlInfo.className = "asset-size";
        dlInfo.textContent = item.downloadSize ? `${item.downloadName} (${item.downloadSize})` : item.downloadName;
        c.appendChild(dlInfo);
      }

      const acts = document.createElement("div");
      acts.className = "asset-actions";
      if (item.downloadUrl) {
        acts.appendChild(createLink("Download", item.downloadUrl, true));
        acts.appendChild(createButton("QR", () => openQrModal(item.downloadName || item.title, item.downloadUrl)));
      }
      if (item.releaseUrl) {
        acts.appendChild(createLink("Release", item.releaseUrl, !item.downloadUrl));
      }
      c.appendChild(acts);
      grid.appendChild(c);
    }
    if (statusEl) {
      const liveCount = items.filter((i) => i.downloadUrl).length;
      const whenLabel = updatedIso ? ` · cached ${updatedIso.slice(0, 16).replace("T", " ")} UTC` : "";
      statusEl.textContent = `Showing ${items.length} curated tools (${liveCount} direct downloads resolved${whenLabel}).`;
    }
  }

  async function loadToolsDirectory(force = false) {
    if (toolsLoading || (toolsLoaded && !force)) return;
    const statusEl = document.getElementById("tools-status");
    if (!force) {
      try {
        const rawCache = window.localStorage.getItem(TOOLS_CACHE_KEY);
        if (rawCache) {
          const parsed = JSON.parse(rawCache);
          if (parsed && parsed.repo === repo && Array.isArray(parsed.items) && Date.now() - Number(parsed.ts || 0) < TOOLS_CACHE_TTL_MS) {
            renderToolsDirectoryCards(parsed.items, parsed.updatedIso || "");
            toolsLoaded = true;
            return;
          }
        }
      } catch {
        // ignore storage errors
      }
    }

    toolsLoading = true;
    if (statusEl) statusEl.textContent = "Fetching latest upstream releases...";
    try {
      let feeds = FALLBACK_DIRECTORY_TOOLS;
      try {
        const cfgResp = await fetch(`https://raw.githubusercontent.com/${repo}/HEAD/config/news-feeds.json`);
        if (cfgResp.ok) {
          feeds = selectDirectoryFeeds(await cfgResp.json());
        }
      } catch {
        // keep fallback directory list
      }

      const items = [];
      for (const feed of feeds) {
        let rel = null;
        try {
          const ep = feed.include_prerelease
            ? `https://api.github.com/repos/${feed.repo}/releases?per_page=4`
            : `https://api.github.com/repos/${feed.repo}/releases/latest`;
          const rResp = await fetch(ep, { headers: { Accept: "application/vnd.github+json" } });
          if (rResp.ok) {
            const payload = await rResp.json();
            if (Array.isArray(payload)) {
              rel = payload.find((r) => r && !r.draft) || null;
            } else if (payload && typeof payload === "object" && payload.tag_name) {
              rel = payload;
            }
          }
        } catch {
          rel = null;
        }
        items.push(formatToolDirectoryCardData(feed, rel));
      }

      const nowIso = new Date().toISOString();
      renderToolsDirectoryCards(items, nowIso);
      toolsLoaded = true;
      try {
        window.localStorage.setItem(TOOLS_CACHE_KEY, JSON.stringify({ repo, ts: Date.now(), updatedIso: nowIso, items }));
      } catch {
        // ignore quota errors
      }
    } finally {
      toolsLoading = false;
    }
  }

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

  initFromUrlParams();
  initComposer();
  initWizard();
  initCompare();
  renderFilters();
  switchTab(activeTab, false);
  loadReleases();
})(typeof globalThis !== "undefined" ? globalThis : window);
