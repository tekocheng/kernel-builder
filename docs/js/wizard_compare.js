/**
 * Device Setup Wizard and side-by-side Release Compare helpers and UI controllers.
 */
(function (root, factory) {
  const api = factory(root);
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.KBHubModules = root.KBHubModules || {};
    root.KBHubModules.wizard = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : window, function () {
  "use strict";

  function _fallbackShQuote(val) {
    const s = String(val);
    if (/^[A-Za-z0-9._/@:+-]+$/.test(s)) return s;
    return `'${s.replace(/'/g, "'\\''")}'`;
  }

  let _core = {
    shQuote: _fallbackShQuote,
  };

  function initWizardCore(core) {
    if (core && typeof core === "object") _core = { ..._core, ...core };
  }

  function _shQuote(val) {
    return typeof _core.shQuote === "function" ? _core.shQuote(val) : _fallbackShQuote(val);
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
    const isNoMount = (name) => /^NoMount-/i.test(String(name || ""));
    const isKsuLkm = (name) => /^kernelsu-lkm-/i.test(String(name || ""));
    const zips = assets.filter((a) => a && /\.zip$/i.test(String(a.name || "")) && !isRestore(a.name));
    const imgs = assets.filter((a) => a && /\.img$/i.test(String(a.name || "")));
    const hasKsuLkm = zips.some((a) => isKsuLkm(a.name));
    const orderedZips = hasKsuLkm
      ? [...zips.filter((a) => !isNoMount(a.name)), ...zips.filter((a) => isNoMount(a.name))]
      : zips;
    if (preferredManager && preferredManager !== "Any" && preferredManager !== "All") {
      const mgrZip = orderedZips.find((a) => _core.matchManager(String(a.name || "").toLowerCase(), preferredManager));
      if (mgrZip) return mgrZip;
    }
    return orderedZips[0] || assets.find((a) => a && /\.zip$/i.test(String(a.name || ""))) || imgs[0] || null;
  }

  function detectInstallMethod(rel, primaryAsset) {
    const hay = _core.classifySourceText(rel || {});
    const assetName = String((primaryAsset && primaryAsset.name) || "").toLowerCase();
    const detectedSource = typeof _core.detectReleaseSourceLabel === "function"
      ? _core.detectReleaseSourceLabel(rel, typeof _core.parseAuditMarker === "function" ? _core.parseAuditMarker(rel && rel.body) : null)
      : "";
    const isLkm =
      detectedSource === "AOSPA LKM" ||
      assetName.includes("lkm") ||
      /^lkm-/i.test(String((rel && rel.tag_name) || ""));
    const isMenu = _core.matchManager(assetName || hay, "Menu") || assetName.includes("-menu");
    const isBootImg = /\.img$/i.test(assetName) && !assetName.endsWith(".zip");

    if (isLkm) {
      return {
        method: "aospa-lkm",
        title: "AOSPA Stock Kernel LKM Module",
        backupChecklist: [
          "Verify your running AOSPA kernel commit with `uname -r` — LKM modules require an exact vermagic/SHA match.",
          "Back up your stock `init_boot.img` (and `boot.img`) matching your current AOSPA build before patching.",
          "Note that `kernelsu-lkm-*.zip` is a module bundle, not a recovery-flashable AnyKernel3 ZIP.",
        ],
        steps: [
          "Download the matched `kernelsu-lkm-*.zip`, verify its SHA-256 checksum, and extract `kernelsu.ko`.",
          "Patch your stock `init_boot.img` via KernelSU Manager (select custom LKM / `kernelsu.ko`) or run `ksud boot-patch -b init_boot.img -m kernelsu.ko`.",
          "Flash the patched image in Fastboot mode (`fastboot flash init_boot patched_init_boot.img`) and run `fastboot reboot`.",
          "If using NoMount, install `NoMount-marble-*.zip` via KernelSU Manager -> Modules -> Install and reboot.",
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
          `Run \`fastboot flash boot ${_shQuote(primaryAsset ? primaryAsset.name : "boot.img")}\` followed by \`fastboot reboot\`.`,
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
      const marker = _core.parseAuditMarker(body);
      const srcLabel = _core.detectReleaseSourceLabel(rel, marker);
      const hay = _core.classifySourceText(rel);
      const fullHay = _core.classifyText(rel);
      const relUname = _core.parseUname(body);
      const relUnameInfo = parseWizardUname(relUname);
      const kmi = _core.parseKmiInfo(rel, marker);

      const romMatches =
        rom === "All" ||
        (srcLabel && srcLabel !== "Custom" ? srcLabel === rom : _core.matchSource(hay, rom));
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
        if (_core.matchManager(hay, manager)) {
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

      const verified = _core.parseVerifiedStamp(body);
      if (verified) {
        score += 35;
        reasons.push(verified.date ? `Verified on device (${verified.date})` : "Verified on device");
      }

      if (!rel.prerelease) score += 20;

      const primaryAsset = pickPrimaryAsset(rel, wantsMgr ? manager : "");
      const shaMap = _core.parseShaMap(body);
      const sha256 = primaryAsset && shaMap[primaryAsset.name] ? shaMap[primaryAsset.name] : "";
      const shaCommand =
        primaryAsset && sha256
          ? `printf '%s  %s\\n' ${_shQuote(sha256)} ${_shQuote(primaryAsset.name)} | sha256sum -c -`
          : primaryAsset
            ? `sha256sum ${_shQuote(primaryAsset.name)}`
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
    const metricsA = _core.parseBuildMetrics(relA || {});
    const metricsB = _core.parseBuildMetrics(relB || {});
    const unameA = _core.parseUname((relA && relA.body) || "");
    const unameB = _core.parseUname((relB && relB.body) || "");
    const kmiA = _core.parseKmiInfo(relA);
    const kmiB = _core.parseKmiInfo(relB);
    const dlA = _core.totalDownloads(relA || {});
    const dlB = _core.totalDownloads(relB || {});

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

    const badgesA = _core.parseFeatureBadges(relA || {}).map((b) => b.label);
    const badgesB = _core.parseFeatureBadges(relB || {}).map((b) => b.label);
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

  function createWizardCompareController(ctx) {
    function openCompareWithRelease(targetRel) {
    if (!targetRel || !targetRel.tag_name) return;
    const targetSrc = _core.detectReleaseSourceLabel(targetRel, _core.parseAuditMarker(targetRel.body || ""));
    const sameRom = ctx.getReleases().filter(
      (r) => r.tag_name !== targetRel.tag_name && _core.detectReleaseSourceLabel(r, _core.parseAuditMarker(r.body || "")) === targetSrc
    );
    const baseline = sameRom[0] || ctx.getReleases().find((r) => r.tag_name !== targetRel.tag_name) || targetRel;
    ctx.setCompareTagA(baseline.tag_name);
    ctx.setCompareTagB(targetRel.tag_name);
    populateCompareSelectors();
    ctx.switchTab("compare");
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
    if (!ctx.getReleasesLoaded()) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = ctx.getReleasesError()
        ? `Could not load releases (${ctx.getReleasesError()}).`
        : "Loading releases to compute compatibility recommendation...";
      out.appendChild(empty);
      return;
    }

    const rec = recommendWizardRelease(ctx.getReleases(), { device, rom, manager, uname: unameRaw });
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
      sizeEl.textContent = `${_core.fmtMiB(rec.primaryAsset.size)} · ${rec.primaryAsset.download_count || 0} downloads${rec.uname ? " · " + rec.uname : ""}`;
      info.appendChild(nameEl);
      info.appendChild(sizeEl);
      aRow.appendChild(info);

      const acts = document.createElement("div");
      acts.className = "asset-actions";
      acts.appendChild(ctx.createLink("Download", rec.primaryAsset.browser_download_url, true));
      acts.appendChild(ctx.createButton("QR", () => ctx.openQrModal(rec.primaryAsset.name, rec.primaryAsset.browser_download_url)));
      if (rec.sha256) {
        acts.appendChild(ctx.createButton("SHA-256", () => ctx.copyText(rec.sha256, "SHA-256")));
      }
      if (ctx.getReleases().length >= 2) {
        acts.appendChild(ctx.createButton("Compare", () => openCompareWithRelease(rec.release)));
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
      head.appendChild(ctx.createButton("Copy Verify Command", () => ctx.copyText(rec.shaCommand, "SHA-256 verify command")));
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
        leftTxt.textContent = `${alt.release.tag_name} · ${dStr}${alt.primaryAsset ? " · " + _core.fmtMiB(alt.primaryAsset.size) : ""}`;
        row.appendChild(leftTxt);

        const acts = document.createElement("div");
        acts.className = "asset-actions";
        if (alt.primaryAsset) {
          acts.appendChild(ctx.createLink("Download", alt.primaryAsset.browser_download_url));
        }
        acts.appendChild(
          ctx.createButton("Compare vs Best", () => {
            ctx.setCompareTagA(alt.release.tag_name);
            ctx.setCompareTagB(rec.release.tag_name);
            populateCompareSelectors();
            ctx.switchTab("compare");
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
      for (const dev of ctx.getFallbackDevices()) {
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
        document.getElementById("wiz-device").value = ctx.getFallbackDevices()[0] || "marble";
        document.getElementById("wiz-rom").value = "AOSPA";
        document.getElementById("wiz-manager").value = "Any";
        document.getElementById("wiz-uname").value = "";
        renderWizard();
        ctx.showToast("Wizard reset");
      });
    }
    }

    function populateCompareSelectors() {
    const selA = document.getElementById("cmp-rel-a");
    const selB = document.getElementById("cmp-rel-b");
    if (!selA || !selB) return;

    selA.textContent = "";
    selB.textContent = "";

    for (const rel of ctx.getReleases()) {
      const pubDate = (rel.published_at || rel.created_at || "").slice(0, 10);
      const src = _core.detectReleaseSourceLabel(rel, _core.parseAuditMarker(rel.body || ""));
      const label = `${rel.tag_name} (${src}${pubDate ? ", " + pubDate : ""})`;
      for (const sel of [selA, selB]) {
        const opt = document.createElement("option");
        opt.value = rel.tag_name;
        opt.textContent = label;
        sel.appendChild(opt);
      }
    }

    const tags = ctx.getReleases().map((r) => r.tag_name);
    if (!tags.length) return;
    if (!ctx.getCompareTagB() || !tags.includes(ctx.getCompareTagB())) ctx.setCompareTagB(tags[0]);
    if (!ctx.getCompareTagA() || !tags.includes(ctx.getCompareTagA())) ctx.setCompareTagA(tags[1] || tags[0]);
    selA.value = ctx.getCompareTagA();
    selB.value = ctx.getCompareTagB();
    }

    function renderCompare() {
    const out = document.getElementById("compare-result");
    if (!out) return;
    out.textContent = "";

    if (!ctx.getReleasesLoaded()) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = ctx.getReleasesError()
        ? `Could not load releases (${ctx.getReleasesError()}).`
        : "Loading releases for comparison...";
      out.appendChild(empty);
      return;
    }

    if (ctx.getReleases().length < 2) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "Publish at least 2 kernel releases to compare builds side by side.";
      out.appendChild(empty);
      return;
    }

    const relA = ctx.getReleases().find((r) => r.tag_name === ctx.getCompareTagA()) || ctx.getReleases()[1] || ctx.getReleases()[0];
    const relB = ctx.getReleases().find((r) => r.tag_name === ctx.getCompareTagB()) || ctx.getReleases()[0];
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
      _core.fmtDuration(diff.a.durationSeconds),
      _core.fmtDuration(diff.b.durationSeconds),
      diff.durationDeltaSec != null
        ? `${diff.durationDeltaSec >= 0 ? "+" : "-"}${_core.fmtDuration(Math.abs(diff.durationDeltaSec))}`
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
        ctx.setCompareTagA(selA.value);
        ctx.syncUrlState();
        renderCompare();
      });
    }
    if (selB) {
      selB.addEventListener("change", () => {
        ctx.setCompareTagB(selB.value);
        ctx.syncUrlState();
        renderCompare();
      });
    }
    const swapBtn = document.getElementById("cmp-swap-btn");
    if (swapBtn) {
      swapBtn.addEventListener("click", () => {
        const prevA = ctx.getCompareTagA();
        const prevB = ctx.getCompareTagB();
        ctx.setCompareTagA(prevB);
        ctx.setCompareTagB(prevA);
        if (selA) selA.value = ctx.getCompareTagA();
        if (selB) selB.value = ctx.getCompareTagB();
        ctx.syncUrlState();
        renderCompare();
      });
    }
    const shareBtn = document.getElementById("cmp-share-btn");
    if (shareBtn) {
      shareBtn.addEventListener("click", () => {
        ctx.syncUrlState();
        ctx.copyText(window.location.href, "release comparison link");
      });
    }
    }

    return {
      openCompareWithRelease,
      renderWizard,
      initWizard,
      populateCompareSelectors,
      renderCompare,
      initCompare,
    };
  }

  return {
    initWizardCore,
    parseWizardUname,
    formatKmiStatusLabel,
    pickPrimaryAsset,
    detectInstallMethod,
    recommendWizardRelease,
    formatSignedDelta,
    buildReleaseComparison,
    createWizardCompareController,
  };
});
