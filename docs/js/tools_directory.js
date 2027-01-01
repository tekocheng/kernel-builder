/**
 * Curated Tools & APKs directory helpers and lazy-loading card renderer.
 */
(function (root, factory) {
  const api = factory(root);
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.KBHubModules = root.KBHubModules || {};
    root.KBHubModules.tools = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : window, function (root) {
  "use strict";

  const TOOLS_CACHE_KEY = "kb_hub_tools_cache_v2";
  const TOOLS_CACHE_TTL_MS = 30 * 60 * 1000;
  const TELEGRAM_ARTIFACT_NEWS_CONFIG_URL = "https://raw.githubusercontent.com/tekocheng/telegram-artifact/main/config/news-feeds.json";

  let _core = {
    fmtMiB: (bytes) => `${(Number(bytes || 0) / (1024 * 1024)).toFixed(2)} MiB`,
  };

  function initToolsCore(core) {
    if (core && typeof core === "object") _core = { ..._core, ...core };
  }

  const BOOTKIT_COMPANION_TOOL = {
    id: "bootkit",
    title: "Bootkit Android App",
    repo: "tekocheng/bootkit",
    directory: true,
    highlight_apk: true,
    apk_regex: "(?i)^Bootkit-v.*\\.apk$",
  };

  const NAGI_COMPANION_TOOL = {
    id: "nagi",
    title: "Nagi (HyperOS Companion)",
    repo: "tekocheng/nagi",
    directory: true,
    highlight_apk: true,
    apk_regex: "(?i)^nagi-v.*\\.apk$",
  };

  const HONE_COMPANION_TOOL = {
    id: "hone",
    title: "Hone (ART Dexopt Utility)",
    repo: "tekocheng/hone",
    directory: true,
    highlight_apk: true,
    apk_regex: "(?i)^hone-v.*\\.apk$",
  };

  const COMPANION_TOOLS = [BOOTKIT_COMPANION_TOOL, NAGI_COMPANION_TOOL, HONE_COMPANION_TOOL];

  const FALLBACK_DIRECTORY_TOOLS = [
    ...COMPANION_TOOLS,
    { id: "llvm", title: "LLVM Update", repo: "llvm/llvm-project", directory: true, extra_links: [{ label: "Slim LLVM toolchains", url: "https://cdn.kernel.org/pub/tools/llvm/files/" }] },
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
    { id: "zygisk-next", title: "Zygisk Next Update", repo: "Dr-TSNG/ZygiskNext", directory: true },
    { id: "brene", title: "BRENE Update", repo: "rrr333nnn333/BRENE", directory: true },
    { id: "morphe-manager", title: "Morphe Manager Update", repo: "morpheapp/morphe-manager", directory: true, highlight_apk: true, apk_regex: "(?i)\\.apk$" },
    { id: "morphe-patches", title: "Morphe Patches Update", repo: "morpheapp/morphe-patches", directory: true },
    { id: "microg-re", title: "MicroG-RE Update", repo: "morpheapp/MicroG-RE", directory: true, highlight_apk: true, apk_regex: "(?i)icon-arm64-v8a\\.apk$" },
  ];

  function selectDirectoryFeeds(newsConfig) {
    const rawFeeds = newsConfig && Array.isArray(newsConfig.feeds) ? newsConfig.feeds : [];
    const legacySourceSlugs = new Set([
      ["tekocheng", "kuro"].join("/"),
      ["tekocheng", "kuro-releases"].join("/"),
      ["tekocheng", "kernelab"].join("/"),
    ]);
    const selected = rawFeeds
      .filter((f) => f && f.enabled !== false && Boolean(f.directory) && f.type === "github_release" && f.repo)
      .map((f) => {
        const cleanRepo = String(f.repo || "").trim().replace(/\/+$/, "").replace(/\.git$/i, "");
        if (legacySourceSlugs.has(cleanRepo.toLowerCase())) {
          return { ...f, repo: BOOTKIT_COMPANION_TOOL.repo };
        }
        return f;
      });
    if (selected.length === 0) return FALLBACK_DIRECTORY_TOOLS;
    const missing = COMPANION_TOOLS.filter((tool) => !selected.some((f) => {
      const fid = String(f.id || "").toLowerCase();
      const repoLow = String(f.repo || "").toLowerCase();
      if (tool.id === "bootkit" && (fid === "kuro" || fid === "kernelab")) return true;
      return fid === tool.id || repoLow === tool.repo;
    }));
    return missing.length > 0 ? [...missing, ...selected] : selected;
  }

  function _stripInlineRegexFlags(pattern) {
    const raw = String(pattern || "").trim();
    if (!raw) return { source: "", flags: "" };
    const m = raw.match(/^\(\?([ims]+)\)(.*)$/);
    if (m) return { source: m[2], flags: m[1].includes("i") ? "i" : "" };
    return { source: raw, flags: "" };
  }

  function safeHttpsUrl(val) {
    const s = String(val || "").trim();
    return /^https:\/\//i.test(s) ? s : "";
  }

  function pickToolDownloadAsset(feed, release) {
    const assets = release && Array.isArray(release.assets)
      ? release.assets.filter((a) => a && a.name && safeHttpsUrl(a.browser_download_url))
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
      const firstExtra = feed.extra_links.find((x) => x && safeHttpsUrl(x.url));
      if (firstExtra) {
        return { name: String(firstExtra.label || "Download"), url: safeHttpsUrl(firstExtra.url), size: 0 };
      }
    }
    return picked ? { name: String(picked.name), url: safeHttpsUrl(picked.browser_download_url), size: Number(picked.size || 0) } : null;
  }

  function formatToolDirectoryCardData(feed, release) {
    const title = String((feed && feed.title) || (feed && feed.repo) || (feed && feed.id) || "Tool").replace(/\s+Update$/i, "");
    const repoSlug = String((feed && feed.repo) || "");
    const tag = release && release.tag_name ? String(release.tag_name) : "Latest releases";
    const pubDate = release && (release.published_at || release.created_at) ? String(release.published_at || release.created_at).slice(0, 10) : "";
    const fallbackUrl = repoSlug ? `https://github.com/${repoSlug}/releases` : "";
    const rawRelUrl = safeHttpsUrl(release && release.html_url) || fallbackUrl;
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
      downloadSize: dl && dl.size > 0 ? _core.fmtMiB(dl.size) : "",
    };
  }

  function normalizeSnapshotToolItem(raw) {
    if (!raw || typeof raw !== "object") return null;
    if (raw.title && ("version" in raw || "releaseUrl" in raw)) {
      return {
        id: String(raw.id || raw.title),
        title: String(raw.title),
        repo: String(raw.repo || ""),
        version: String(raw.version || "Latest releases"),
        date: String(raw.date || ""),
        releaseUrl: safeHttpsUrl(raw.releaseUrl),
        downloadName: String(raw.downloadName || ""),
        downloadUrl: safeHttpsUrl(raw.downloadUrl),
        downloadSize: String(raw.downloadSize || ""),
      };
    }
    const rawId = String(raw.id || "").trim().toLowerCase();
    const rawRepo = String(raw.repo || "").trim().toLowerCase();
    const matchedFeed = FALLBACK_DIRECTORY_TOOLS.find(
      (f) => String(f.id || "").toLowerCase() === rawId || String(f.repo || "").toLowerCase() === rawRepo
    );
    const feed = matchedFeed
      ? { ...matchedFeed, title: String(raw.name || matchedFeed.title || raw.repo || raw.id || "Tool"), repo: String(raw.repo || matchedFeed.repo || "") }
      : { id: String(raw.id || ""), title: String(raw.name || raw.repo || raw.id || "Tool"), repo: String(raw.repo || "") };
    const release = {
      tag_name: String(raw.tag || ""),
      published_at: String(raw.published_at || ""),
      html_url: String(raw.html_url || ""),
      assets: Array.isArray(raw.assets)
        ? raw.assets.map((a) => ({
            name: a && a.name ? String(a.name) : "",
            browser_download_url: a && (a.browser_download_url || a.url) ? String(a.browser_download_url || a.url) : "",
            size: Number((a && a.size) || 0),
          }))
        : [],
    };
    return formatToolDirectoryCardData(feed, release);
  }

  function createToolsDirectoryController(ctx) {
    let toolsLoaded = false;
    let toolsLoading = false;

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
        acts.appendChild(ctx.createLink("Download", item.downloadUrl, true));
        acts.appendChild(ctx.createButton("QR", () => ctx.openQrModal(item.downloadName || item.title, item.downloadUrl)));
      }
      if (item.releaseUrl) {
        acts.appendChild(ctx.createLink("Release", item.releaseUrl, !item.downloadUrl));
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
          if (
            parsed &&
            parsed.repo === ctx.getRepo() &&
            Array.isArray(parsed.items) &&
            parsed.items.length > 0 &&
            parsed.items.every((i) => i && typeof i.title === "string" && i.title.length > 0) &&
            Date.now() - Number(parsed.ts || 0) < TOOLS_CACHE_TTL_MS
          ) {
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
      // Prefer static snapshot generated by check-updates.yml (0 GitHub API quota) unless force-refreshing.
      if (!force) {
        try {
          const snapResp = await fetch("./data/tools-releases.json", { cache: "no-cache" });
          if (snapResp.ok) {
            const snap = await snapResp.json();
            if (snap && Array.isArray(snap.items) && snap.items.length > 0) {
              const normalizedItems = snap.items.map(normalizeSnapshotToolItem).filter(Boolean);
              if (normalizedItems.length > 0) {
                const updatedIso = String(snap.updated_at || new Date().toISOString());
                renderToolsDirectoryCards(normalizedItems, updatedIso);
                toolsLoaded = true;
                try {
                  window.localStorage.setItem(
                    TOOLS_CACHE_KEY,
                    JSON.stringify({ repo: ctx.getRepo(), ts: Date.now(), updatedIso, items: normalizedItems })
                  );
                } catch {
                  // ignore storage errors
                }
                return;
              }
            }
          }
        } catch {
          // Fall through to live GitHub API fetch if static snapshot is unavailable.
        }
      }

      let feeds = FALLBACK_DIRECTORY_TOOLS;
      try {
        const cfgResp = await fetch(TELEGRAM_ARTIFACT_NEWS_CONFIG_URL);
        if (cfgResp.ok) {
          feeds = selectDirectoryFeeds(await cfgResp.json());
        }
      } catch {
        // keep fallback directory list
      }

      const items = new Array(feeds.length);
      let resolvedCount = 0;
      let rateLimited = false;
      const CONCURRENCY = 5;
      const controller = typeof AbortController === "function" ? new AbortController() : null;
      let nextIdx = 0;

      const fetchOne = async (idx) => {
        const feed = feeds[idx];
        if (rateLimited) {
          items[idx] = formatToolDirectoryCardData(feed, null);
          return;
        }
        let rel = null;
        try {
          const ep = feed.include_prerelease
            ? `https://api.github.com/repos/${feed.repo}/releases?per_page=4`
            : `https://api.github.com/repos/${feed.repo}/releases/latest`;
          const fetchOpts = { headers: { Accept: "application/vnd.github+json" } };
          if (controller) fetchOpts.signal = controller.signal;
          const rResp = await fetch(ep, fetchOpts);
          if (rResp.status === 403) {
            const rem =
              rResp.headers && typeof rResp.headers.get === "function"
                ? rResp.headers.get("X-RateLimit-Remaining")
                : null;
            if (rem === "0") {
              rateLimited = true;
              if (controller) controller.abort();
            }
          } else if (rResp.ok) {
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
        if (rel) resolvedCount += 1;
        items[idx] = formatToolDirectoryCardData(feed, rel);
      };

      const workerCount = Math.min(CONCURRENCY, feeds.length);
      const workers = [];
      for (let w = 0; w < workerCount; w += 1) {
        workers.push(
          (async () => {
            while (nextIdx < feeds.length) {
              const i = nextIdx;
              nextIdx += 1;
              if (rateLimited) {
                items[i] = formatToolDirectoryCardData(feeds[i], null);
                continue;
              }
              await fetchOne(i);
            }
          })()
        );
      }
      await Promise.all(workers);

      const nowIso = new Date().toISOString();
      renderToolsDirectoryCards(items, nowIso);
      if (resolvedCount > 0 && !rateLimited) {
        toolsLoaded = true;
        try {
          window.localStorage.setItem(TOOLS_CACHE_KEY, JSON.stringify({ repo: ctx.getRepo(), ts: Date.now(), updatedIso: nowIso, items }));
        } catch {
          // ignore quota errors
        }
      } else if (rateLimited) {
        toolsLoaded = false;
        const st = document.getElementById("tools-status");
        if (st) {
          st.textContent =
            resolvedCount > 0
              ? `GitHub API rate limit reached after ${resolvedCount}/${items.length} tools — click Refresh Tools later to retry.`
              : "GitHub API rate limit reached — click Refresh Tools later to retry.";
        }
      } else {
        toolsLoaded = false;
        const st = document.getElementById("tools-status");
        if (st) st.textContent = "GitHub API rate limit or network error — click Refresh Tools to retry.";
      }
    } finally {
      toolsLoading = false;
    }
    }

    return {
      renderToolsDirectoryCards,
      loadToolsDirectory,
    };
  }

  return {
    initToolsCore,
    FALLBACK_DIRECTORY_TOOLS,
    selectDirectoryFeeds,
    _stripInlineRegexFlags,
    pickToolDownloadAsset,
    formatToolDirectoryCardData,
    normalizeSnapshotToolItem,
    createToolsDirectoryController,
  };
});
