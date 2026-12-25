/**
 * Build Command Composer and live Catalog (kernel trees + Kconfig bundles/presets) controller.
 */
(function (root, factory) {
  const api = factory(root);
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.KBHubModules = root.KBHubModules || {};
    root.KBHubModules.composer = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : window, function () {
  "use strict";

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

  function createComposerCatalogController(ctx) {
    let catalogLoaded = false;
    let catalogLoading = false;
    let loadedSourcesData = null;
    let loadedPresetsData = ctx.getFallbackPresets();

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
      const keys = (loadedSourcesData ? Object.keys(loadedSourcesData) : ctx.getFallbackSources())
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

    for (const [name, entry] of Object.entries(loadedPresetsData || ctx.getFallbackPresets())) {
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
    document.getElementById("composer-open-wf").href = `${ctx.getRepoUrl()}/actions/workflows/${wf}`;
    }

    function updateComposerCommand() {
    const wf = document.getElementById("cmp-workflow").value;
    const devEl = document.getElementById("cmp-device");
    const cmd = ctx.buildGhWorkflowCommand({
      workflow: wf,
      repo: ctx.getRepo(),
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
      ctx.copyText(document.getElementById("cmp-cmd-out").textContent, "gh workflow command");
    });
    document.getElementById("composer-reset").addEventListener("click", () => {
      document.getElementById("cmp-workflow").value = "build-aospa.yml";
      const devEl = document.getElementById("cmp-device");
      if (devEl) devEl.value = ctx.getFallbackDevices()[0] || "marble";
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
      ctx.showToast("Composer reset");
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
    head.appendChild(ctx.createButton("Copy", () => ctx.copyText(name, `preset '${name}'`)));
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
    const base = ctx.getConfigBaseUrl();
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
          toolchain: "llvm-slim-23.1.8",
        },
        melt: {
          display: "Melt",
          rom: "Pzqqt Melt (HyperOS, modules + DTB / menu)",
          repo: "Pzqqt/android_kernel_xiaomi_marble",
          ref: "melt-rebase-4LazyGoogle",
          toolchain: "llvm-slim-23.1.8",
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

    return {
      initComposer,
      loadCatalog,
    };
  }

  return {
    formatPresetSummary,
    createComposerCatalogController,
  };
});
