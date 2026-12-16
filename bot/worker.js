/**
 * kernel-builder Telegram Bot — Cloudflare Workers (zero dependencies, stateless).
 *
 * Triggers GitHub Actions kernel builds, checks live run status, and cancels runs
 * directly from Telegram via interactive inline buttons or quick slash commands.
 *
 * Required Worker Secrets / Variables:
 *   TELEGRAM_BOT_TOKEN      - Bot token from @BotFather (Secret)
 *   TELEGRAM_WEBHOOK_SECRET - Random secret passed to Telegram setWebhook (Secret)
 *   ALLOWED_USER_IDS        - Comma-separated numeric Telegram user IDs (Secret/Var)
 *   GH_TOKEN                - GitHub Fine-Grained PAT with Actions: Read & write + Contents: Read & write (for drafts, /news state, /verify, /yank) (Secret)
 * Optional Variables:
 *   GH_REPO                 - "owner/repo" (default: "tekocheng/kernel-builder")
 *   GH_REF                  - Branch to dispatch on (default: "main")
 *   NEWS_CRON_ENABLED       - Set to "false" to pause Worker Cron dispatch of news-feed.yml
 */

const DEFAULT_REPO = "tekocheng/kernel-builder";
const DEFAULT_REF = "main";
const USER_AGENT = "kernel-builder-tg-worker";

export const DEVICES = ["marble"];

export const AOSP_SOURCES = [
  "evolutionx",
  "pixelos",
  "lineage",
  "crdroid",
  "infinityx",
  "lunaris",
];

export const MANAGERS = [
  { bit: 1, key: "kernelsu", input: "build_kernelsu", label: "KSU" },
  { bit: 2, key: "kernelsu-next", input: "build_kernelsu_next", label: "KSU-Next" },
  { bit: 4, key: "sukisu-nova", input: "build_sukisu_nova", label: "SukiSU" },
  { bit: 8, key: "bakasu", input: "build_bakasu", label: "BakaSU" },
];
const MANAGER_MAX_MASK = MANAGERS.reduce((acc, m) => acc | m.bit, 0);
const MANAGER_BITS = new Set(MANAGERS.map((m) => m.bit));

export const KCONFIG_PRESETS = [
  { bit: 1, key: "bbr", label: "bbr" },
  { bit: 2, key: "ntsync", label: "ntsync" },
  { bit: 4, key: "mglru", label: "mglru" },
  { bit: 8, key: "ntfs3", label: "ntfs3" },
];

export const TOOLCHAINS_PZQQT = [
  "llvm-slim-23.1.7",
  "android-r510928",
  "android-r596125",
  "android-r614150",
  "llvm-23.1.7",
];

export const TOOLCHAINS_STANDARD = ["auto", ...TOOLCHAINS_PZQQT];

export const LKM_BRANCHES = ["calcite", "beryl", "vauxite"];
export const LKM_VARIANTS = [
  "KernelSU-Official",
  "KernelSU-Next",
  "SukiSU-Nova",
  "BakaSU",
  "KOWX712",
  "NoMount-only",
  "All",
];

const BUILD_WORKFLOW_NAMES = new Set([
  "Build Kernel AOSPA",
  "Build AOSPA LKM",
  "Build Kernel AOSP",
  "Build Kernel Custom",
  "Build Kernel Bouquet / Melt",
  "Smart Auto-Build",
  "Fast Dry-Run (Patch & Config Check)",
  "Reproduce Build",
  "Auto-Retry Watcher",
]);

export const BUILD_PRESETS = [
  {
    id: "aospa-daily",
    label: "AOSPA Daily",
    summary: "AOSPA | KSU-Next | SUSFS latest | ThinLTO | ntsync",
    workflow: "build-aospa.yml",
    inputs: {
      device: "marble",
      build_kernelsu: "false",
      build_kernelsu_next: "true",
      build_sukisu_nova: "false",
      build_bakasu: "false",
      susfs: "latest",
      nomount: "none",
      droidspaces: "false",
      extra_kconfig: "ntsync",
      lto: "thin",
      uname_hash: "true",
      build_scope: "image-only",
      post_boot_tweaks: "false",
      draft_release: "false",
    },
  },
  {
    id: "aospa-gaming",
    label: "AOSPA Gaming",
    summary: "AOSPA | KSU-Next | SUSFS stable | NoMount | Droidspaces | Full LTO | ntsync, mglru",
    workflow: "build-aospa.yml",
    inputs: {
      device: "marble",
      build_kernelsu: "false",
      build_kernelsu_next: "true",
      build_sukisu_nova: "false",
      build_bakasu: "false",
      susfs: "stable",
      nomount: "stable",
      droidspaces: "true",
      extra_kconfig: "ntsync, mglru",
      lto: "full",
      uname_hash: "true",
      build_scope: "image-only",
      post_boot_tweaks: "false",
      draft_release: "false",
    },
  },
  {
    id: "aospa-multi",
    label: "AOSPA Multi",
    summary: "AOSPA | KSU + KSU-Next + SukiSU | SUSFS latest | Menu | ntsync",
    workflow: "build-aospa.yml",
    inputs: {
      device: "marble",
      build_kernelsu: "true",
      build_kernelsu_next: "true",
      build_sukisu_nova: "true",
      build_bakasu: "false",
      susfs: "latest",
      nomount: "none",
      droidspaces: "false",
      extra_kconfig: "ntsync",
      lto: "thin",
      uname_hash: "true",
      build_scope: "image-menu",
      post_boot_tweaks: "false",
      draft_release: "false",
    },
  },
  {
    id: "evox-daily",
    label: "EvoX Daily",
    summary: "Evolution X | KSU-Next | SUSFS latest | Menu | ntsync",
    workflow: "build-aosp.yml",
    inputs: {
      device: "marble",
      kernel_source: "evolutionx",
      build_kernelsu: "false",
      build_kernelsu_next: "true",
      build_sukisu_nova: "false",
      build_bakasu: "false",
      susfs: "latest",
      nomount: "none",
      droidspaces: "false",
      extra_kconfig: "ntsync",
      lto: "thin",
      uname_hash: "true",
      build_scope: "image-menu",
      post_boot_tweaks: "false",
      draft_release: "false",
    },
  },
  {
    id: "los-daily",
    label: "Lineage Daily",
    summary: "LineageOS | KSU-Next | SUSFS latest | Menu | ntsync",
    workflow: "build-aosp.yml",
    inputs: {
      device: "marble",
      kernel_source: "lineage",
      build_kernelsu: "false",
      build_kernelsu_next: "true",
      build_sukisu_nova: "false",
      build_bakasu: "false",
      susfs: "latest",
      nomount: "none",
      droidspaces: "false",
      extra_kconfig: "ntsync",
      lto: "thin",
      uname_hash: "true",
      build_scope: "image-menu",
      post_boot_tweaks: "false",
      draft_release: "false",
    },
  },
  {
    id: "melt-daily",
    label: "Melt Daily",
    summary: "Melt (HyperOS) | KernelSU | SUSFS latest | ntsync",
    workflow: "build-pzqqt.yml",
    inputs: {
      variant: "melt",
      susfs: "latest",
      uname_hash: "true",
      extra_kconfig: "ntsync",
      draft_release: "false",
    },
  },
  {
    id: "bouquet-daily",
    label: "Bouquet Daily",
    summary: "Bouquet (AOSP) | KernelSU | SUSFS latest",
    workflow: "build-pzqqt.yml",
    inputs: {
      variant: "bouquet",
      susfs: "latest",
      uname_hash: "true",
      extra_kconfig: "",
      draft_release: "false",
    },
  },
];

export function getBuildPreset(id) {
  const key = String(id || "").trim().toLowerCase();
  return BUILD_PRESETS.find((p) => p.id === key) || null;
}

export function renderPresetsMenu() {
  const lines = ["Build Presets", ""];
  for (const p of BUILD_PRESETS) {
    lines.push(`- ${p.id}: ${p.summary}`);
  }
  const rows = [];
  for (let i = 0; i < BUILD_PRESETS.length; i += 2) {
    const pair = BUILD_PRESETS.slice(i, i + 2).map((p) => ({
      text: p.label,
      callback_data: `preset:ask:${p.id}`,
    }));
    rows.push(pair);
  }
  rows.push([{ text: "Menu", callback_data: "menu:root" }]);
  return {
    text: lines.join("\n"),
    reply_markup: { inline_keyboard: rows },
  };
}

export function renderPresetConfirm(presetId) {
  const preset = getBuildPreset(presetId);
  if (!preset) return null;
  const activeInputs = Object.entries(preset.inputs)
    .filter(([, val]) => val !== "" && val !== "false")
    .map(([key, val]) => `${key}=${val}`);
  return {
    text: [
      `Confirm Preset: ${preset.label}`,
      `Workflow: ${preset.workflow}`,
      `Profile: ${preset.summary}`,
      `Inputs: ${activeInputs.join(", ")}`,
    ].join("\n"),
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Confirm & Start", callback_data: `preset:go:${preset.id}` },
          { text: "Back", callback_data: "presets:list" },
        ],
        [{ text: "Menu", callback_data: "menu:root" }],
      ],
    },
  };
}

export const OPS_ACTIONS = [
  {
    id: "check-updates",
    label: "Check Updates",
    summary: "Check SUSFS commits, upstream kernels, toolchains, and patch conflicts",
    workflow: "check-updates.yml",
    inputs: {
      notify_always: "true",
      create_pr: "true",
      check_upstream: "true",
      check_patches: "true",
    },
  },
  {
    id: "auto-build",
    label: "Smart Auto-Build",
    summary: "Run Smart Auto-Build check for AOSPA (draft release, skip if unchanged)",
    workflow: "auto-build.yml",
    inputs: {
      device: "marble",
      kernel_source: "aospa-shadedark",
      manager: "kernelsu-next",
      susfs: "stable",
      nomount: "none",
      droidspaces: "false",
      extra_kconfig: "",
      lto: "thin",
      uname_hash: "true",
      build_boot_img: "false",
      post_boot_tweaks: "false",
      publish_release: "false",
      force_build: "false",
    },
  },
  {
    id: "cleanup-dry",
    label: "Cleanup (Dry-Run)",
    summary: "Preview old workflow runs and stale ccache entries without deleting",
    workflow: "cleanup.yml",
    inputs: {
      keep_latest: "0",
      dry_run: "true",
      prune_ccache: "true",
    },
  },
  {
    id: "cleanup",
    label: "Cleanup Runs",
    summary: "Delete finished workflow runs and prune stale ccache entries",
    workflow: "cleanup.yml",
    inputs: {
      keep_latest: "0",
      dry_run: "false",
      prune_ccache: "true",
    },
  },
  {
    id: "clean-releases-dry",
    label: "Clean Rel (Dry-Run)",
    summary: "Preview deleting old releases while keeping latest per ROM & melt-seed",
    workflow: "clean-releases.yml",
    inputs: {
      mode: "per-source",
      keep_count: "1",
      include_drafts: "false",
      keep_tags: "false",
      extra_protected_tags: "",
      dry_run: "true",
    },
  },
  {
    id: "clean-releases",
    label: "Clean Rel (Latest/ROM)",
    summary: "Delete old releases & tags, keeping only latest per ROM/source & melt-seed",
    workflow: "clean-releases.yml",
    inputs: {
      mode: "per-source",
      keep_count: "1",
      include_drafts: "false",
      keep_tags: "false",
      extra_protected_tags: "",
      dry_run: "false",
    },
  },
  {
    id: "clean-releases-global",
    label: "Clean Rel (1 Latest)",
    summary: "Delete ALL old releases & tags except 1 global Latest release & melt-seed",
    workflow: "clean-releases.yml",
    inputs: {
      mode: "global-latest",
      keep_count: "1",
      include_drafts: "false",
      keep_tags: "false",
      extra_protected_tags: "",
      dry_run: "false",
    },
  },
  {
    id: "digest-admin",
    label: "Digest (Admin)",
    summary: "Send 7-day upstream digest to private admin chat only",
    workflow: "weekly-digest.yml",
    inputs: {
      days: "7",
      target: "admin",
      dry_run: "false",
    },
  },
  {
    id: "digest-channel",
    label: "Digest (Channel)",
    summary: "Publish 7-day upstream digest to public Telegram channel",
    workflow: "weekly-digest.yml",
    inputs: {
      days: "7",
      target: "channel",
      dry_run: "false",
    },
  },
  {
    id: "channel-refresh-index",
    label: "Channel Refresh Index",
    summary: "Rebuild and update the live pinned Latest Releases Index in place",
    workflow: "channel-manager.yml",
    inputs: {
      action: "refresh-index",
      tag: "",
      note: "",
      clear_note: "false",
      slot: "",
      dry_run: "false",
    },
  },
  {
    id: "channel-repin-index",
    label: "Channel Re-Pin Index",
    summary: "Refresh and re-pin the Latest Releases Index message in the public channel",
    workflow: "channel-manager.yml",
    inputs: {
      action: "repin-index",
      tag: "",
      note: "",
      clear_note: "false",
      slot: "",
      dry_run: "false",
    },
  },
  {
    id: "preflight",
    label: "Pre-Flight Guard",
    summary: "Fast ~20s patch, SUSFS & Kconfig conflict check (evolutionx)",
    workflow: "preflight.yml",
    inputs: {
      device: "marble",
      kernel_source: "evolutionx",
      source_ref: "",
      susfs: "latest",
      extra_kconfig: "",
      notify_telegram: "true",
    },
  },
  {
    id: "news-check",
    label: "News Check",
    summary: "Poll curated news feeds and publish new updates to Telegram news channel",
    workflow: "news-feed.yml",
    inputs: {
      action: "poll",
      feed_id: "",
      dry_run: "false",
      force_post: "false",
      seed_only: "false",
    },
  },
  {
    id: "news-dry",
    label: "News (Dry-Run)",
    summary: "Preview upstream news feed items in Step Summary without posting",
    workflow: "news-feed.yml",
    inputs: {
      action: "poll",
      feed_id: "",
      dry_run: "true",
      force_post: "false",
      seed_only: "false",
    },
  },
  {
    id: "news-directory",
    label: "News Directory",
    summary: "Refresh and sync pinned Latest APK & Tools Directory in channel",
    workflow: "news-feed.yml",
    inputs: {
      action: "refresh-directory",
      feed_id: "",
      dry_run: "false",
      force_post: "false",
      seed_only: "false",
    },
  },
  {
    id: "state-backup",
    label: "State Backup",
    summary: "Export internal draft states (telegram-news-state & channel-state) with SHA-256",
    workflow: "state-backup.yml",
    inputs: {
      action: "backup",
      backup_run_id: "",
      scope: "all",
      dry_run: "false",
    },
  },
];

export const HEALTH_WORKFLOW_NAMES = [
  "Smart Auto-Build",
  "Check SUSFS Stable Updates",
  "Weekly Upstream Digest",
  "Telegram News Feed",
  "State Backup & Restore",
  "Cleanup runs & stale caches",
  "Deploy Telegram Bot",
  "Validate Builder",
];

export function getOpsAction(id) {
  const key = String(id || "").trim().toLowerCase();
  return OPS_ACTIONS.find((op) => op.id === key) || null;
}

export function renderOpsMenu() {
  const lines = ["Maintenance Operations", ""];
  for (const op of OPS_ACTIONS) {
    lines.push(`- ${op.id}: ${op.summary}`);
  }
  const rows = [];
  for (let i = 0; i < OPS_ACTIONS.length; i += 2) {
    rows.push(
      OPS_ACTIONS.slice(i, i + 2).map((op) => ({
        text: op.label,
        callback_data: `ops:ask:${op.id}`,
      }))
    );
  }
  rows.push([
    { text: "Health", callback_data: "health:refresh" },
    { text: "Menu", callback_data: "menu:root" },
  ]);
  return {
    text: lines.join("\n"),
    reply_markup: { inline_keyboard: rows },
  };
}

export function renderOpsConfirm(opId) {
  const op = getOpsAction(opId);
  if (!op) return null;
  const activeInputs = Object.entries(op.inputs)
    .filter(([, val]) => val !== "")
    .map(([key, val]) => `${key}=${val}`);
  return {
    text: [
      `Confirm Operation: ${op.label}`,
      `Workflow: ${op.workflow}`,
      `Action: ${op.summary}`,
      `Inputs: ${activeInputs.join(", ")}`,
    ].join("\n"),
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Confirm & Run", callback_data: `ops:go:${op.id}` },
          { text: "Back", callback_data: "ops:list" },
        ],
        [{ text: "Menu", callback_data: "menu:root" }],
      ],
    },
  };
}

function healthStatusTag(run) {
  if (!run) return "NONE";
  if (run.status === "in_progress") return "RUNNING";
  if (run.status === "queued" || run.status === "waiting" || run.status === "pending") return "QUEUED";
  if (run.conclusion === "success") return "OK";
  if (run.conclusion === "failure") return "FAIL";
  if (run.conclusion === "cancelled") return "CANCELLED";
  return String(run.conclusion || run.status || "UNKNOWN").toUpperCase();
}

export function parseTokenExpiryHeader(rawHeader, nowMs = Date.now()) {
  const raw = String(rawHeader || "").trim();
  if (!raw) return null;
  let norm = raw;
  const ghMatch = raw.match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})\s*UTC$/i);
  if (ghMatch) {
    norm = `${ghMatch[1]}T${ghMatch[2]}Z`;
  }
  const ts = Date.parse(norm);
  if (!Number.isFinite(ts)) return null;
  const daysLeft = Math.floor((ts - nowMs) / 86400000);
  const status = daysLeft < 0 ? "expired" : daysLeft <= 14 ? "expiring" : "ok";
  return {
    raw,
    isoDate: new Date(ts).toISOString().slice(0, 10),
    daysLeft,
    status,
  };
}

export function summarizeHealth(runs, rateLimit, repo, tokenExpiry = null) {
  const list = Array.isArray(runs) ? runs : [];
  const latestByName = new Map();
  for (const run of list) {
    if (!run || !run.name || latestByName.has(run.name)) continue;
    latestByName.set(run.name, run);
  }
  const lines = [`<b>System Health</b> (${escapeHtml(repo)})`, ""];
  for (const wfName of HEALTH_WORKFLOW_NAMES) {
    const run = latestByName.get(wfName);
    const tag = healthStatusTag(run);
    if (run) {
      const when = String(run.updated_at || run.created_at || "").replace("T", " ").slice(0, 16) || "-";
      lines.push(`- <b>${escapeHtml(wfName)}</b>: <code>${escapeHtml(tag)}</code> (#${escapeHtml(run.run_number)}, ${escapeHtml(when)} UTC)`);
    } else {
      lines.push(`- <b>${escapeHtml(wfName)}</b>: <code>NONE</code>`);
    }
  }
  const core = rateLimit && rateLimit.resources && rateLimit.resources.core ? rateLimit.resources.core : null;
  lines.push("");
  if (core && typeof core.remaining === "number" && typeof core.limit === "number") {
    const resetUtc = core.reset ? new Date(core.reset * 1000).toISOString().slice(11, 16) + " UTC" : "-";
    lines.push(`GitHub API Core: <code>${core.remaining}/${core.limit}</code> (resets ${escapeHtml(resetUtc)})`);
  } else {
    lines.push("GitHub API Core: unavailable");
  }
  if (tokenExpiry && tokenExpiry.isoDate) {
    const tag =
      tokenExpiry.status === "expired"
        ? `EXPIRED (${tokenExpiry.isoDate})`
        : tokenExpiry.status === "expiring"
          ? `EXPIRING in ${tokenExpiry.daysLeft}d (${tokenExpiry.isoDate})`
          : `${tokenExpiry.daysLeft}d left (${tokenExpiry.isoDate})`;
    lines.push(`GH_TOKEN Expiry: <code>${escapeHtml(tag)}</code>`);
  }
  return {
    text: lines.join("\n"),
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Refresh", callback_data: "health:refresh" },
          { text: "Ops", callback_data: "ops:list" },
          { text: "Menu", callback_data: "menu:root" },
        ],
      ],
    },
  };
}

async function renderHealthMessage(env) {
  const repo = repoFromEnv(env);
  const [runsRes, rateRes] = await Promise.all([
    ghFetch(env, `/repos/${repo}/actions/runs?per_page=50`),
    ghFetch(env, "/rate_limit").catch(() => null),
  ]);
  if (!runsRes.ok) {
    return {
      text: `Failed to fetch workflow health (HTTP ${runsRes.status}).`,
      reply_markup: {
        inline_keyboard: [[{ text: "Retry", callback_data: "health:refresh" }]],
      },
    };
  }
  const expHdr =
    (runsRes.headers && runsRes.headers.get("github-authentication-token-expiration")) ||
    (rateRes && rateRes.headers && rateRes.headers.get("github-authentication-token-expiration")) ||
    "";
  const tokenExpiry = parseTokenExpiryHeader(expHdr);
  const runsData = await runsRes.json();
  const rateData = rateRes && rateRes.ok ? await rateRes.json().catch(() => null) : null;
  return summarizeHealth(runsData.workflow_runs || [], rateData, repo, tokenExpiry);
}

function fmtDuration(startIso, endIso) {
  if (!startIso || !endIso) return "";
  const ms = Date.parse(endIso) - Date.parse(startIso);
  if (!Number.isFinite(ms) || ms < 0) return "";
  const sec = Math.round(ms / 1000);
  if (sec < 60) return `${sec}s`;
  const mins = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${mins}m ${rem}s`;
}

export function summarizeRunLogs(run, jobs, annotationsByJobId, repo) {
  const runUrl = String((run && run.html_url) || `https://github.com/${repo}/actions/runs/${run && run.id ? run.id : ""}`);
  const state = run && run.status === "completed" ? (run.conclusion || "completed") : ((run && run.status) || "unknown");
  const when = String((run && (run.updated_at || run.created_at)) || "").replace("T", " ").slice(0, 16) || "-";
  const lines = [
    `<b>Run Diagnostics</b> — <a href="${escapeHtml(runUrl)}">${escapeHtml((run && run.name) || "Workflow")} #${escapeHtml((run && run.run_number) || "?")}</a>`,
    `Run ID: <code>${escapeHtml(run && run.id)}</code> | State: <code>${escapeHtml(state)}</code> | ${escapeHtml(when)} UTC`,
    "",
  ];

  const jobList = Array.isArray(jobs) ? jobs : [];
  const failedJobs = jobList.filter((j) => j && (j.conclusion === "failure" || j.conclusion === "timed_out"));

  if (jobList.length === 0) {
    lines.push("No job details available for this run.");
  } else if (failedJobs.length === 0) {
    lines.push("No failed jobs in this run:");
    for (const j of jobList.slice(0, 8)) {
      const dur = fmtDuration(j.started_at, j.completed_at);
      const durText = dur ? ` (${dur})` : "";
      lines.push(`- ${escapeHtml(j.name)}: <code>${escapeHtml(j.conclusion || j.status || "unknown")}</code>${escapeHtml(durText)}`);
    }
  } else {
    for (const job of failedJobs.slice(0, 4)) {
      const dur = fmtDuration(job.started_at, job.completed_at);
      const durText = dur ? ` (${dur})` : "";
      lines.push(`<b>Job: ${escapeHtml(job.name)}</b> — <code>${escapeHtml(job.conclusion)}</code>${escapeHtml(durText)}`);
      const steps = Array.isArray(job.steps) ? job.steps : [];
      const badSteps = steps.filter((s) => s && (s.conclusion === "failure" || s.conclusion === "timed_out"));
      if (badSteps.length > 0) {
        for (const st of badSteps.slice(0, 3)) {
          lines.push(`  Step #${escapeHtml(st.number)}: ${escapeHtml(st.name)}`);
        }
      } else {
        lines.push("  Failed step not reported by API.");
      }

      const anns = (annotationsByJobId && annotationsByJobId[String(job.id)]) || [];
      const failAnns = anns.filter((a) => a && a.message && a.annotation_level === "failure");
      const nonExit = failAnns.filter((a) => !/^Process completed with exit code \d+\.?$/i.test(String(a.message).trim()));
      const picked = (nonExit.length > 0 ? nonExit : failAnns).slice(0, 3);
      for (const ann of picked) {
        const msg = String(ann.message).replace(/\s+/g, " ").trim().slice(0, 220);
        lines.push(`  Error: <code>${escapeHtml(msg)}</code>`);
      }
      lines.push("");
    }
    if (failedJobs.length > 4) {
      lines.push(`...and ${failedJobs.length - 4} more failed job(s).`);
    }
  }

  const joined = lines.join("\n").trim();
  let text = joined;
  if (joined.length > 3900) {
    const kept = [];
    let used = 0;
    for (const ln of lines) {
      const cost = ln.length + (kept.length > 0 ? 1 : 0);
      if (used + cost > 3860) break;
      kept.push(ln);
      used += cost;
    }
    if (kept.length === 0) {
      kept.push(escapeHtml(String(run.name || "Workflow Run").slice(0, 120)));
    }
    kept.push("...(truncated)");
    text = kept.join("\n");
  }

  return {
    text,
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Refresh", callback_data: `logs:${run.id}` },
          { text: "Open Run", url: runUrl },
        ],
        [
          { text: "Status", callback_data: "status:refresh" },
          { text: "Menu", callback_data: "menu:root" },
        ],
      ],
    },
  };
}

async function renderLogsMessage(env, runIdArg = "") {
  const repo = repoFromEnv(env);
  const cleanId = String(runIdArg || "").trim();
  let run = null;

  if (cleanId) {
    if (!/^\d+$/.test(cleanId)) {
      return { text: "Format: /logs [run_id] (numeric run ID, or omit to inspect the latest failed run)." };
    }
    const runRes = await ghFetch(env, `/repos/${repo}/actions/runs/${encodeURIComponent(cleanId)}`);
    if (!runRes.ok) {
      return { text: `Failed to fetch run #${cleanId} (HTTP ${runRes.status}).` };
    }
    run = await runRes.json();
  } else {
    const listRes = await ghFetch(env, `/repos/${repo}/actions/runs?per_page=30&status=completed`);
    if (!listRes.ok) {
      return { text: `Failed to fetch recent workflow runs (HTTP ${listRes.status}).` };
    }
    const listData = await listRes.json();
    const allRuns = Array.isArray(listData.workflow_runs) ? listData.workflow_runs : [];
    run = allRuns.find((r) => r && (r.conclusion === "failure" || r.conclusion === "timed_out")) || null;
    if (!run) {
      return {
        text: `No recent failed workflow runs found in ${repo}.`,
        reply_markup: {
          inline_keyboard: [
            [
              { text: "Status", callback_data: "status:refresh" },
              { text: "Menu", callback_data: "menu:root" },
            ],
          ],
        },
      };
    }
  }

  const jobsRes = await ghFetch(env, `/repos/${repo}/actions/runs/${encodeURIComponent(run.id)}/jobs?per_page=50`);
  if (!jobsRes.ok) {
    return { text: `Failed to fetch jobs for run #${run.id} (HTTP ${jobsRes.status}).` };
  }
  const jobsData = await jobsRes.json();
  const jobs = Array.isArray(jobsData.jobs) ? jobsData.jobs : [];
  const failedJobs = jobs.filter((j) => j && (j.conclusion === "failure" || j.conclusion === "timed_out")).slice(0, 3);

  const annotationsByJobId = {};
  if (failedJobs.length > 0) {
    await Promise.all(
      failedJobs.map(async (job) => {
        try {
          const annRes = await ghFetch(env, `/repos/${repo}/check-runs/${encodeURIComponent(job.id)}/annotations?per_page=20`);
          if (annRes.ok) {
            const anns = await annRes.json();
            if (Array.isArray(anns)) annotationsByJobId[String(job.id)] = anns;
          }
        } catch {
          // Optional: Checks permission may not be granted on the PAT.
        }
      })
    );
  }

  return summarizeRunLogs(run, jobs, annotationsByJobId, repo);
}

const SUSFS_CODES = { l: "latest", s: "stable", n: "none" };
const NOMOUNT_CODES = { n: "none", s: "stable", d: "dev" };
const LTO_CODES = { t: "thin", f: "full", n: "none" };
const SCOPE_CODES = { i: "image-only", f: "full", m: "image-menu" };
const PZQQT_VARIANTS = { b: "bouquet", m: "melt" };

const SUSFS_ORDER = ["l", "s", "n"];
const NOMOUNT_ORDER = ["n", "s", "d"];
const LTO_ORDER = ["t", "f", "n"];
const SCOPE_ORDER = ["i", "f", "m"];

function nextIn(order, current) {
  const idx = order.indexOf(current);
  return order[(idx + 1) % order.length];
}

function timingSafeEqual(a, b) {
  const sa = String(a || "");
  const sb = String(b || "");
  if (!sa || sa.length !== sb.length) return false;
  let diff = 0;
  for (let i = 0; i < sa.length; i++) {
    diff |= sa.charCodeAt(i) ^ sb.charCodeAt(i);
  }
  return diff === 0;
}

export function verifyWebhookSecret(request, env) {
  const expected = String(env.TELEGRAM_WEBHOOK_SECRET || "").trim();
  if (!expected) return false;
  const provided = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
  return timingSafeEqual(provided, expected);
}

export function getAllowedUserIds(env) {
  const raw = String((env && env.ALLOWED_USER_IDS) || "").trim();
  if (!raw) return [];
  return raw
    .split(/[\s,;]+/)
    .map((s) => s.trim())
    .filter((s) => /^\d+$/.test(s));
}

export function isAllowedUser(userId, env) {
  if (userId === undefined || userId === null) return false;
  const target = String(userId).trim();
  if (!/^\d+$/.test(target)) return false;
  return getAllowedUserIds(env).includes(target);
}

function defaultState(kind) {
  if (kind === "p") {
    return { kind: "p", m: 1, s: "l", nm: "n", d: 0, l: "t", sc: "i", h: 1, dr: 0, tw: 0, k: 0 };
  }
  if (kind === "a") {
    return { kind: "a", src: 0, m: 1, s: "l", nm: "n", d: 0, l: "t", sc: "m", h: 1, dr: 0, tw: 0, k: 0 };
  }
  if (kind === "l") {
    return { kind: "l", br: 0, vr: 0, nm: 1, dr: 0 };
  }
  return { kind: "z", v: "m", s: "l", h: 1, dr: 0, k: 0 };
}

export function encodeState(st, action = "") {
  const twSuffix = st.tw ? "1" : "";
  let base;
  if (st.kind === "p") {
    base = `p:${st.m}:${st.s}${st.nm}${st.d}${st.l}${st.sc}${st.h}${st.dr}${twSuffix}:${st.k}`;
  } else if (st.kind === "a") {
    base = `a:${st.src}:${st.m}:${st.s}${st.nm}${st.d}${st.l}${st.sc}${st.h}${st.dr}${twSuffix}:${st.k}`;
  } else if (st.kind === "l") {
    base = `l:${st.br}:${st.vr}:${st.nm ? 1 : 0}${st.dr ? 1 : 0}`;
  } else {
    base = `z:${st.v}${st.s}${st.h}${st.dr}:${st.k}`;
  }
  return action ? `${base}:${action}` : base;
}

export function decodeState(data) {
  const parts = String(data || "").split(":");
  const kind = parts[0];
  if (kind === "p" && parts.length >= 4) {
    const m = Number.parseInt(parts[1], 10);
    const f = parts[2];
    const k = Number.parseInt(parts[3], 10);
    if (!Number.isInteger(m) || m < 1 || m > MANAGER_MAX_MASK || (f.length !== 7 && f.length !== 8)) return null;
    if (!Number.isInteger(k) || k < 0 || k > 15) return null;
    const [s, nm, d, l, sc, h, dr, tw = "0"] = f;
    if (!SUSFS_CODES[s] || !NOMOUNT_CODES[nm] || !LTO_CODES[l] || !SCOPE_CODES[sc]) return null;
    return {
      state: { kind: "p", m, s, nm, d: d === "1" ? 1 : 0, l, sc, h: h === "0" ? 0 : 1, dr: dr === "1" ? 1 : 0, tw: tw === "1" ? 1 : 0, k },
      action: parts[4] || "",
    };
  }
  if (kind === "a" && parts.length >= 5) {
    const src = Number.parseInt(parts[1], 10);
    const m = Number.parseInt(parts[2], 10);
    const f = parts[3];
    const k = Number.parseInt(parts[4], 10);
    if (!Number.isInteger(src) || src < 0 || src >= AOSP_SOURCES.length) return null;
    if (!Number.isInteger(m) || m < 1 || m > MANAGER_MAX_MASK || (f.length !== 7 && f.length !== 8)) return null;
    if (!Number.isInteger(k) || k < 0 || k > 15) return null;
    const [s, nm, d, l, sc, h, dr, tw = "0"] = f;
    if (!SUSFS_CODES[s] || !NOMOUNT_CODES[nm] || !LTO_CODES[l] || !SCOPE_CODES[sc]) return null;
    return {
      state: { kind: "a", src, m, s, nm, d: d === "1" ? 1 : 0, l, sc, h: h === "0" ? 0 : 1, dr: dr === "1" ? 1 : 0, tw: tw === "1" ? 1 : 0, k },
      action: parts[5] || "",
    };
  }
  if (kind === "l" && parts.length >= 4) {
    const br = Number.parseInt(parts[1], 10);
    const vr = Number.parseInt(parts[2], 10);
    const f = parts[3];
    if (!Number.isInteger(br) || br < 0 || br >= LKM_BRANCHES.length) return null;
    if (!Number.isInteger(vr) || vr < 0 || vr >= LKM_VARIANTS.length) return null;
    if (f.length !== 2) return null;
    const [nm, dr] = f;
    return {
      state: { kind: "l", br, vr, nm: nm === "0" ? 0 : 1, dr: dr === "1" ? 1 : 0 },
      action: parts[4] || "",
    };
  }
  if (kind === "z" && parts.length >= 3) {
    const f = parts[1];
    const k = Number.parseInt(parts[2], 10);
    if ((f.length !== 4 && f.length !== 5) || !Number.isInteger(k) || k < 0 || k > 15) return null;
    const [v, s, h, dr] = f;
    if (!PZQQT_VARIANTS[v] || !SUSFS_CODES[s]) return null;
    return {
      state: { kind: "z", v, s, h: h === "0" ? 0 : 1, dr: dr === "1" ? 1 : 0, k },
      action: parts[3] || "",
    };
  }
  return null;
}

export function applyStateAction(st, action) {
  const next = { ...st };
  if (next.kind === "l") {
    if (action === "br") {
      next.br = (next.br + 1) % LKM_BRANCHES.length;
    } else if (action === "vr") {
      next.vr = (next.vr + 1) % LKM_VARIANTS.length;
      if (LKM_VARIANTS[next.vr] === "NoMount-only") next.nm = 1;
    } else if (action === "nm") {
      if (LKM_VARIANTS[next.vr] === "NoMount-only") {
        next.nm = 1;
      } else {
        next.nm = next.nm ? 0 : 1;
      }
    } else if (action === "dr") {
      next.dr = next.dr ? 0 : 1;
    }
    return next;
  }
  if (action.startsWith("m")) {
    const bit = Number.parseInt(action.slice(1), 10);
    if (MANAGER_BITS.has(bit)) {
      const toggled = next.m ^ bit;
      if (toggled !== 0) next.m = toggled;
    }
  } else if (action.startsWith("k")) {
    const bit = Number.parseInt(action.slice(1), 10);
    if ([1, 2, 4, 8].includes(bit)) next.k ^= bit;
  } else if (action === "src" && next.kind === "a") {
    next.src = (next.src + 1) % AOSP_SOURCES.length;
  } else if (action === "v" && next.kind === "z") {
    next.v = next.v === "m" ? "b" : "m";
  } else if (action === "s") {
    next.s = nextIn(SUSFS_ORDER, next.s);
  } else if (action === "nm" && next.kind !== "z") {
    next.nm = nextIn(NOMOUNT_ORDER, next.nm);
  } else if (action === "d" && next.kind !== "z") {
    next.d = next.d ? 0 : 1;
  } else if (action === "l" && next.kind !== "z") {
    next.l = nextIn(LTO_ORDER, next.l);
  } else if (action === "sc" && next.kind !== "z") {
    next.sc = nextIn(SCOPE_ORDER, next.sc);
  } else if (action === "h") {
    next.h = next.h ? 0 : 1;
  } else if (action === "dr") {
    next.dr = next.dr ? 0 : 1;
  } else if (action === "tw" && next.kind !== "z") {
    next.tw = next.tw ? 0 : 1;
  }
  return next;
}

function extraKconfigFromMask(mask) {
  return KCONFIG_PRESETS.filter((p) => (mask & p.bit) !== 0)
    .map((p) => p.key)
    .join(", ");
}

function managersFromMask(mask) {
  return MANAGERS.filter((m) => (mask & m.bit) !== 0).map((m) => m.key);
}

export function buildWorkflowPayload(st, overrides = {}) {
  const extraKconfig =
    overrides.extra_kconfig !== undefined ? overrides.extra_kconfig : extraKconfigFromMask(st.k);

  const managerInputs = {};
  for (const mgr of MANAGERS) {
    managerInputs[mgr.input] = (st.m & mgr.bit) ? "true" : "false";
  }

  if (st.kind === "p") {
    const inputs = {
      device: overrides.device || "marble",
      ...managerInputs,
      susfs: SUSFS_CODES[st.s],
      nomount: NOMOUNT_CODES[st.nm],
      droidspaces: st.d ? "true" : "false",
      extra_kconfig: extraKconfig,
      lto: LTO_CODES[st.l],
      uname_hash: st.h ? "true" : "false",
      build_scope: SCOPE_CODES[st.sc],
      post_boot_tweaks: st.tw ? "true" : "false",
      draft_release: st.dr ? "true" : "false",
    };
    if (overrides.source_ref) inputs.source_ref = overrides.source_ref;
    if (overrides.kernel_name) inputs.kernel_name = overrides.kernel_name;
    if (overrides.toolchain) inputs.toolchain = overrides.toolchain;
    return {
      workflow: "build-aospa.yml",
      label: `AOSPA (${managersFromMask(st.m).join(",")})`,
      inputs,
    };
  }

  if (st.kind === "a") {
    const source = AOSP_SOURCES[st.src];
    const inputs = {
      device: overrides.device || "marble",
      kernel_source: source,
      ...managerInputs,
      susfs: SUSFS_CODES[st.s],
      nomount: NOMOUNT_CODES[st.nm],
      droidspaces: st.d ? "true" : "false",
      extra_kconfig: extraKconfig,
      lto: LTO_CODES[st.l],
      uname_hash: st.h ? "true" : "false",
      build_scope: SCOPE_CODES[st.sc],
      post_boot_tweaks: st.tw ? "true" : "false",
      draft_release: st.dr ? "true" : "false",
    };
    if (overrides.source_ref) inputs.source_ref = overrides.source_ref;
    if (overrides.kernel_name) inputs.kernel_name = overrides.kernel_name;
    if (overrides.toolchain) inputs.toolchain = overrides.toolchain;
    return {
      workflow: "build-aosp.yml",
      label: `AOSP / ${source} (${managersFromMask(st.m).join(",")})`,
      inputs,
    };
  }

  if (st.kind === "l") {
    const branch = LKM_BRANCHES[st.br];
    const variant = LKM_VARIANTS[st.vr];
    const includeNomount = variant === "NoMount-only" ? "true" : (st.nm ? "true" : "false");
    const inputs = {
      source_branch: branch,
      ksu_variant: variant,
      include_nomount: includeNomount,
      ccache: overrides.ccache || "true",
      debug_mode: overrides.debug_mode || "false",
      draft_release: st.dr ? "true" : "false",
    };
    if (overrides.kernel_ref) inputs.kernel_ref = overrides.kernel_ref;
    if (overrides.ksu_ref) inputs.ksu_ref = overrides.ksu_ref;
    if (overrides.nomount_ref) inputs.nomount_ref = overrides.nomount_ref;
    return {
      workflow: "build-aospa-lkm.yml",
      label: `AOSPA LKM (${branch}, ${variant}, nomount=${includeNomount})`,
      inputs,
    };
  }

  const variant = PZQQT_VARIANTS[st.v];
  const inputs = {
    variant,
    susfs: SUSFS_CODES[st.s],
    uname_hash: st.h ? "true" : "false",
    extra_kconfig: extraKconfig,
    draft_release: st.dr ? "true" : "false",
  };
  if (overrides.kernel_ref) inputs.kernel_ref = overrides.kernel_ref;
  if (overrides.kernel_name) inputs.kernel_name = overrides.kernel_name;
  if (overrides.toolchain) inputs.toolchain = overrides.toolchain;
  return {
    workflow: "build-pzqqt.yml",
    label: `Pzqqt ${variant}`,
    inputs,
  };
}

export function renderRootMenu() {
  return {
    text: [
      "Kernel Builder Control",
      "",
      "Select a workflow to build:",
    ].join("\n"),
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Build Kernel AOSPA", callback_data: encodeState(defaultState("p")) },
          { text: "AOSPA LKM", callback_data: encodeState(defaultState("l")) },
        ],
        [
          { text: "Build Kernel AOSP", callback_data: encodeState(defaultState("a")) },
          { text: "Melt (HyperOS)", callback_data: encodeState({ ...defaultState("z"), v: "m" }) },
          { text: "Bouquet (AOSP)", callback_data: encodeState({ ...defaultState("z"), v: "b" }) },
        ],
        [
          { text: "Quick Presets", callback_data: "presets:list" },
          { text: "Ops", callback_data: "ops:list" },
          { text: "Health", callback_data: "health:refresh" },
        ],
        [
          { text: "Workflow Status", callback_data: "status:refresh" },
          { text: "Queue", callback_data: "queue:refresh" },
          { text: "Rollback", callback_data: "rb:list:" },
        ],
        [
          { text: "Stats", callback_data: "stats:f:" },
          { text: "Latest Releases", callback_data: "latest:refresh" },
          { text: "Channel", callback_data: "chan:view" },
        ],
        [
          { text: "Drafts", callback_data: "draft:list" },
          { text: "Changelog", callback_data: "cl:menu" },
          { text: "News", callback_data: "news:view" },
        ],
      ],
    },
  };
}

export function renderMenu(st) {
  if (st.kind === "l") {
    const branch = LKM_BRANCHES[st.br];
    const variant = LKM_VARIANTS[st.vr];
    const nmOn = variant === "NoMount-only" ? true : Boolean(st.nm);
    const text = [
      "Build AOSPA LKM (marble)",
      `Branch: ${branch} | Variant: ${variant}`,
      `NoMount LKM + Metamodule ZIP: ${nmOn ? "ON" : "OFF"} | Draft: ${st.dr ? "ON" : "OFF"}`,
    ].join("\n");
    return {
      text,
      reply_markup: {
        inline_keyboard: [
          [
            { text: `Branch: ${branch}`, callback_data: encodeState(st, "br") },
            { text: `Variant: ${variant}`, callback_data: encodeState(st, "vr") },
          ],
          [
            { text: `NoMount: ${nmOn ? "ON" : "OFF"}`, callback_data: encodeState(st, "nm") },
            { text: `Draft: ${st.dr ? "ON" : "OFF"}`, callback_data: encodeState(st, "dr") },
          ],
          [
            { text: "Menu", callback_data: "menu:root" },
            { text: "Start Build", callback_data: encodeState(st, "go") },
          ],
        ],
      },
    };
  }

  const kcText = extraKconfigFromMask(st.k) || "none";
  const kcRow = KCONFIG_PRESETS.map((p) => ({
    text: `${(st.k & p.bit) ? "[x]" : "[ ]"} ${p.label}`,
    callback_data: encodeState(st, `k${p.bit}`),
  }));

  if (st.kind === "z") {
    const variant = PZQQT_VARIANTS[st.v];
    const text = [
      "Build Kernel Bouquet / Melt",
      `Variant: ${variant} | LTO: thin`,
      `SUSFS: ${SUSFS_CODES[st.s]} | Hash: ${st.h ? "ON" : "OFF"} | Draft: ${st.dr ? "ON" : "OFF"}`,
      `Extra Kconfig: ${kcText}`,
    ].join("\n");
    return {
      text,
      reply_markup: {
        inline_keyboard: [
          [
            { text: `Variant: ${variant}`, callback_data: encodeState(st, "v") },
            { text: `SUSFS: ${SUSFS_CODES[st.s]}`, callback_data: encodeState(st, "s") },
          ],
          [
            { text: `Uname Hash: ${st.h ? "ON" : "OFF"}`, callback_data: encodeState(st, "h") },
            { text: `Draft: ${st.dr ? "ON" : "OFF"}`, callback_data: encodeState(st, "dr") },
          ],
          kcRow,
          [
            { text: "Menu", callback_data: "menu:root" },
            { text: "Start Build", callback_data: encodeState(st, "go") },
          ],
        ],
      },
    };
  }

  const mgrBtns = MANAGERS.map((m) => ({
    text: `${(st.m & m.bit) ? "[x]" : "[ ]"} ${m.label}`,
    callback_data: encodeState(st, `m${m.bit}`),
  }));
  const mgrRows = [];
  const perRow = mgrBtns.length > 4 ? 3 : 4;
  for (let i = 0; i < mgrBtns.length; i += perRow) {
    mgrRows.push(mgrBtns.slice(i, i + perRow));
  }

  const isAosp = st.kind === "a";
  const title = isAosp
    ? `Build Kernel AOSP (${AOSP_SOURCES[st.src]})`
    : "Build Kernel AOSPA (aospa-shadedark)";

  const text = [
    title,
    `Managers: ${managersFromMask(st.m).join(", ")}`,
    `Scope: ${SCOPE_CODES[st.sc]} | LTO: ${LTO_CODES[st.l]}`,
    `SUSFS: ${SUSFS_CODES[st.s]} | NoMount: ${NOMOUNT_CODES[st.nm]} | Droidspaces: ${st.d ? "ON" : "OFF"}`,
    `Hash: ${st.h ? "ON" : "OFF"} | Tweaks: ${st.tw ? "ON" : "OFF"} | Draft: ${st.dr ? "ON" : "OFF"} | Kconfig: ${kcText}`,
  ].join("\n");

  const rows = [];
  if (isAosp) {
    rows.push([{ text: `ROM Source: ${AOSP_SOURCES[st.src]} >`, callback_data: encodeState(st, "src") }]);
  }
  rows.push(
    ...mgrRows,
    [
      { text: `SUSFS: ${SUSFS_CODES[st.s]}`, callback_data: encodeState(st, "s") },
      { text: `NoMount: ${NOMOUNT_CODES[st.nm]}`, callback_data: encodeState(st, "nm") },
      { text: `Droidspaces: ${st.d ? "ON" : "OFF"}`, callback_data: encodeState(st, "d") },
    ],
    [
      { text: `LTO: ${LTO_CODES[st.l]}`, callback_data: encodeState(st, "l") },
      { text: `Scope: ${SCOPE_CODES[st.sc]}`, callback_data: encodeState(st, "sc") },
    ],
    [
      { text: `Hash: ${st.h ? "ON" : "OFF"}`, callback_data: encodeState(st, "h") },
      { text: `Tweaks: ${st.tw ? "ON" : "OFF"}`, callback_data: encodeState(st, "tw") },
      { text: `Draft: ${st.dr ? "ON" : "OFF"}`, callback_data: encodeState(st, "dr") },
    ],
    kcRow,
    [
      { text: "Menu", callback_data: "menu:root" },
      { text: "Start Build", callback_data: encodeState(st, "go") },
    ]
  );

  return { text, reply_markup: { inline_keyboard: rows } };
}

export function parseQuickCommand(cmd, argsText) {
  const rawTokens = String(argsText || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);

  // Merge comma-separated continuations like "kconfig=ntsync, mglru" into one token.
  const tokens = [];
  for (const tok of rawTokens) {
    if (
      tokens.length > 0 &&
      tokens[tokens.length - 1].endsWith(",") &&
      /^(?:kconfig|extra_kconfig)=/i.test(tokens[tokens.length - 1])
    ) {
      tokens[tokens.length - 1] += tok;
    } else {
      tokens.push(tok);
    }
  }

  let st;
  const overrides = {};
  let managerSet = false;
  let kconfigTokens = [];

  const aospAlias = { evox: "evolutionx", "evolution-x": "evolutionx", los: "lineage", "pixel-os": "pixelos" };

  if (cmd === "aospa") {
    st = defaultState("p");
  } else if (cmd === "aosp") {
    st = defaultState("a");
    if (tokens.length > 0 && !tokens[0].includes("=")) {
      const rawSrc = tokens[0].toLowerCase();
      const idx = AOSP_SOURCES.indexOf(aospAlias[rawSrc] || rawSrc);
      if (idx !== -1) {
        st.src = idx;
        tokens.shift();
      }
    }
  } else if (cmd === "melt" || cmd === "bouquet") {
    st = { ...defaultState("z"), v: cmd === "melt" ? "m" : "b" };
  } else {
    return null;
  }

  const mgrAlias = {
    ksu: 1,
    kernelsu: 1,
    "ksu-next": 2,
    "kernelsu-next": 2,
    next: 2,
    sukisu: 4,
    "sukisu-nova": 4,
    nova: 4,
    bakasu: 8,
    baka: 8,
  };
  const revSusfs = { latest: "l", stable: "s", none: "n", off: "n" };
  const revNomount = { none: "n", off: "n", stable: "s", dev: "d" };
  const revLto = { thin: "t", full: "f", none: "n", off: "n" };
  const revScope = { "image-only": "i", image: "i", full: "f", "image-menu": "m", menu: "m" };

  for (const raw of tokens) {
    const low = raw.toLowerCase();
    if (mgrAlias[low]) {
      if (st.kind === "z") {
        return { error: "Melt/Bouquet always uses built-in KernelSU (other managers are not supported)." };
      }
      if (!managerSet) {
        st.m = 0;
        managerSet = true;
      }
      st.m |= mgrAlias[low];
      continue;
    }
    if (low === "droidspaces") {
      if (st.kind === "z") {
        return { error: "Melt/Bouquet does not support 'droidspaces'." };
      }
      st.d = 1;
      continue;
    }
    if (low === "draft") {
      st.dr = 1;
      continue;
    }
    if (low === "nohash") {
      st.h = 0;
      continue;
    }
    if (low === "tweaks" || low === "post_boot_tweaks" || low === "notweaks") {
      if (st.kind === "z") {
        return { error: "Melt/Bouquet does not support 'post_boot_tweaks' (uses native Pzqqt AnyKernel3)." };
      }
      st.tw = low === "notweaks" ? 0 : 1;
      continue;
    }
    const eq = raw.indexOf("=");
    if (eq === -1) {
      return { error: `Unknown argument: '${raw}'` };
    }
    const key = raw.slice(0, eq).toLowerCase();
    const val = raw.slice(eq + 1);
    const valLow = val.toLowerCase();

    if (key === "source" && st.kind === "a") {
      const idx = AOSP_SOURCES.indexOf(aospAlias[valLow] || valLow);
      if (idx === -1) return { error: `Invalid AOSP source: '${val}'. Choices: ${AOSP_SOURCES.join(", ")}` };
      st.src = idx;
    } else if (key === "device" || key === "dev") {
      if (st.kind === "z") {
        return { error: "Melt/Bouquet only supports 'marble' (device cannot be changed)." };
      }
      if (!DEVICES.includes(valLow)) {
        return { error: `Unknown device '${val}'. Choices: ${DEVICES.join(", ")}` };
      }
      overrides.device = valLow;
    } else if (key === "susfs") {
      if (!revSusfs[valLow]) return { error: "susfs must be latest, stable, or none" };
      st.s = revSusfs[valLow];
    } else if (key === "nomount") {
      if (st.kind === "z") return { error: "Melt/Bouquet does not support 'nomount'." };
      if (!revNomount[valLow]) return { error: "nomount must be none, stable, or dev" };
      st.nm = revNomount[valLow];
    } else if (key === "droidspaces") {
      if (st.kind === "z") return { error: "Melt/Bouquet does not support 'droidspaces'." };
      st.d = valLow === "true" || valLow === "1" || valLow === "on" || valLow === "yes" ? 1 : 0;
    } else if (key === "lto") {
      if (st.kind === "z") return { error: "Melt/Bouquet is locked to ThinLTO (lto cannot be changed)." };
      if (!revLto[valLow]) return { error: "lto must be thin, full, or none" };
      st.l = revLto[valLow];
    } else if (key === "scope") {
      if (st.kind === "z") return { error: "Melt/Bouquet does not support 'scope'." };
      if (!revScope[valLow]) return { error: "scope must be image-only, full, or image-menu" };
      st.sc = revScope[valLow];
    } else if (key === "hash" || key === "uname_hash") {
      st.h = valLow === "false" || valLow === "0" || valLow === "off" || valLow === "no" ? 0 : 1;
    } else if (key === "draft" || key === "draft_release") {
      st.dr = valLow === "true" || valLow === "1" || valLow === "on" || valLow === "yes" ? 1 : 0;
    } else if (key === "tweaks" || key === "post_boot_tweaks") {
      if (st.kind === "z") {
        return { error: "Melt/Bouquet does not support 'post_boot_tweaks' (uses native Pzqqt AnyKernel3)." };
      }
      st.tw = valLow === "true" || valLow === "1" || valLow === "on" || valLow === "yes" ? 1 : 0;
    } else if (key === "kconfig" || key === "extra_kconfig") {
      const cleaned = val
        .split(",")
        .map((part) => part.trim())
        .filter(Boolean);
      kconfigTokens.push(...cleaned);
    } else if (key === "ref" || key === "source_ref" || key === "kernel_ref") {
      if (st.kind === "z") overrides.kernel_ref = val;
      else overrides.source_ref = val;
    } else if (key === "name" || key === "kernel_name") {
      overrides.kernel_name = val;
    } else if (key === "toolchain" || key === "tc") {
      const allowedTc = st.kind === "z" ? TOOLCHAINS_PZQQT : TOOLCHAINS_STANDARD;
      if (!allowedTc.includes(valLow)) {
        return { error: `Invalid toolchain '${val}'. Choices: ${allowedTc.join(", ")}` };
      }
      overrides.toolchain = valLow;
    } else {
      return { error: `Unknown option: '${key}'` };
    }
  }

  if (kconfigTokens.length > 0) {
    overrides.extra_kconfig = kconfigTokens.join(", ");
  }

  return buildWorkflowPayload(st, overrides);
}

export function parseLkmCommand(argsText) {
  const tokens = String(argsText || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);

  const st = defaultState("l");
  const overrides = {};
  let nomountExplicit = false;

  const variantAlias = {
    ksu: "KernelSU-Official",
    official: "KernelSU-Official",
    kernelsu: "KernelSU-Official",
    "kernelsu-official": "KernelSU-Official",
    "ksu-next": "KernelSU-Next",
    ksunext: "KernelSU-Next",
    next: "KernelSU-Next",
    "kernelsu-next": "KernelSU-Next",
    sukisu: "SukiSU-Nova",
    nova: "SukiSU-Nova",
    "sukisu-nova": "SukiSU-Nova",
    bakasu: "BakaSU",
    baka: "BakaSU",
    kowx: "KOWX712",
    kowx712: "KOWX712",
    "nomount-only": "NoMount-only",
    nomount: "NoMount-only",
    "nm-only": "NoMount-only",
    all: "All",
  };

  for (const raw of tokens) {
    const low = raw.toLowerCase();
    if (!raw.includes("=")) {
      if (LKM_BRANCHES.includes(low)) {
        st.br = LKM_BRANCHES.indexOf(low);
        continue;
      }
      if (variantAlias[low]) {
        st.vr = LKM_VARIANTS.indexOf(variantAlias[low]);
        if (variantAlias[low] === "NoMount-only" && !nomountExplicit) st.nm = 1;
        continue;
      }
      if (low === "nonomount" || low === "no-nomount") {
        st.nm = 0;
        nomountExplicit = true;
        continue;
      }
      if (low === "draft") {
        st.dr = 1;
        continue;
      }
      if (low === "debug") {
        overrides.debug_mode = "true";
        continue;
      }
      if (low === "noccache") {
        overrides.ccache = "false";
        continue;
      }
      return { error: `Unknown /lkm option: '${raw}'` };
    }

    const eq = raw.indexOf("=");
    const key = raw.slice(0, eq).toLowerCase();
    const val = raw.slice(eq + 1).trim();
    const valLow = val.toLowerCase();

    if (key === "branch" || key === "source_branch") {
      if (!LKM_BRANCHES.includes(valLow)) {
        return { error: `Invalid AOSPA branch '${val}'. Choices: ${LKM_BRANCHES.join(", ")}` };
      }
      st.br = LKM_BRANCHES.indexOf(valLow);
    } else if (key === "variant" || key === "ksu" || key === "ksu_variant") {
      const mapped = variantAlias[valLow];
      if (!mapped) {
        return { error: `Invalid LKM variant '${val}'. Choices: ${LKM_VARIANTS.join(", ")}` };
      }
      st.vr = LKM_VARIANTS.indexOf(mapped);
    } else if (key === "nomount" || key === "include_nomount") {
      st.nm = valLow === "false" || valLow === "0" || valLow === "off" || valLow === "no" ? 0 : 1;
      nomountExplicit = true;
    } else if (key === "ref" || key === "kernel_ref") {
      overrides.kernel_ref = val;
    } else if (key === "ksu_ref") {
      overrides.ksu_ref = val;
    } else if (key === "nomount_ref") {
      overrides.nomount_ref = val;
    } else if (key === "ccache") {
      overrides.ccache = valLow === "false" || valLow === "0" || valLow === "off" || valLow === "no" ? "false" : "true";
    } else if (key === "debug" || key === "debug_mode") {
      overrides.debug_mode = valLow === "true" || valLow === "1" || valLow === "on" || valLow === "yes" ? "true" : "false";
    } else if (key === "draft" || key === "draft_release") {
      st.dr = valLow === "true" || valLow === "1" || valLow === "on" || valLow === "yes" ? 1 : 0;
    } else {
      return { error: `Unknown /lkm parameter: '${key}'` };
    }
  }

  const chosenVariant = LKM_VARIANTS[st.vr];
  if (chosenVariant === "NoMount-only" && st.nm === 0) {
    return { error: "NoMount-only requires include_nomount=true." };
  }
  if ((chosenVariant === "All" || chosenVariant === "NoMount-only") && overrides.ksu_ref) {
    return { error: "ksu_ref cannot be used with All or NoMount-only." };
  }

  return buildWorkflowPayload(st, overrides);
}

export const DRYRUN_SOURCES = ["all", "aospa-shadedark", ...AOSP_SOURCES];
const DRYRUN_MANAGERS = ["none", "kernelsu", "kernelsu-next", "sukisu-nova", "bakasu"];

function mergeKconfigTokens(argsText) {
  const rawTokens = String(argsText || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  const tokens = [];
  for (const tok of rawTokens) {
    if (
      tokens.length > 0 &&
      tokens[tokens.length - 1].endsWith(",") &&
      /^(?:kconfig|extra_kconfig|override_extra_kconfig|manager|mgr|override_manager)=/i.test(tokens[tokens.length - 1])
    ) {
      tokens[tokens.length - 1] += tok;
    } else {
      tokens.push(tok);
    }
  }
  return tokens;
}

export function parseRebuildCommand(argsText) {
  const tokens = mergeKconfigTokens(argsText);
  if (tokens.length === 0) {
    return {
      error: "Format: /rebuild <tag|run_id> [manager=...] [susfs=stable|latest|none] [nomount=stable|dev|none] [lto=thin|none|full] [kconfig=...] [index=1] [dry]",
    };
  }
  const target = tokens.shift();
  if (!/^[A-Za-z0-9._/-]{1,128}$/.test(target)) {
    return { error: `Invalid tag or run_id: '${target}'` };
  }
  const isRunId = /^\d+$/.test(target);
  const inputs = {
    release_tag: isRunId ? "" : target,
    run_id: isRunId ? target : "",
    artifact_index: "1",
    override_manager: "",
    override_susfs: "",
    override_nomount: "",
    override_lto: "",
    override_extra_kconfig: "",
    dry_run: "false",
  };
  const mgrMap = {
    ksu: "kernelsu",
    kernelsu: "kernelsu",
    "ksu-next": "kernelsu-next",
    ksunext: "kernelsu-next",
    "kernelsu-next": "kernelsu-next",
    next: "kernelsu-next",
    sukisu: "sukisu-nova",
    suki: "sukisu-nova",
    "sukisu-nova": "sukisu-nova",
    nova: "sukisu-nova",
    bakasu: "bakasu",
    baka: "bakasu",
    all: "all",
  };
  const allowedRebuildMgrs = new Set([...MANAGERS.map((m) => m.key), "all"]);
  const kconfigParts = [];

  for (const raw of tokens) {
    const low = raw.toLowerCase();
    if (low === "dry" || low === "dryrun" || low === "dry_run") {
      inputs.dry_run = "true";
      continue;
    }
    if (!raw.includes("=")) {
      return { error: `Unknown /rebuild option: '${raw}'` };
    }
    const eq = raw.indexOf("=");
    const key = raw.slice(0, eq).toLowerCase();
    const val = raw.slice(eq + 1).trim();
    const valLow = val.toLowerCase();
    if (key === "susfs" || key === "override_susfs") {
      const mapped = valLow === "off" ? "none" : valLow;
      if (!["none", "latest", "stable"].includes(mapped)) {
        return { error: `Invalid SUSFS: '${val}'. Choices: none, latest, stable` };
      }
      inputs.override_susfs = mapped;
    } else if (key === "nomount" || key === "override_nomount") {
      const mapped = valLow === "off" ? "none" : valLow;
      if (!["none", "dev", "stable"].includes(mapped)) {
        return { error: `Invalid NoMount: '${val}'. Choices: none, dev, stable` };
      }
      inputs.override_nomount = mapped;
    } else if (key === "lto" || key === "override_lto") {
      if (!["thin", "none", "full"].includes(valLow)) {
        return { error: `Invalid LTO: '${val}'. Choices: thin, none, full` };
      }
      inputs.override_lto = valLow;
    } else if (key === "manager" || key === "mgr" || key === "override_manager") {
      const rawParts = val.split(",").map((p) => p.trim().toLowerCase()).filter(Boolean);
      if (rawParts.length === 0) return { error: "Manager override cannot be empty." };
      const mapped = [];
      for (const part of rawParts) {
        const norm = mgrMap[part] || part;
        if (!allowedRebuildMgrs.has(norm)) {
          return { error: `Invalid manager: '${part}'. Choices: ${[...allowedRebuildMgrs].join(", ")}` };
        }
        if (!mapped.includes(norm)) mapped.push(norm);
      }
      inputs.override_manager = mapped.join(",");
    } else if (key === "kconfig" || key === "extra_kconfig" || key === "override_extra_kconfig") {
      const parts = val.split(",").map((p) => p.trim()).filter(Boolean);
      kconfigParts.push(...parts);
    } else if (key === "index" || key === "artifact_index") {
      if (!/^[1-9]\d*$/.test(val)) return { error: `index must be an integer >= 1: '${val}'` };
      inputs.artifact_index = val;
    } else if (key === "dry" || key === "dry_run") {
      inputs.dry_run = valLow === "true" || valLow === "1" || valLow === "yes" ? "true" : "false";
    } else {
      return { error: `Unknown /rebuild parameter: '${key}'` };
    }
  }
  if (kconfigParts.length > 0) {
    inputs.override_extra_kconfig = kconfigParts.join(", ");
  }

  return {
    workflow: "reproduce.yml",
    label: `Reproduce (${isRunId ? `run #${target}` : target}${inputs.dry_run === "true" ? ", dry-run" : ""})`,
    inputs,
  };
}

export function parseDryRunCommand(argsText) {
  const tokens = mergeKconfigTokens(argsText);
  const inputs = {
    device: "marble",
    kernel_source: "all",
    source_ref: "",
    manager: "kernelsu-next",
    manager_ref: "",
    susfs: "latest",
    nomount: "none",
    droidspaces: "false",
    extra_kconfig: "",
    toolchain: "auto",
    lto: "thin",
    send_telegram: "true",
  };
  const mgrAlias = {
    none: "none",
    stock: "none",
    ksu: "kernelsu",
    kernelsu: "kernelsu",
    "ksu-next": "kernelsu-next",
    "kernelsu-next": "kernelsu-next",
    next: "kernelsu-next",
    sukisu: "sukisu-nova",
    "sukisu-nova": "sukisu-nova",
    nova: "sukisu-nova",
    bakasu: "bakasu",
    baka: "bakasu",
  };
  const srcAlias = {
    aospa: "aospa-shadedark",
    evox: "evolutionx",
    "evolution-x": "evolutionx",
    los: "lineage",
    "pixel-os": "pixelos",
  };

  if (tokens.length > 0 && !tokens[0].includes("=")) {
    const first = tokens[0].toLowerCase();
    const mappedSrc = srcAlias[first] || first;
    if (DRYRUN_SOURCES.includes(mappedSrc)) {
      inputs.kernel_source = mappedSrc;
      tokens.shift();
    }
  }

  const kconfigParts = [];
  for (const raw of tokens) {
    const low = raw.toLowerCase();
    if (mgrAlias[low]) {
      inputs.manager = mgrAlias[low];
      continue;
    }
    if (low === "droidspaces" || low === "ds") {
      inputs.droidspaces = "true";
      continue;
    }
    if (low === "nodroidspaces") {
      inputs.droidspaces = "false";
      continue;
    }
    if (low === "notg" || low === "quiet") {
      inputs.send_telegram = "false";
      continue;
    }
    if (low === "tg") {
      inputs.send_telegram = "true";
      continue;
    }
    if (!raw.includes("=")) {
      return { error: `Unknown /dryrun option: '${raw}'` };
    }
    const eq = raw.indexOf("=");
    const key = raw.slice(0, eq).toLowerCase();
    const val = raw.slice(eq + 1).trim();
    const valLow = val.toLowerCase();
    if (key === "source" || key === "rom" || key === "kernel_source") {
      const mappedSrc = srcAlias[valLow] || valLow;
      if (!DRYRUN_SOURCES.includes(mappedSrc)) {
        return { error: `Invalid /dryrun source: '${val}'. Choices: ${DRYRUN_SOURCES.join(", ")}` };
      }
      inputs.kernel_source = mappedSrc;
    } else if (key === "device" || key === "dev") {
      if (!DEVICES.includes(valLow)) {
        return { error: `Unknown device '${val}'. Choices: ${DEVICES.join(", ")}` };
      }
      inputs.device = valLow;
    } else if (key === "manager" || key === "mgr") {
      const mappedMgr = mgrAlias[valLow] || valLow;
      if (!DRYRUN_MANAGERS.includes(mappedMgr)) {
        return { error: `Invalid manager: '${val}'. Choices: ${DRYRUN_MANAGERS.join(", ")}` };
      }
      inputs.manager = mappedMgr;
    } else if (key === "susfs") {
      const mapped = valLow === "off" ? "none" : valLow;
      if (!["none", "latest", "stable"].includes(mapped)) {
        return { error: `Invalid SUSFS: '${val}'. Choices: none, latest, stable` };
      }
      inputs.susfs = mapped;
    } else if (key === "nomount" || key === "nm") {
      const mapped = valLow === "off" ? "none" : valLow;
      if (!["none", "dev", "stable"].includes(mapped)) {
        return { error: `Invalid NoMount: '${val}'. Choices: none, dev, stable` };
      }
      inputs.nomount = mapped;
    } else if (key === "lto") {
      const mapped = valLow === "off" ? "none" : valLow;
      if (!["thin", "none", "full"].includes(mapped)) {
        return { error: `Invalid LTO: '${val}'. Choices: thin, none, full` };
      }
      inputs.lto = mapped;
    } else if (key === "toolchain" || key === "tc") {
      if (!TOOLCHAINS_STANDARD.includes(valLow)) {
        return { error: `Invalid toolchain: '${val}'. Choices: ${TOOLCHAINS_STANDARD.join(", ")}` };
      }
      inputs.toolchain = valLow;
    } else if (key === "kconfig" || key === "extra_kconfig") {
      if (val) kconfigParts.push(val);
    } else if (key === "ref" || key === "source_ref") {
      inputs.source_ref = val;
    } else if (key === "manager_ref") {
      inputs.manager_ref = val;
    } else if (key === "droidspaces" || key === "ds") {
      inputs.droidspaces = valLow === "true" || valLow === "1" || valLow === "on" || valLow === "yes" ? "true" : "false";
    } else if (key === "tg" || key === "send_telegram") {
      inputs.send_telegram = valLow === "false" || valLow === "0" || valLow === "no" ? "false" : "true";
    } else {
      return { error: `Unknown /dryrun parameter: '${key}'` };
    }
  }
  if (kconfigParts.length > 0) inputs.extra_kconfig = kconfigParts.join(", ");

  return {
    workflow: "dry-run.yml",
    label: `Dry-Run (${inputs.kernel_source}, ${inputs.manager}, susfs=${inputs.susfs})`,
    inputs,
  };
}

export function parsePreflightCommand(argsText) {
  const tokens = mergeKconfigTokens(argsText);
  const inputs = {
    device: "marble",
    kernel_source: "evolutionx",
    source_ref: "",
    susfs: "latest",
    extra_kconfig: "",
    notify_telegram: "true",
  };
  const srcAlias = {
    aospa: "aospa-shadedark",
    evox: "evolutionx",
    "evolution-x": "evolutionx",
    los: "lineage",
    "pixel-os": "pixelos",
  };
  const validSources = new Set(["aospa-shadedark", ...AOSP_SOURCES]);
  const kconfigParts = [];

  for (const tok of tokens) {
    const low = tok.toLowerCase();
    if (!tok.includes("=")) {
      const mappedSrc = srcAlias[low] || low;
      if (validSources.has(mappedSrc)) {
        inputs.kernel_source = mappedSrc;
      } else if (["latest", "stable", "none"].includes(low)) {
        inputs.susfs = low;
      } else if (low === "notg" || low === "no-tg" || low === "silent") {
        inputs.notify_telegram = "false";
      } else {
        kconfigParts.push(tok);
      }
      continue;
    }
    const eq = tok.indexOf("=");
    const key = tok.slice(0, eq).toLowerCase();
    const val = tok.slice(eq + 1).trim();
    const valLow = val.toLowerCase();
    if (key === "source" || key === "src" || key === "rom" || key === "kernel_source") {
      const mapped = srcAlias[valLow] || valLow;
      if (!validSources.has(mapped)) {
        return { error: `Unknown kernel source '${val}'. Choices: ${[...validSources].join(", ")}` };
      }
      inputs.kernel_source = mapped;
    } else if (key === "device" || key === "dev") {
      if (!DEVICES.includes(valLow)) {
        return { error: `Unknown device '${val}'. Choices: ${DEVICES.join(", ")}` };
      }
      inputs.device = valLow;
    } else if (key === "ref" || key === "source_ref") {
      if (val && !/^[A-Za-z0-9._/+:-]{1,128}$/.test(val)) {
        return { error: `Invalid source_ref '${val}'.` };
      }
      inputs.source_ref = val;
    } else if (key === "susfs") {
      const mapped = valLow === "off" ? "none" : valLow;
      if (!["none", "latest", "stable"].includes(mapped)) {
        return { error: `Invalid SUSFS channel '${val}'. Choices: none, latest, stable` };
      }
      inputs.susfs = mapped;
    } else if (key === "kconfig" || key === "extra_kconfig") {
      if (val) kconfigParts.push(val);
    } else if (key === "tg" || key === "notify" || key === "notify_telegram") {
      inputs.notify_telegram = valLow === "false" || valLow === "0" || valLow === "no" ? "false" : "true";
    } else if (key.startsWith("config_")) {
      kconfigParts.push(tok);
    } else {
      return { error: `Unknown /preflight parameter '${key}'. Example: /preflight evolutionx susfs=latest kconfig=ntsync,bbr` };
    }
  }
  if (kconfigParts.length > 0) inputs.extra_kconfig = kconfigParts.join(", ");

  return {
    workflow: "preflight.yml",
    label: `Pre-Flight (${inputs.device} / ${inputs.kernel_source}, susfs=${inputs.susfs}${inputs.extra_kconfig ? `, kconfig=${inputs.extra_kconfig}` : ""})`,
    inputs,
  };
}

function escapeHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtMiB(bytes) {
  if (!bytes || bytes <= 0) return "0 MiB";
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

const RELEASE_ROM_ORDER = [
  "AOSPA",
  "AOSPA LKM",
  "Evolution X",
  "PixelOS",
  "LineageOS",
  "crDroid",
  "InfinityX",
  "Lunaris",
  "Bouquet",
  "Melt",
  "Custom",
];

const SOURCE_KEY_TO_ROM = {
  "aospa-shadedark": "AOSPA",
  aospa: "AOSPA",
  "aospa-lkm": "AOSPA LKM",
  lkm: "AOSPA LKM",
  evolutionx: "Evolution X",
  "evolution-x": "Evolution X",
  evox: "Evolution X",
  pixelos: "PixelOS",
  "pixel-os": "PixelOS",
  lineage: "LineageOS",
  los: "LineageOS",
  crdroid: "crDroid",
  infinityx: "InfinityX",
  lunaris: "Lunaris",
  bouquet: "Bouquet",
  melt: "Melt",
  glow: "Melt",
  custom: "Custom",
};

function classifyReleaseRom(rel) {
  const body = String(rel && rel.body ? rel.body : "");
  const markerMatch = body.match(/<!--\s*release-audit:\s*([\s\S]*?)\s*-->/);
  if (markerMatch) {
    try {
      const parsed = JSON.parse(markerMatch[1]);
      const entries = parsed && Array.isArray(parsed.entries) ? parsed.entries : [];
      const srcKey = String(
        (parsed && parsed.source) || (entries[0] && entries[0].source) || ""
      ).trim().toLowerCase();
      if (srcKey && SOURCE_KEY_TO_ROM[srcKey]) return SOURCE_KEY_TO_ROM[srcKey];
    } catch {
      // Fall through to text heuristics.
    }
  }
  const assets = (rel && Array.isArray(rel.assets) ? rel.assets : []).map((a) => a.name || "").join(" ");
  const hay = `${rel && rel.tag_name ? rel.tag_name : ""} ${rel && rel.name ? rel.name : ""} ${assets}`.toLowerCase();
  const heuristics = [
    ["AOSPA LKM", ["aospa-lkm", "kernelsu-lkm", "lkm-calcite", "lkm-beryl", "lkm-vauxite"]],
    ["AOSPA", ["aospa", "calcite"]],
    ["Evolution X", ["evolutionx", "evolution-x", "evox"]],
    ["PixelOS", ["pixelos", "pixel-os"]],
    ["LineageOS", ["lineage"]],
    ["crDroid", ["crdroid"]],
    ["InfinityX", ["infinityx"]],
    ["Lunaris", ["lunaris"]],
    ["Bouquet", ["bouquet"]],
    ["Melt", ["melt", "glow"]],
    ["Custom", ["custom"]],
  ];
  for (const [label, tokens] of heuristics) {
    if (tokens.some((tok) => hay.includes(tok))) return label;
  }
  return "Other";
}

function extractReleaseSha256(body, zipName) {
  const text = String(body || "");
  if (!text) return "";
  if (zipName) {
    const escaped = zipName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const shaFirst = text.match(new RegExp(`^[ \\t]*([0-9a-f]{64})[ \\t]+\\*?${escaped}[ \\t]*$`, "im"));
    if (shaFirst) return shaFirst[1].toLowerCase();
    const sections = text.split(/^###\s+/m);
    for (const sec of sections) {
      if (!new RegExp(`^\\s*\`?${escaped}\`?\\b`, "i").test(sec)) continue;
      const zipRow = sec.match(/\|\s*\*\*ZIP\s*&\s*SHA-256\*\*[^\n]*?([0-9a-f]{64})/i);
      if (zipRow) return zipRow[1].toLowerCase();
      const nonBoot = sec
        .split("\n")
        .filter((line) => !/fastboot\s+`?boot\.img`?/i.test(line))
        .join("\n");
      const secSha = nonBoot.match(/\b([0-9a-f]{64})\b/i);
      if (secSha) return secSha[1].toLowerCase();
    }
    const sameLine = text.match(new RegExp(`${escaped}[^\\n]*?\\b([0-9a-f]{64})\\b`, "i"));
    if (sameLine) return sameLine[1].toLowerCase();
    const byName = text.match(new RegExp(`${escaped}[\\s\\S]{0,1600}?\\b([0-9a-f]{64})\\b`, "i"));
    if (byName) return byName[1].toLowerCase();
  }
  const anySha = text.match(/\b([0-9a-f]{64})\b/i);
  return anySha ? anySha[1].toLowerCase() : "";
}

function encodeLatestRefreshCallback(filterLow) {
  const clean = String(filterLow || "").trim().toLowerCase().replace(/[^a-z0-9._-]/g, "");
  if (!clean) return "latest:refresh";
  // Keep well under Telegram's 64-byte callback_data limit.
  return `latest:r:${clean.slice(0, 32)}`;
}

export function summarizeLatestReleases(releases, repo, filterQuery = "") {
  const list = Array.isArray(releases) ? releases : [];
  const latestByRom = new Map();
  for (const rel of list) {
    if (!rel || rel.draft) continue;
    if (isProtectedInternalTag(rel.tag_name)) continue;
    const rom = classifyReleaseRom(rel);
    if (!latestByRom.has(rom)) latestByRom.set(rom, rel);
  }

  const filterLow = String(filterQuery || "").trim().toLowerCase();
  const mappedFilter = SOURCE_KEY_TO_ROM[filterLow] || "";
  const orderedRoms = [
    ...RELEASE_ROM_ORDER.filter((r) => latestByRom.has(r)),
    ...[...latestByRom.keys()].filter((r) => !RELEASE_ROM_ORDER.includes(r)),
  ].filter((rom) => {
    if (!filterLow) return true;
    if (mappedFilter) return rom === mappedFilter;
    return rom.toLowerCase().includes(filterLow);
  });

  const refreshCb = encodeLatestRefreshCallback(filterLow);
  if (orderedRoms.length === 0) {
    const msg = filterLow
      ? `No public releases found for filter <code>${escapeHtml(filterLow)}</code>.`
      : "No public releases found in this repository.";
    return {
      text: msg,
      parse_mode: "HTML",
      reply_markup: {
        inline_keyboard: [
          [
            { text: "Refresh", callback_data: refreshCb },
            { text: "Menu", callback_data: "menu:root" },
          ],
        ],
      },
    };
  }

  const lines = [`<b>Latest Releases</b> (${escapeHtml(repo)})`, ""];
  for (const rom of orderedRoms) {
    const rel = latestByRom.get(rom);
    const assets = Array.isArray(rel.assets) ? rel.assets : [];
    const primaryZip =
      assets.find((a) => String(a.name || "").endsWith(".zip") && !/^restore-boot-/i.test(String(a.name || ""))) ||
      assets.find((a) => String(a.name || "").endsWith(".zip"));
    const dateStr = String(rel.published_at || rel.created_at || "").slice(0, 10) || "-";
    const title = String(rel.name || rel.tag_name || rom).trim();
    const relUrl = String(rel.html_url || `https://github.com/${repo}/releases/tag/${encodeURIComponent(rel.tag_name || "")}`);
    const sha = extractReleaseSha256(rel.body, primaryZip ? primaryZip.name : "");
    lines.push(`- <b>${escapeHtml(rom)}</b> — <a href="${escapeHtml(relUrl)}">${escapeHtml(title)}</a> (${escapeHtml(dateStr)})`);
    if (primaryZip) {
      const dlUrl = String(primaryZip.browser_download_url || relUrl);
      const shaText = sha ? ` | <code>${escapeHtml(sha.slice(0, 12))}</code>` : "";
      lines.push(`  <a href="${escapeHtml(dlUrl)}">${escapeHtml(primaryZip.name)}</a> (${escapeHtml(fmtMiB(primaryZip.size))})${shaText}`);
    }
  }

  return {
    text: lines.join("\n"),
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Refresh", callback_data: refreshCb },
          { text: "All Releases", url: `https://github.com/${repo}/releases` },
          { text: "Menu", callback_data: "menu:root" },
        ],
      ],
    },
  };
}

async function fetchGitHubPublicFallback(env, path) {
  let res = await ghFetch(env, path);
  // Fine-grained PATs with Actions-only scope get HTTP 403 on /releases even on public repos;
  // retry anonymously so public repositories work out of the box.
  if (res.status === 403) {
    const anon = await fetch(`https://api.github.com${path}`, {
      headers: {
        Accept: "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
      },
    });
    if (anon.ok) res = anon;
  }
  return res;
}

async function renderLatestMessage(env, filterQuery = "") {
  const repo = repoFromEnv(env);
  const res = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases?per_page=100`);
  if (!res.ok) {
    const hint = res.status === 403 ? "\nEnsure GH_TOKEN has Contents: Read-only." : "";
    return {
      text: `Failed to fetch releases (HTTP ${res.status}).${hint}`,
      reply_markup: {
        inline_keyboard: [[{ text: "Retry", callback_data: encodeLatestRefreshCallback(filterQuery) }]],
      },
    };
  }
  const releases = await res.json();
  return summarizeLatestReleases(releases, repo, filterQuery);
}

const QUICK_RELEASE_FILTERS = [
  { label: "AOSPA", key: "aospa" },
  { label: "Melt", key: "melt" },
  { label: "Bouquet", key: "bouquet" },
  { label: "LineageOS", key: "lineage" },
  { label: "EvoX", key: "evolutionx" },
];

export function summarizeRomReleases(releases, repo, filterQuery = "") {
  const list = Array.isArray(releases) ? releases : [];
  const filterLow = String(filterQuery || "").trim().toLowerCase().replace(/[^a-z0-9._-]/g, "");
  const mappedFilter = SOURCE_KEY_TO_ROM[filterLow] || "";

  const matched = [];
  for (const rel of list) {
    if (!rel || rel.draft) continue;
    if (isProtectedInternalTag(rel.tag_name)) continue;
    const rom = classifyReleaseRom(rel);
    if (filterLow) {
      const ok = mappedFilter ? rom === mappedFilter : rom.toLowerCase().includes(filterLow);
      if (!ok) continue;
    }
    matched.push({ rel, rom });
    if (matched.length >= 5) break;
  }

  const refreshCb = `rel:f:${filterLow.slice(0, 32)}`;
  const heading = mappedFilter
    ? `Releases — ${mappedFilter}`
    : filterLow
      ? `Releases — ${filterLow}`
      : "Recent Releases (All ROMs)";

  const keyboard = [];
  if (matched.length === 0) {
    const msg = filterLow
      ? `No public releases found for filter <code>${escapeHtml(filterLow)}</code>.`
      : "No public releases found in this repository.";
    if (filterLow) {
      keyboard.push([{ text: "All ROMs", callback_data: "rel:f:" }]);
    }
    keyboard.push([
      { text: "Refresh", callback_data: refreshCb },
      { text: "Menu", callback_data: "menu:root" },
    ]);
    return {
      text: msg,
      parse_mode: "HTML",
      reply_markup: { inline_keyboard: keyboard },
    };
  }

  const lines = [`<b>${escapeHtml(heading)}</b> (${escapeHtml(repo)})`, ""];
  const rebuildButtons = [];
  matched.forEach(({ rel, rom }, idx) => {
    const num = idx + 1;
    const assets = Array.isArray(rel.assets) ? rel.assets : [];
    const primaryZip =
      assets.find((a) => String(a.name || "").endsWith(".zip") && !/^restore-boot-/i.test(String(a.name || ""))) ||
      assets.find((a) => String(a.name || "").endsWith(".zip"));
    const dateStr = String(rel.published_at || rel.created_at || "").slice(0, 10) || "-";
    const tag = String(rel.tag_name || "").trim();
    const relUrl = String(rel.html_url || `https://github.com/${repo}/releases/tag/${encodeURIComponent(tag)}`);
    const sha = extractReleaseSha256(rel.body, primaryZip ? primaryZip.name : "");
    lines.push(`${num}. <b>${escapeHtml(rom)}</b> — <a href="${escapeHtml(relUrl)}">${escapeHtml(tag || rel.name || rom)}</a> (${escapeHtml(dateStr)})`);
    if (primaryZip) {
      const shaText = sha ? ` | <code>${escapeHtml(sha.slice(0, 12))}</code>` : "";
      lines.push(`   ${escapeHtml(primaryZip.name)} (${escapeHtml(fmtMiB(primaryZip.size))})${shaText}`);
    }
    if (rel.id !== undefined && rel.id !== null && /^\d+$/.test(String(rel.id))) {
      const shortTag = tag.length > 18 ? `${tag.slice(0, 17)}...` : (tag || `#${num}`);
      rebuildButtons.push({ text: `Rebuild #${num}: ${shortTag}`, callback_data: `rel:ask:${rel.id}` });
    }
  });

  for (let i = 0; i < rebuildButtons.length; i += 2) {
    keyboard.push(rebuildButtons.slice(i, i + 2));
  }
  const romCounts = new Map();
  for (const m of matched) {
    romCounts.set(m.rom, (romCounts.get(m.rom) || 0) + 1);
  }
  const canDiff = matched.length >= 2 && (Boolean(filterLow) || [...romCounts.values()].some((n) => n >= 2));
  if (canDiff) {
    const cleanDiffFilter = filterLow.replace(/[^a-z0-9._-]/g, "").slice(0, 32);
    keyboard.push([{ text: "Diff Latest 2", callback_data: `diff:f:${cleanDiffFilter}` }]);
  }
  if (filterLow) {
    keyboard.push([{ text: "All ROMs", callback_data: "rel:f:" }]);
  } else {
    keyboard.push(
      QUICK_RELEASE_FILTERS.slice(0, 3).map((f) => ({ text: f.label, callback_data: `rel:f:${f.key}` }))
    );
    keyboard.push(
      QUICK_RELEASE_FILTERS.slice(3).map((f) => ({ text: f.label, callback_data: `rel:f:${f.key}` }))
    );
  }
  keyboard.push([
    { text: "Refresh", callback_data: refreshCb },
    { text: "Menu", callback_data: "menu:root" },
  ]);

  return {
    text: lines.join("\n"),
    parse_mode: "HTML",
    reply_markup: { inline_keyboard: keyboard },
  };
}

const DIFF_IMAGE_DELTA_WARN_BYTES = 2 * 1024 * 1024;
const DIFF_CRITICAL_TRACKED_KEYS = [
  "KSU",
  "KSU_SUSFS",
  "NOMOUNT",
  "NTSYNC",
  "LRU_GEN",
  "LRU_GEN_ENABLED",
  "SHADOW_CALL_STACK",
  "TCP_CONG_BBR",
  "WIREGUARD",
  "ZRAM",
];
const DIFF_MANAGER_SCOPED_KEYS = new Set(["KSU", "KSU_SUSFS", "NOMOUNT"]);

export function parseAuditMarker(body) {
  const text = String(body || "");
  const m = text.match(/<!--\s*release-audit:\s*([\s\S]*?)\s*-->/);
  if (!m) return null;
  try {
    const parsed = JSON.parse(m[1]);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

export function parseDiffCommand(rawText) {
  const tokens = String(rawText || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (tokens.length === 0) {
    return { mode: "latest", filter: "" };
  }
  if (tokens.length === 1) {
    const clean = tokens[0].trim();
    if (!/^[A-Za-z0-9._/@+-]{1,128}$/.test(clean)) {
      return { error: "Invalid filter. Usage: /diff [rom] or /diff <tag1> <tag2>" };
    }
    return { mode: "latest", filter: clean.toLowerCase() };
  }
  if (tokens.length === 2) {
    const [olderTag, newerTag] = tokens;
    const tagRe = /^[A-Za-z0-9._/@+-]{1,128}$/;
    if (!tagRe.test(olderTag) || !tagRe.test(newerTag)) {
      return { error: "Invalid release tag. Usage: /diff <tag1> <tag2>" };
    }
    return { mode: "tags", olderTag, newerTag };
  }
  return { error: "Usage: /diff [rom] or /diff <tag1> <tag2>" };
}

export function selectReleasesForDiff(releases, filterQuery = "") {
  const list = Array.isArray(releases) ? releases : [];
  const pub = [];
  for (const rel of list) {
    if (!rel || rel.draft) continue;
    if (isProtectedInternalTag(rel.tag_name)) continue;
    pub.push({ rel, rom: classifyReleaseRom(rel) });
  }
  const filterLow = String(filterQuery || "").trim().toLowerCase();
  if (filterLow) {
    const mappedFilter = SOURCE_KEY_TO_ROM[filterLow] || "";
    const matched = pub.filter(({ rom, rel }) => {
      if (mappedFilter) return rom === mappedFilter;
      return (
        rom.toLowerCase().includes(filterLow) ||
        String(rel.tag_name || "").toLowerCase().includes(filterLow)
      );
    });
    if (matched.length < 2) {
      return { error: `Need at least 2 public releases for '${filterLow}' to compare (found ${matched.length}).` };
    }
    return { older: matched[1].rel, newer: matched[0].rel, rom: matched[0].rom };
  }

  const byRom = new Map();
  for (const item of pub) {
    if (!byRom.has(item.rom)) byRom.set(item.rom, []);
    byRom.get(item.rom).push(item.rel);
  }
  for (const [rom, items] of byRom.entries()) {
    if (items.length >= 2) {
      return { older: items[1], newer: items[0], rom };
    }
  }
  if (pub.length >= 2) {
    return { older: pub[1].rel, newer: pub[0].rel, rom: `${pub[1].rom} vs ${pub[0].rom}` };
  }
  return { error: "Need at least 2 public releases in this repository to compare." };
}

function fmtSignedMiB(deltaBytes) {
  const sign = deltaBytes >= 0 ? "+" : "-";
  return `${sign}${(Math.abs(deltaBytes) / (1024 * 1024)).toFixed(2)} MiB`;
}

function fmtSignedInt(delta) {
  return delta >= 0 ? `+${delta}` : String(delta);
}

function normalizeGhRepoSlug(raw) {
  const s = String(raw || "").trim().replace(/^https?:\/\/(?:www\.)?github\.com\//i, "").replace(/\.git$/i, "").replace(/^\/+|\/+$/g, "");
  return /^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(s) ? s : "";
}

function extractBodyKernelCommit(body) {
  const m = String(body || "").match(/\|\s*\*?\*?Kernel Source\*?\*?\s*\|\s*`([^`@|]+)@[^`|]*`\s*\(`([0-9a-fA-F]{7,40})`\)/);
  if (!m) return { repo: "", commit: "" };
  return { repo: normalizeGhRepoSlug(m[1]), commit: m[2].trim() };
}

export function formatReleaseDiff(olderRel, newerRel, repo, filterKey = "") {
  const oldTag = String(olderRel && olderRel.tag_name ? olderRel.tag_name : "older").trim();
  const newTag = String(newerRel && newerRel.tag_name ? newerRel.tag_name : "newer").trim();
  const oldDate = String((olderRel && (olderRel.published_at || olderRel.created_at)) || "").slice(0, 10) || "-";
  const newDate = String((newerRel && (newerRel.published_at || newerRel.created_at)) || "").slice(0, 10) || "-";
  const oldRom = classifyReleaseRom(olderRel);
  const newRom = classifyReleaseRom(newerRel);
  const romHeading = oldRom === newRom ? oldRom : `${oldRom} -> ${newRom}`;

  const oldUrl = String(
    (olderRel && olderRel.html_url) || `https://github.com/${repo}/releases/tag/${encodeURIComponent(oldTag)}`
  );
  const newUrl = String(
    (newerRel && newerRel.html_url) || `https://github.com/${repo}/releases/tag/${encodeURIComponent(newTag)}`
  );

  const oldAudit = parseAuditMarker(olderRel && olderRel.body);
  const newAudit = parseAuditMarker(newerRel && newerRel.body);

  const oldFallbackSrc = extractBodyKernelCommit(olderRel && olderRel.body);
  const newFallbackSrc = extractBodyKernelCommit(newerRel && newerRel.body);
  const kernelRepo = normalizeGhRepoSlug(
    (newAudit && newAudit.kernel_repo) ||
      (oldAudit && oldAudit.kernel_repo) ||
      newFallbackSrc.repo ||
      oldFallbackSrc.repo
  );
  const oldCommit = String((oldAudit && oldAudit.kernel_commit) || oldFallbackSrc.commit || "").trim();
  const newCommit = String((newAudit && newAudit.kernel_commit) || newFallbackSrc.commit || "").trim();

  const lines = [
    `<b>Release Diff — ${escapeHtml(romHeading)}</b>`,
    `Older: <a href="${escapeHtml(oldUrl)}">${escapeHtml(oldTag)}</a> (${escapeHtml(oldDate)})`,
    `Newer: <a href="${escapeHtml(newUrl)}">${escapeHtml(newTag)}</a> (${escapeHtml(newDate)})`,
  ];

  let compareUrl = "";
  if (oldCommit && newCommit) {
    if (
      oldCommit.toLowerCase() === newCommit.toLowerCase() ||
      newCommit.toLowerCase().startsWith(oldCommit.toLowerCase()) ||
      oldCommit.toLowerCase().startsWith(newCommit.toLowerCase())
    ) {
      lines.push(`Kernel: <code>${escapeHtml(newCommit.slice(0, 12))}</code> (unchanged)`);
    } else {
      lines.push(`Kernel: <code>${escapeHtml(oldCommit.slice(0, 12))}</code> -&gt; <code>${escapeHtml(newCommit.slice(0, 12))}</code>`);
      if (kernelRepo) {
        compareUrl = `https://github.com/${kernelRepo}/compare/${encodeURIComponent(oldCommit.slice(0, 12))}...${encodeURIComponent(newCommit.slice(0, 12))}`;
      }
    }
  }

  const oldEntries = oldAudit && Array.isArray(oldAudit.entries) ? oldAudit.entries : [];
  const newEntries = newAudit && Array.isArray(newAudit.entries) ? newAudit.entries : [];
  const oldByKey = new Map(oldEntries.filter((e) => e && typeof e === "object").map((e) => [String(e.key || ""), e]));
  const warnings = [];
  let comparedAuditRows = 0;

  if (oldEntries.length > 0 && newEntries.length > 0) {
    const ltoRank = { none: 0, thin: 1, full: 2 };
    for (const cur of newEntries) {
      if (!cur || typeof cur !== "object") continue;
      const key = String(cur.key || cur.zip_name || "kernel");
      let prev = oldByKey.get(key);
      if (!prev && oldEntries.length === 1 && newEntries.length === 1 && oldEntries[0] && typeof oldEntries[0] === "object") {
        prev = oldEntries[0];
      }
      if (!prev) continue;
      comparedAuditRows += 1;

      const curImg = Number(cur.image_size_bytes || 0);
      const prevImg = Number(prev.image_size_bytes || 0);
      const imgDelta = curImg > 0 && prevImg > 0 ? curImg - prevImg : 0;

      const findAssetZipSize = (rel, zipName) => {
        const assets = Array.isArray(rel && rel.assets) ? rel.assets : [];
        if (zipName) {
          const exact = assets.find((a) => a && a.name === zipName);
          if (exact && Number(exact.size) > 0) return Number(exact.size);
        }
        const isRestoreZip = (name) => /^restore-boot-/i.test(String(name || ""));
        const firstZip =
          assets.find((a) => a && /\.zip$/i.test(String(a.name || "")) && !isRestoreZip(a.name) && Number(a.size) > 0) ||
          assets.find((a) => a && /\.zip$/i.test(String(a.name || "")) && Number(a.size) > 0);
        return firstZip ? Number(firstZip.size) : 0;
      };
      const curZip = Number(cur.zip_size_bytes || 0) || findAssetZipSize(newerRel, cur.zip_name);
      const prevZip = Number(prev.zip_size_bytes || 0) || findAssetZipSize(olderRel, prev.zip_name);
      const zipDelta = curZip > 0 && prevZip > 0 ? curZip - prevZip : 0;

      const curMod = Number(cur.modules_count || 0);
      const prevMod = Number(prev.modules_count || 0);
      const modDelta = curMod - prevMod;

      const bits = [];
      if (curImg > 0 && prevImg > 0) {
        bits.push(`Image ${fmtMiB(prevImg)} -> ${fmtMiB(curImg)} (${fmtSignedMiB(imgDelta)})`);
        if (Math.abs(imgDelta) >= DIFF_IMAGE_DELTA_WARN_BYTES) {
          warnings.push(`${key}: Image size changed by ${fmtSignedMiB(imgDelta)}`);
        }
      } else if (curImg > 0) {
        bits.push(`Image ${fmtMiB(curImg)}`);
      }
      if (curZip > 0 && prevZip > 0) {
        bits.push(`ZIP ${fmtMiB(prevZip)} -> ${fmtMiB(curZip)} (${fmtSignedMiB(zipDelta)})`);
        if (Math.abs(zipDelta) >= DIFF_IMAGE_DELTA_WARN_BYTES) {
          warnings.push(`${key}: ZIP size changed by ${fmtSignedMiB(zipDelta)}`);
        }
      } else if (curZip > 0) {
        bits.push(`ZIP ${fmtMiB(curZip)}`);
      }
      const prevKmi = prev.kmi && typeof prev.kmi === "object" ? prev.kmi : null;
      const curKmi = cur.kmi && typeof cur.kmi === "object" ? cur.kmi : null;
      if (curKmi || prevKmi) {
        const pSt = String((prevKmi && prevKmi.status) || "").toLowerCase();
        const cSt = String((curKmi && curKmi.status) || "").toLowerCase();
        const cCh = Number((curKmi && curKmi.changed_count) || 0);
        const cRm = Number((curKmi && curKmi.removed_count) || 0);
        const kmiLabel = pSt && cSt && pSt !== cSt ? `KMI ${pSt.toUpperCase()} -> ${cSt.toUpperCase()}` : `KMI ${(cSt || pSt).toUpperCase()}`;
        bits.push(cCh || cRm ? `${kmiLabel} (${cCh} CRC / ${cRm} rm)` : kmiLabel);
        if (cSt === "mismatch") {
          warnings.push(
            pSt === "ok"
              ? `${key}: KMI ABI regressed (ok -> mismatch: ${cCh} CRC changed, ${cRm} removed)`
              : `${key}: KMI ABI mismatch (${cCh} CRC changed, ${cRm} removed)`
          );
        } else if (
          prevKmi &&
          curKmi &&
          prevKmi.digest &&
          curKmi.digest &&
          prevKmi.digest !== curKmi.digest &&
          Number(curKmi.base_symbols || 0) < Number(prevKmi.base_symbols || 0)
        ) {
          warnings.push(`${key}: Base KMI symvers digest changed (${String(prevKmi.digest).slice(0, 8)} -> ${String(curKmi.digest).slice(0, 8)})`);
        }
      }
      if (modDelta !== 0 && (curMod > 0 || prevMod > 0)) {
        bits.push(`Modules ${prevMod} -> ${curMod} (${fmtSignedInt(modDelta)})`);
        if (prevMod > 0 && modDelta < 0) {
          warnings.push(`${key}: Modules dropped (${prevMod} -> ${curMod})`);
        }
      }
      for (const [label, field] of [
        ["LTO", "lto"],
        ["CFI", "cfi"],
        ["KSU", "ksu"],
        ["SUSFS", "susfs"],
        ["NoMount", "nomount"],
        ["TCP", "tcp_cong"],
      ]) {
        const pv = String(prev[field] || "");
        const cv = String(cur[field] || "");
        if (pv !== cv && (pv || cv)) {
          bits.push(`${label} ${pv || "none"} -> ${cv || "none"}`);
        }
      }
      if (prev.cfi === "y" && cur.cfi === "n") {
        warnings.push(`${key}: CFI disabled (y -> n)`);
      }
      if (prev.lto in ltoRank && cur.lto in ltoRank && ltoRank[cur.lto] < ltoRank[prev.lto]) {
        warnings.push(`${key}: LTO downgraded (${prev.lto} -> ${cur.lto})`);
      }

      const prevTracked = prev.tracked && typeof prev.tracked === "object" ? prev.tracked : {};
      const curTracked = cur.tracked && typeof cur.tracked === "object" ? cur.tracked : {};
      const syms = [...new Set([...Object.keys(prevTracked), ...Object.keys(curTracked)])].sort();
      const cfgChanges = [];
      for (const sym of syms) {
        const ov = prevTracked[sym];
        const nv = curTracked[sym];
        if (ov === nv) continue;
        if (ov === undefined) cfgChanges.push(`+CONFIG_${sym}=${nv}`);
        else if (nv === undefined) cfgChanges.push(`-CONFIG_${sym}`);
        else cfgChanges.push(`CONFIG_${sym}:${ov}->${nv}`);
      }
      const sameTarget = String(prev.key || "") === key;
      for (const sym of DIFF_CRITICAL_TRACKED_KEYS) {
        if (!sameTarget && DIFF_MANAGER_SCOPED_KEYS.has(sym)) continue;
        const ov = prevTracked[sym];
        const nv = curTracked[sym];
        if ((ov === "y" || ov === "m") && nv !== "y" && nv !== "m") {
          warnings.push(`${key}: Feature dropped: CONFIG_${sym} (was ${ov})`);
        }
      }

      lines.push("");
      lines.push(`<b>${escapeHtml(key)}</b>`);
      if (bits.length > 0) {
        lines.push(`  ${escapeHtml(bits.join(" | "))}`);
      }
      if (cfgChanges.length > 0) {
        const shown = cfgChanges.slice(0, 6).map((c) => `<code>${escapeHtml(c)}</code>`).join(", ");
        const extra = cfgChanges.length > 6 ? ` (+${cfgChanges.length - 6} more)` : "";
        lines.push(`  Config: ${shown}${extra}`);
      } else {
        lines.push("  Config: No tracked changes");
      }
    }
  }

  // Fallback asset summary (covers LKM releases or legacy releases without audit entries)
  if (comparedAuditRows === 0) {
    const oldAssets = (Array.isArray(olderRel && olderRel.assets) ? olderRel.assets : [])
      .filter((a) => a && !String(a.name || "").endsWith(".sha256") && String(a.name || "") !== "SHA256SUMS.txt");
    const newAssets = (Array.isArray(newerRel && newerRel.assets) ? newerRel.assets : [])
      .filter((a) => a && !String(a.name || "").endsWith(".sha256") && String(a.name || "") !== "SHA256SUMS.txt");
    const oldNames = new Set(oldAssets.map((a) => String(a.name || "")));
    const newNames = new Set(newAssets.map((a) => String(a.name || "")));
    const added = newAssets.filter((a) => !oldNames.has(String(a.name || ""))).map((a) => `${a.name} (${fmtMiB(a.size)})`);
    const removed = oldAssets.filter((a) => !newNames.has(String(a.name || ""))).map((a) => String(a.name || ""));
    lines.push("");
    lines.push(`Assets: ${oldAssets.length} -&gt; ${newAssets.length}`);
    if (added.length > 0) {
      const shown = added.slice(0, 4).map((s) => escapeHtml(s)).join(", ");
      lines.push(`  Added: ${shown}${added.length > 4 ? ` (+${added.length - 4} more)` : ""}`);
    }
    if (removed.length > 0) {
      const shown = removed.slice(0, 4).map((s) => escapeHtml(s)).join(", ");
      lines.push(`  Removed: ${shown}${removed.length > 4 ? ` (+${removed.length - 4} more)` : ""}`);
    }
    if (added.length === 0 && removed.length === 0) {
      lines.push("  Same asset filenames across both releases.");
    }
  }

  if (warnings.length > 0) {
    lines.push("");
    lines.push("<b>Alerts</b>");
    for (const w of warnings.slice(0, 5)) {
      lines.push(`[WARN] ${escapeHtml(w)}`);
    }
    if (warnings.length > 5) {
      lines.push(`[WARN] (+${warnings.length - 5} more)`);
    }
  }

  let text = "";
  if (lines.join("\n").length <= 3900) {
    text = lines.join("\n");
  } else {
    const kept = [];
    let used = 0;
    for (const ln of lines) {
      const cost = ln.length + (kept.length > 0 ? 1 : 0);
      if (used + cost > 3860) break;
      kept.push(ln);
      used += cost;
    }
    kept.push("... (truncated)");
    text = kept.join("\n");
  }

  const cleanFilter = String(filterKey || "").trim().toLowerCase().replace(/[^a-z0-9._-]/g, "").slice(0, 32);
  const keyboard = [
    [
      { text: "Older Release", url: oldUrl },
      { text: "Newer Release", url: newUrl },
    ],
  ];
  if (compareUrl) {
    keyboard.push([{ text: "Compare Kernel Commits", url: compareUrl }]);
  }
  keyboard.push([
    { text: "Releases", callback_data: `rel:f:${cleanFilter}` },
    { text: "Menu", callback_data: "menu:root" },
  ]);

  return {
    text,
    parse_mode: "HTML",
    reply_markup: { inline_keyboard: keyboard },
  };
}

async function resolveDiffReleaseByTag(env, repo, tag, listCache) {
  const byTag = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases/tags/${encodeURIComponent(tag)}`);
  if (byTag.ok) {
    return { ok: true, rel: await byTag.json() };
  }
  if (byTag.status === 404) {
    if (!listCache.promise) {
      listCache.promise = ghFetch(env, `/repos/${repo}/releases?per_page=50`)
        .then(async (res) => {
          if (!res.ok) return { ok: false, status: res.status, list: [] };
          const arr = await res.json().catch(() => []);
          return { ok: true, status: res.status, list: Array.isArray(arr) ? arr : [] };
        })
        .catch(() => ({ ok: false, status: 500, list: [] }));
    }
    const cached = await listCache.promise;
    if (cached.ok) {
      const hit = cached.list.find((r) => r && String(r.tag_name || "") === tag);
      if (hit) return { ok: true, rel: hit };
    }
  }
  return { ok: false, status: byTag.status };
}

async function renderDiffMessage(env, rawArgs = "") {
  const parsed = parseDiffCommand(rawArgs);
  if (!parsed || parsed.error) {
    return { text: `Error: ${parsed ? parsed.error : "Invalid /diff arguments."}` };
  }
  const repo = repoFromEnv(env);
  if (parsed.mode === "tags") {
    const listCache = { promise: null };
    const [r1, r2] = await Promise.all([
      resolveDiffReleaseByTag(env, repo, parsed.olderTag, listCache),
      resolveDiffReleaseByTag(env, repo, parsed.newerTag, listCache),
    ]);
    if (!r1.ok) {
      return { text: `Release tag '${parsed.olderTag}' not found (HTTP ${r1.status}).` };
    }
    if (!r2.ok) {
      return { text: `Release tag '${parsed.newerTag}' not found (HTTP ${r2.status}).` };
    }
    return formatReleaseDiff(r1.rel, r2.rel, repo, "");
  }

  const res = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases?per_page=100`);
  if (!res.ok) {
    const hint = res.status === 403 ? "\nEnsure GH_TOKEN has Contents: Read-only." : "";
    return { text: `Failed to fetch releases (HTTP ${res.status}).${hint}` };
  }
  const releases = await res.json();
  const pick = selectReleasesForDiff(releases, parsed.filter);
  if (pick.error) {
    return {
      text: pick.error,
      reply_markup: {
        inline_keyboard: [[{ text: "Releases", callback_data: "rel:f:" }, { text: "Menu", callback_data: "menu:root" }]],
      },
    };
  }
  return formatReleaseDiff(pick.older, pick.newer, repo, parsed.filter);
}

const STATS_WORKFLOW_NAMES = new Set([
  "Build Kernel AOSPA",
  "Build AOSPA LKM",
  "Build Kernel AOSP",
  "Build Kernel Bouquet / Melt",
  "Build Kernel Custom",
  "Smart Auto-Build",
  "Reproduce Build",
]);

const STATS_QUICK_FILTERS = [
  { key: "", label: "All" },
  { key: "aospa", label: "AOSPA" },
  { key: "lkm", label: "AOSPA LKM" },
  { key: "melt", label: "Melt" },
];

function fmtDurationSec(sec) {
  if (!Number.isFinite(sec) || sec < 0) return "-";
  const total = Math.round(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
  if (m > 0) return `${m}m ${String(s).padStart(2, "0")}s`;
  return `${s}s`;
}

function matchesStatsWorkflowFilter(wfName, filterLow) {
  if (!filterLow) return true;
  const low = String(wfName || "").toLowerCase();
  if (filterLow === "lkm" || filterLow === "aospa-lkm") return low === "build aospa lkm";
  if (filterLow === "aospa" || filterLow === "aospa-shadedark") return low === "build kernel aospa";
  if (filterLow === "melt" || filterLow === "glow" || filterLow === "bouquet") return low === "build kernel bouquet / melt";
  if (
    filterLow === "aosp" ||
    filterLow === "evox" ||
    filterLow === "evolutionx" ||
    filterLow === "evolution-x" ||
    filterLow === "pixelos" ||
    filterLow === "los" ||
    filterLow === "lineage" ||
    filterLow === "crdroid" ||
    filterLow === "infinityx" ||
    filterLow === "lunaris"
  ) {
    return low === "build kernel aosp";
  }
  if (filterLow === "auto" || filterLow === "auto-build") return low === "smart auto-build";
  if (filterLow === "custom") return low === "build kernel custom";
  if (filterLow === "reproduce" || filterLow === "rebuild") return low === "reproduce build";
  return low.includes(filterLow);
}

export function renderCheckCommandMessage() {
  const oneliner = [
    "su -c '",
    "uname -a;",
    "ls -l /dev/ntsync 2>&1;",
    "cat /sys/kernel/mm/lru_gen/enabled /sys/kernel/mm/lru_gen/min_ttl_ms 2>&1;",
    "cat /proc/sys/net/ipv4/tcp_congestion_control 2>&1;",
    "cat /sys/block/zram0/comp_algorithm 2>&1;",
    "dmesg | grep -iE \"disagrees about version|Invalid module format|unknown symbol\" | head -n 10",
    "'",
  ].join(" ");
  const lines = [
    "<b>On-Device Kernel Health Check</b>",
    "",
    "If you flashed a recent ZIP from this builder (installed automatically):",
    "<pre>su -c 'sh /sdcard/marble-kernel-backup/kb-check.sh'</pre>",
    "",
    "Safe auto-fix mode (service.d perms, orphan ntsync.sh, /dev/ntsync perms):",
    "<pre>su -c 'sh /sdcard/marble-kernel-backup/kb-check.sh --doctor'</pre>",
    "",
    "Compact report for /verify:",
    "<pre>su -c 'sh /sdcard/marble-kernel-backup/kb-check.sh --brief'</pre>",
    "",
    "Quick read-only Termux one-liner (any kernel):",
    `<pre>${escapeHtml(oneliner)}</pre>`,
  ];
  return {
    text: lines.join("\n"),
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [[{ text: "Menu", callback_data: "menu:root" }]],
    },
  };
}

export function summarizeBuildStats(runs, releases, repo, filterQuery = "") {
  const filterLow = String(filterQuery || "").trim().toLowerCase();
  const cleanFilter = filterLow.replace(/[^a-z0-9._-]/g, "").slice(0, 32);
  const runList = Array.isArray(runs) ? runs : [];
  const relList = Array.isArray(releases) ? releases : [];

  const groups = new Map();
  let totalCompleted = 0;
  let totalOk = 0;
  let totalFail = 0;
  let totalCancel = 0;

  for (const run of runList) {
    if (!run || run.status !== "completed") continue;
    const name = String(run.name || "").trim();
    if (!STATS_WORKFLOW_NAMES.has(name)) continue;
    if (!matchesStatsWorkflowFilter(name, filterLow)) continue;
    if (!groups.has(name)) {
      groups.set(name, { ok: 0, fail: 0, cancel: 0, durations: [] });
    }
    const g = groups.get(name);
    totalCompleted += 1;
    if (run.conclusion === "success") {
      g.ok += 1;
      totalOk += 1;
    } else if (run.conclusion === "cancelled" || run.conclusion === "skipped") {
      g.cancel += 1;
      totalCancel += 1;
    } else {
      g.fail += 1;
      totalFail += 1;
    }
    const tStart = Date.parse(String(run.run_started_at || run.created_at || ""));
    const tEnd = Date.parse(String(run.updated_at || ""));
    if (Number.isFinite(tStart) && Number.isFinite(tEnd)) {
      const sec = Math.round((tEnd - tStart) / 1000);
      if (sec >= 5 && sec <= 21600) {
        g.durations.push(sec);
      }
    }
  }

  const mappedRomFilter = SOURCE_KEY_TO_ROM[filterLow] || "";
  const relsByRom = new Map();
  for (const rel of relList) {
    if (!rel || rel.draft) continue;
    if (isProtectedInternalTag(rel.tag_name)) continue;
    const rom = classifyReleaseRom(rel);
    if (filterLow) {
      const romMatch = mappedRomFilter ? rom === mappedRomFilter : rom.toLowerCase().includes(filterLow);
      if (!romMatch) continue;
    }
    const audit = parseAuditMarker(rel.body);
    if (!audit || !Array.isArray(audit.entries) || audit.entries.length === 0) continue;
    if (!relsByRom.has(rom)) relsByRom.set(rom, []);
    relsByRom.get(rom).push({ rel, audit });
  }

  const heading = filterLow ? `Build Stats — ${filterLow}` : "Build Stats";
  const lines = [`<b>${escapeHtml(heading)}</b> (${escapeHtml(repo)})`];

  if (totalCompleted === 0 && relsByRom.size === 0) {
    lines.push("");
    lines.push(
      filterLow
        ? `No completed build runs or audited releases found for filter <code>${escapeHtml(filterLow)}</code>.`
        : "No completed build runs or audited releases found yet."
    );
  } else {
    if (totalCompleted > 0) {
      const denom = totalOk + totalFail;
      const rateText = denom > 0 ? `${Math.round((totalOk / denom) * 100)}%` : "n/a";
      lines.push("");
      lines.push(
        `<b>Workflow Runs</b> (${totalCompleted} completed | ${totalOk} ok, ${totalFail} fail, ${totalCancel} cancel | Rate: ${rateText})`
      );
      const sorted = [...groups.entries()].sort(
        (a, b) => b[1].ok + b[1].fail + b[1].cancel - (a[1].ok + a[1].fail + a[1].cancel)
      );
      for (const [name, g] of sorted.slice(0, 6)) {
        const d = g.ok + g.fail;
        const pct = d > 0 ? `${Math.round((g.ok / d) * 100)}%` : "n/a";
        let durPart = "";
        if (g.durations.length > 0) {
          const avg = g.durations.reduce((acc, v) => acc + v, 0) / g.durations.length;
          const minD = Math.min(...g.durations);
          const maxD = Math.max(...g.durations);
          durPart = ` | avg ${fmtDurationSec(avg)} (${fmtDurationSec(minD)}-${fmtDurationSec(maxD)})`;
        }
        lines.push(`- <b>${escapeHtml(name)}</b>: ${g.ok}/${d} (${pct})${escapeHtml(durPart)}`);
      }
    }

    if (relsByRom.size > 0) {
      lines.push("");
      lines.push("<b>Release Trends (Image / Ccache)</b>");
      const orderedRoms = [
        ...RELEASE_ROM_ORDER.filter((r) => relsByRom.has(r)),
        ...[...relsByRom.keys()].filter((r) => !RELEASE_ROM_ORDER.includes(r)),
      ];
      for (const rom of orderedRoms.slice(0, 5)) {
        const list = relsByRom.get(rom);
        const latestEntry = list[0].audit.entries[0] || {};
        const prevEntry = list[1] && list[1].audit.entries[0] ? list[1].audit.entries[0] : null;
        const bits = [];
        const curImg = Number(latestEntry.image_size_bytes || 0);
        const prevImg = prevEntry ? Number(prevEntry.image_size_bytes || 0) : 0;
        if (curImg > 0) {
          if (prevImg > 0) {
            bits.push(`Image ${fmtMiB(curImg)} (${fmtSignedMiB(curImg - prevImg)})`);
          } else {
            bits.push(`Image ${fmtMiB(curImg)}`);
          }
        }
        const curHit = latestEntry.ccache_hit_rate_pct;
        const prevHit = prevEntry ? prevEntry.ccache_hit_rate_pct : undefined;
        if (typeof curHit === "number" && Number.isFinite(curHit)) {
          let ccTag = "";
          if (typeof prevHit === "number" && Number.isFinite(prevHit) && prevHit >= 70 && curHit < 50) {
            ccTag = " [COLD]";
          } else if (curHit < 40) {
            ccTag = " [LOW]";
          }
          bits.push(`ccache ${curHit.toFixed(1)}%${ccTag}`);
        }
        const dur = latestEntry.duration_seconds;
        if (typeof dur === "number" && Number.isFinite(dur) && dur > 0) {
          bits.push(fmtDurationSec(dur));
        }
        if (bits.length > 0) {
          lines.push(`- <b>${escapeHtml(rom)}</b>: ${escapeHtml(bits.join(" | "))}`);
        }
      }
    }
  }

  let text = "";
  if (lines.join("\n").length <= 3900) {
    text = lines.join("\n");
  } else {
    const kept = [];
    let used = 0;
    for (const ln of lines) {
      const cost = ln.length + (kept.length > 0 ? 1 : 0);
      if (used + cost > 3860) break;
      kept.push(ln);
      used += cost;
    }
    kept.push("... (truncated)");
    text = kept.join("\n");
  }

  return {
    text,
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [
        STATS_QUICK_FILTERS.map((f) => ({
          text: f.key === cleanFilter ? `[${f.label}]` : f.label,
          callback_data: `stats:f:${f.key}`,
        })),
        [
          { text: "Refresh", callback_data: `stats:f:${cleanFilter}` },
          { text: "Health", callback_data: "health:refresh" },
          { text: "Menu", callback_data: "menu:root" },
        ],
      ],
    },
  };
}

async function renderStatsMessage(env, filterQuery = "") {
  const repo = repoFromEnv(env);
  const [runsRes, relsRes] = await Promise.all([
    ghFetch(env, `/repos/${repo}/actions/runs?per_page=50`),
    fetchGitHubPublicFallback(env, `/repos/${repo}/releases?per_page=30`),
  ]);
  if (!runsRes.ok && !relsRes.ok) {
    return {
      text: `Failed to fetch build stats (runs HTTP ${runsRes.status}, releases HTTP ${relsRes.status}).`,
      reply_markup: {
        inline_keyboard: [[{ text: "Retry", callback_data: "stats:f:" }, { text: "Menu", callback_data: "menu:root" }]],
      },
    };
  }
  const runsPayload = runsRes.ok ? await runsRes.json().catch(() => ({})) : {};
  const relsPayload = relsRes.ok ? await relsRes.json().catch(() => []) : [];
  const runs = Array.isArray(runsPayload.workflow_runs) ? runsPayload.workflow_runs : [];
  const rels = Array.isArray(relsPayload) ? relsPayload : [];
  return summarizeBuildStats(runs, rels, repo, filterQuery);
}

const ACTIVE_RUN_STATUSES = new Set(["queued", "in_progress", "waiting", "pending", "requested"]);

export function findStaleDuplicateRuns(runs) {
  const active = (Array.isArray(runs) ? runs : []).filter(
    (r) => r && ACTIVE_RUN_STATUSES.has(String(r.status || "").toLowerCase())
  );
  const groups = new Map();
  for (const run of active) {
    const wfKey = String(run.workflow_id || run.name || "workflow");
    const branchKey = String(run.head_branch || "default");
    const groupKey = `${wfKey}::${branchKey}`;
    if (!groups.has(groupKey)) groups.set(groupKey, []);
    groups.get(groupKey).push(run);
  }
  const stale = [];
  for (const list of groups.values()) {
    if (list.length <= 1) continue;
    list.sort((a, b) => {
      const ta = Date.parse(a.created_at || "") || 0;
      const tb = Date.parse(b.created_at || "") || 0;
      if (tb !== ta) return tb - ta;
      return Number(b.run_number || b.id || 0) - Number(a.run_number || a.id || 0);
    });
    for (const oldRun of list.slice(1)) {
      stale.push(oldRun);
    }
  }
  return stale;
}

export function summarizeQueueRuns(runs, repo, nowMs = Date.now()) {
  const active = (Array.isArray(runs) ? runs : [])
    .filter((r) => r && ACTIVE_RUN_STATUSES.has(String(r.status || "").toLowerCase()))
    .sort((a, b) => (Date.parse(b.created_at || "") || 0) - (Date.parse(a.created_at || "") || 0));
  const stale = findStaleDuplicateRuns(active);
  const staleIds = new Set(stale.map((r) => String(r.id)));

  const lines = [`<b>Active Build Queue</b> — <code>${escapeHtml(repo)}</code>`];
  const keyboard = [];

  if (active.length === 0) {
    lines.push("");
    lines.push("No queued or running workflows right now.");
  } else {
    lines.push(`Active: <b>${active.length}</b>${stale.length > 0 ? ` (${stale.length} stale duplicate${stale.length > 1 ? "s" : ""})` : ""}`);
    lines.push("");
    for (const run of active.slice(0, 8)) {
      const st = String(run.status || "").toUpperCase();
      const startedMs = Date.parse(run.run_started_at || run.created_at || "");
      const elapsedSec = Number.isFinite(startedMs) && startedMs > 0 ? Math.max(0, Math.round((nowMs - startedMs) / 1000)) : 0;
      const elapsedStr = elapsedSec > 0 ? fmtDurationSec(elapsedSec) : "just now";
      const dupMark = staleIds.has(String(run.id)) ? " [STALE DUP]" : "";
      const wfName = String(run.name || "Workflow");
      const branch = String(run.head_branch || "main");
      const runNum = run.run_number ? `#${run.run_number}` : `#${run.id}`;
      const runUrl = run.html_url || `https://github.com/${repo}/actions/runs/${run.id}`;
      lines.push(
        `- [${escapeHtml(st)}] <a href="${escapeHtml(runUrl)}">${escapeHtml(wfName)} ${escapeHtml(runNum)}</a> (${escapeHtml(branch)}, ${escapeHtml(elapsedStr)})${dupMark}`
      );
      if (keyboard.length < 5 && run.id) {
        keyboard.push([
          { text: `Cancel ${runNum} (${wfName.slice(0, 18)})`, callback_data: `queue:cancel:${run.id}` },
        ]);
      }
    }
    if (active.length > 8) {
      lines.push(`... (+${active.length - 8} more active runs)`);
    }
    if (stale.length > 0) {
      keyboard.push([
        { text: `Cancel Stale Duplicates (${stale.length})`, callback_data: "queue:dedup" },
      ]);
    }
  }

  keyboard.push([
    { text: "Refresh Queue", callback_data: "queue:refresh" },
    { text: "Status", callback_data: "status:refresh" },
    { text: "Menu", callback_data: "menu:root" },
  ]);

  return {
    text: lines.join("\n"),
    parse_mode: "HTML",
    reply_markup: { inline_keyboard: keyboard },
  };
}

async function renderQueueMessage(env) {
  const repo = repoFromEnv(env);
  const res = await ghFetch(env, `/repos/${repo}/actions/runs?per_page=30`);
  if (!res.ok) {
    return {
      text: `Failed to fetch workflow queue (HTTP ${res.status}).`,
      reply_markup: {
        inline_keyboard: [[{ text: "Retry", callback_data: "queue:refresh" }, { text: "Menu", callback_data: "menu:root" }]],
      },
    };
  }
  const payload = await res.json().catch(() => ({}));
  const runs = Array.isArray(payload.workflow_runs) ? payload.workflow_runs : [];
  return summarizeQueueRuns(runs, repo);
}

export function isValidRollbackTag(tag) {
  const clean = String(tag || "").trim();
  if (!clean || isProtectedInternalTag(clean)) return false;
  return /^[A-Za-z0-9._-]{1,48}$/.test(clean);
}

export function summarizeRollbackCandidates(releases, repo, filterQuery = "") {
  const cleanFilter = String(filterQuery || "").trim().toLowerCase().replace(/[^a-z0-9._-]/g, "").slice(0, 24);
  const filterRom = cleanFilter ? (SOURCE_KEY_TO_ROM[cleanFilter] || "") : "";
  const flashableZipsOf = (rel) =>
    (Array.isArray(rel && rel.assets) ? rel.assets : []).filter(
      (a) => a && /\.zip$/i.test(String(a.name || "")) && !/^restore-boot-/i.test(String(a.name || ""))
    );
  const valid = (Array.isArray(releases) ? releases : []).filter((rel) => {
    if (!rel || rel.draft) return false;
    const tag = String(rel.tag_name || "").trim();
    if (!isValidRollbackTag(tag)) return false;
    if (flashableZipsOf(rel).length === 0) return false;
    if (!cleanFilter) return true;
    const rom = classifyReleaseRom(rel);
    if (filterRom && rom.toLowerCase() === filterRom.toLowerCase()) return true;
    const hay = `${tag} ${rel.name || ""} ${rom}`.toLowerCase();
    return hay.includes(cleanFilter);
  });

  const picked = valid.slice(0, 5);
  const lines = [
    `<b>Fast Rollback</b> — <code>${escapeHtml(repo)}</code>${cleanFilter ? ` (filter: <code>${escapeHtml(cleanFilter)}</code>)` : ""}`,
  ];
  const keyboard = [];

  if (picked.length === 0) {
    lines.push("");
    lines.push("No published rollback candidates found for this filter.");
  } else {
    lines.push("Select a verified release to re-post to Public or trigger a pinned rebuild:");
    lines.push("");
    for (const rel of picked) {
      const tag = String(rel.tag_name || "").trim();
      const date = String(rel.published_at || rel.created_at || "").slice(0, 10) || "n/a";
      const rom = classifyReleaseRom(rel);
      const body = String(rel.body || "");
      const auditMatch = body.match(/<!--\s*release-audit:\s*([\s\S]*?)\s*-->/);
      let kmiTag = "";
      if (auditMatch) {
        try {
          const parsed = JSON.parse(auditMatch[1]);
          const first = parsed && Array.isArray(parsed.entries) ? parsed.entries[0] : null;
          if (first && first.kmi && first.kmi.status) {
            kmiTag = ` | KMI ${String(first.kmi.status).toUpperCase()}`;
          }
        } catch {
          // ignore malformed audit marker
        }
      }
      const zips = flashableZipsOf(rel);
      const url = rel.html_url || `https://github.com/${repo}/releases/tag/${encodeURIComponent(tag)}`;
      lines.push(
        `- <a href="${escapeHtml(url)}">${escapeHtml(tag)}</a> (${escapeHtml(rom)}, ${escapeHtml(date)}, ${zips.length} ZIP${zips.length === 1 ? "" : "s"}${escapeHtml(kmiTag)})`
      );
      keyboard.push([{ text: `Rollback: ${tag}`, callback_data: `rb:ask:${tag}` }]);
    }
  }

  keyboard.push([
    { text: "All", callback_data: "rb:list:" },
    { text: "AOSPA", callback_data: "rb:list:aospa" },
    { text: "EvoX", callback_data: "rb:list:evolutionx" },
    { text: "Melt", callback_data: "rb:list:melt" },
  ]);
  keyboard.push([
    { text: "Queue", callback_data: "queue:refresh" },
    { text: "Menu", callback_data: "menu:root" },
  ]);

  return {
    text: lines.join("\n"),
    parse_mode: "HTML",
    reply_markup: { inline_keyboard: keyboard },
  };
}

export function renderRollbackConfirm(tag, repo) {
  if (!isValidRollbackTag(tag)) return null;
  const relUrl = `https://github.com/${repo}/releases/tag/${encodeURIComponent(tag)}`;
  return {
    text: [
      `<b>Confirm Rollback: <code>${escapeHtml(tag)}</code></b>`,
      `Release: <a href="${escapeHtml(relUrl)}">${escapeHtml(tag)}</a>`,
      "",
      "- <b>Re-Post to Public</b>: re-publishes this verified release ZIP &amp; checksum to Telegram channel (promote-release.yml, force=true).",
      "- <b>Pinned Rebuild</b>: re-builds exact pinned commits from this release (reproduce.yml).",
    ].join("\n"),
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Re-Post to Public", callback_data: `rb:repost:${tag}` },
          { text: "Pinned Rebuild", callback_data: `rb:rebuild:${tag}` },
        ],
        [
          { text: "Back to Rollback", callback_data: "rb:list:" },
          { text: "Menu", callback_data: "menu:root" },
        ],
      ],
    },
  };
}

async function renderRollbackMessage(env, filterQuery = "") {
  const repo = repoFromEnv(env);
  const res = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases?per_page=50`);
  if (!res.ok) {
    return {
      text: `Failed to fetch releases for rollback (HTTP ${res.status}).`,
      reply_markup: {
        inline_keyboard: [[{ text: "Retry", callback_data: "rb:list:" }, { text: "Menu", callback_data: "menu:root" }]],
      },
    };
  }
  const releases = await res.json().catch(() => []);
  return summarizeRollbackCandidates(releases, repo, filterQuery);
}

async function renderReleasesMessage(env, filterQuery = "") {
  const repo = repoFromEnv(env);
  const res = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases?per_page=100`);
  if (!res.ok) {
    const hint = res.status === 403 ? "\nEnsure GH_TOKEN has Contents: Read-only." : "";
    return {
      text: `Failed to fetch releases (HTTP ${res.status}).${hint}`,
      reply_markup: {
        inline_keyboard: [[{ text: "Retry", callback_data: `rel:f:${String(filterQuery || "").trim().toLowerCase().replace(/[^a-z0-9._-]/g, "").slice(0, 32)}` }]],
      },
    };
  }
  const releases = await res.json();
  return summarizeRomReleases(releases, repo, filterQuery);
}

async function renderReleaseRebuildConfirm(env, relId) {
  const repo = repoFromEnv(env);
  const res = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases/${encodeURIComponent(relId)}`);
  if (!res.ok) {
    return { error: `Failed to load release #${relId} (HTTP ${res.status})` };
  }
  const rel = await res.json();
  const tag = String(rel.tag_name || "").trim();
  if (!tag) return { error: `Release #${relId} has no tag_name` };
  const rom = classifyReleaseRom(rel);
  const dateStr = String(rel.published_at || rel.created_at || "").slice(0, 10) || "-";
  return {
    text: [
      `Confirm Rebuild`,
      `ROM: ${rom}`,
      `Tag: ${tag}`,
      `Published: ${dateStr}`,
      `Workflow: reproduce.yml`,
    ].join("\n"),
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Confirm & Rebuild", callback_data: `rel:go:${relId}` },
          { text: "Back", callback_data: "rel:f:" },
        ],
        [{ text: "Menu", callback_data: "menu:root" }],
      ],
    },
  };
}

export function repoFromEnv(env) {
  let raw = String(env.GH_REPO || DEFAULT_REPO).trim();
  if (!raw) return DEFAULT_REPO;
  raw = raw
    .replace(/^https?:\/\/github\.com\//i, "")
    .replace(/^\/+|\/+$/g, "")
    .replace(/\.git$/i, "");
  if (!/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(raw)) {
    throw new Error(`Invalid GH_REPO ('${raw}'); use owner/repo format.`);
  }
  return raw;
}

function sanitizeError(err, env) {
  let msg = err && err.message ? String(err.message) : String(err || "Unknown error");
  for (const secret of [env && env.GH_TOKEN, env && env.TELEGRAM_BOT_TOKEN, env && env.TELEGRAM_WEBHOOK_SECRET]) {
    const s = String(secret || "").trim();
    if (s && s.length >= 6) {
      msg = msg.split(s).join("[redacted]");
    }
  }
  return msg.slice(0, 180);
}

function refFromEnv(env) {
  return String(env.GH_REF || DEFAULT_REF).trim() || DEFAULT_REF;
}

async function ghFetch(env, path, init = {}) {
  const token = String(env.GH_TOKEN || "").trim();
  if (!token) throw new Error("GH_TOKEN is not configured in Cloudflare Worker Secrets.");
  const url = `https://api.github.com${path}`;
  return fetch(url, {
    ...init,
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${token}`,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": USER_AGENT,
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(init.headers || {}),
    },
  });
}

async function dispatchWorkflow(env, payload) {
  const repo = repoFromEnv(env);
  const ref = refFromEnv(env);
  const res = await ghFetch(
    env,
    `/repos/${repo}/actions/workflows/${encodeURIComponent(payload.workflow)}/dispatches`,
    {
      method: "POST",
      body: JSON.stringify({ ref, inputs: payload.inputs }),
    }
  );
  if (res.status === 204 || res.ok) {
    return { ok: true, actionsUrl: `https://github.com/${repo}/actions/workflows/${payload.workflow}` };
  }
  let detail = `HTTP ${res.status}`;
  try {
    const body = await res.json();
    if (body && body.message) detail = `${detail}: ${body.message}`;
  } catch {
    // ignore
  }
  return { ok: false, error: detail };
}

function statusIcon(run) {
  if (run.status === "queued" || run.status === "waiting" || run.status === "pending") return "[WAIT]";
  if (run.status === "in_progress") return "[RUN]";
  if (run.conclusion === "success") return "[OK]";
  if (run.conclusion === "cancelled") return "[CANCEL]";
  if (run.conclusion === "failure") return "[FAIL]";
  return "[INFO]";
}

async function renderStatusMessage(env) {
  const repo = repoFromEnv(env);
  const res = await ghFetch(env, `/repos/${repo}/actions/runs?per_page=25`);
  if (!res.ok) {
    return {
      text: `Failed to fetch workflow status (HTTP ${res.status}).`,
      reply_markup: {
        inline_keyboard: [[{ text: "Retry", callback_data: "status:refresh" }]],
      },
    };
  }
  const data = await res.json();
  const allRuns = Array.isArray(data.workflow_runs) ? data.workflow_runs : [];
  if (allRuns.length === 0) {
    return {
      text: "No workflow runs found.",
      reply_markup: {
        inline_keyboard: [[{ text: "Menu", callback_data: "menu:root" }]],
      },
    };
  }
  const isActive = (r) => r.status === "in_progress" || r.status === "queued" || r.status === "waiting" || r.status === "pending";
  const buildRuns = allRuns.filter((r) => isActive(r) || BUILD_WORKFLOW_NAMES.has(r.name));
  const runs = (buildRuns.length > 0 ? buildRuns : allRuns).slice(0, 6);
  const stamp = new Date().toISOString().slice(11, 19);
  const lines = [`Build Status (${repo})`, ""];
  const cancelRow = [];
  const logsRow = [];
  for (const r of runs) {
    const state = r.status === "completed" ? r.conclusion || "done" : r.status;
    lines.push(`${statusIcon(r)} ${r.name} #${r.run_number} — ${state}`);
    if (isActive(r) && cancelRow.length < 3) {
      cancelRow.push({ text: `Cancel #${r.run_number}`, callback_data: `cancel:${r.id}` });
    }
    if ((r.conclusion === "failure" || r.conclusion === "timed_out") && logsRow.length < 2) {
      logsRow.push({ text: `Logs #${r.run_number}`, callback_data: `logs:${r.id}` });
    }
  }
  lines.push("", `Updated ${stamp} UTC`);
  const keyboard = [];
  if (cancelRow.length > 0) keyboard.push(cancelRow);
  if (logsRow.length > 0) keyboard.push(logsRow);
  keyboard.push([
    { text: "Refresh", callback_data: "status:refresh" },
    { text: "Open Actions", url: `https://github.com/${repo}/actions` },
    { text: "Menu", callback_data: "menu:root" },
  ]);
  return { text: lines.join("\n"), reply_markup: { inline_keyboard: keyboard } };
}

async function cancelWorkflowRun(env, runId) {
  const repo = repoFromEnv(env);
  const res = await ghFetch(env, `/repos/${repo}/actions/runs/${encodeURIComponent(runId)}/cancel`, {
    method: "POST",
  });
  if (res.status === 202 || res.ok) return { ok: true };
  return { ok: false, error: `HTTP ${res.status}` };
}

export async function tgApi(env, method, body) {
  const token = String(env.TELEGRAM_BOT_TOKEN || "").trim();
  if (!token) return null;
  const res = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (
    data &&
    data.ok === false &&
    body &&
    body.parse_mode &&
    /can't parse entities|unsupported start tag/i.test(String(data.description || "")) &&
    (method === "sendMessage" || method === "editMessageText" || method === "editMessageCaption")
  ) {
    const stripHtml = (s) =>
      s
        .replace(/<\/?(?:b|i|u|s|code|pre|blockquote|a)(?:\s[^>]*)?>/gi, "")
        .replace(/&lt;/g, "<")
        .replace(/&gt;/g, ">")
        .replace(/&quot;/g, '"')
        .replace(/&amp;/g, "&");
    const plainBody = { ...body };
    delete plainBody.parse_mode;
    if (typeof plainBody.text === "string") {
      plainBody.text = stripHtml(plainBody.text);
    }
    if (typeof plainBody.caption === "string") {
      plainBody.caption = stripHtml(plainBody.caption);
    }
    const retryRes = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(plainBody),
    });
    return retryRes.json().catch(() => null);
  }
  return data;
}

function helpText() {
  return [
    "Kernel Builder Bot",
    "",
    "Commands:",
    "- /build or /menu — Open interactive control menu",
    "- /presets [id] — 1-tap saved build profiles (with confirmation)",
    "- /ops [id] — Trigger maintenance workflows (updates, auto-build, cleanup, digest)",
    "- /health — Status of scheduled workflows and GitHub API rate limit",
    "- /stats [rom] — Build success rate, average durations, Image size & ccache trends",
    "- /check — On-device Termux kernel health check command (+ --doctor / --brief)",
    "- /verify <tag> [note | --clear] — Mark a build as Tested on device (accepts kb-check --brief output)",
    "- /drafts — Manage pending draft & pre-release builds (1-tap verify, promote, or delete draft)",
    "- /changelog [rom] — Live upstream commits since last release + risk level + [Build Now]",
    "- /compat <uname> — Match uname -r against compatible kernel & AOSPA LKM releases",
    "- /promote <tag> [dry] — Promote draft/beta release to stable & publish ZIP to channel",
    "- /yank <tag> [reason] [--announce] [dry] — Pull published release back to draft & prune index",
    "- /channel — Inspect live pinned channel index slots and manage promoted posts",
    "- /news [check | dry [feed] | seed [feed] | force <feed> | mute <feed> | unmute <feed> | directory | repin | <feed>] — Automated news feeds & pinned directory",
    "- /announce <channel|news> [--silent] <message> — 2-step preview & publish announcement",
    "- /editcaption <tag> [--sync | --clear | <note>] — Edit/sync public channel caption without re-uploading",
    "- /pinindex [repin] [dry] — Refresh or re-pin the public channel Latest Releases Index",
    "- /logs [run_id] — Inspect failed jobs, steps, and errors (latest failed run if omitted)",
    "- /latest [rom] — Latest public release per ROM with ZIP link and SHA-256",
    "- /releases [rom] — Last 5 releases (per ROM or all) with 1-tap Rebuild buttons",
    "- /diff [rom | tag1 tag2] — Compare 2 releases (commits, Image size, config diff, regression alerts)",
    "- /status — Recent workflow runs with Cancel and Logs buttons",
    "- /queue — Active build queue with 1-tap cancel and stale duplicate cleanup",
    "- /rollback [rom] — 2-step fast rollback (re-post verified release or pinned rebuild)",
    "- /cancel <run_id> — Cancel a running workflow",
    "- /rebuild <tag|run_id> [susfs=...] [manager=...] [kconfig=...] [dry] — Rebuild a previous release",
    "- /dryrun [rom|all] [ksu|ksu-next|sukisu|bakasu|none] [susfs=...] [kconfig=...] — Fast patch & config check",
    "- /preflight [rom] [susfs=latest|stable|none] [kconfig=...] [ref=...] — Fast ~20s pre-flight patch & Kconfig guard",
    "- /testsusfs [rom] [manager] [susfs=latest|stable] [susfs_ref=<sha>] [ksu_ref=<sha>] — Fast ~60s SUSFS patch sandbox",
    "- /matrix [both|latest|stable] — Fast ROM x Manager x SUSFS compatibility matrix",
    "- /id — Show your numeric Telegram User ID (for TELEGRAM_ADMIN_CHAT_ID)",
    "",
    "Quick dispatch:",
    "- /aospa [ksu|ksu-next|sukisu|bakasu] [susfs=stable] [nomount=stable] [droidspaces] [lto=full] [scope=image-only] [kconfig=ntsync,mglru] [tweaks] [nohash] [draft]",
    "- /lkm [ksu|ksu-next|sukisu|bakasu|kowx|nomount-only|all] [branch=calcite|beryl|vauxite] [nomount=true|false] [ref=<sha|uname>] [draft]",
    "- /aosp <rom> [same options as /aospa]",
    `  ROMs: ${AOSP_SOURCES.join(", ")}`,
    "- /melt [susfs=stable] [kconfig=ntsync] [nohash] [draft]",
    "- /bouquet [susfs=stable] [kconfig=ntsync] [nohash] [draft]",
  ].join("\n");
}

export function parseCompatUname(raw) {
  const cleaned = String(raw || "")
    .replace(/^Linux\s+\S+\s+/i, "")
    .trim()
    .split(/\s+/)[0] || "";
  if (!cleaned) return { error: "Format: /compat <uname -r> (e.g. /compat 5.10.272-android12-calcite-ad050a7306-ma71cee43-d3c821dc3)" };
  const mVer = cleaned.match(/^(\d+\.\d+)\.(\d+)/);
  if (!mVer) return { error: `Could not parse kernel version from '${cleaned}'. Paste full uname -r output.` };
  const majorMinor = mVer[1];
  const mAospa = cleaned.match(/-(?:(android\d+)-)?(calcite|beryl|vauxite)-g?([0-9a-f]{7,12})(?:-m[0-9a-f]{6,12}-d[0-9a-f]{6,12})?/i);
  const kmiTag = mAospa && mAospa[1] ? mAospa[1].toLowerCase() : "";
  const aospaBranch = mAospa ? mAospa[2].toLowerCase() : "";
  const aospaSha = mAospa ? mAospa[3].toLowerCase() : "";
  return {
    uname: cleaned,
    majorMinor,
    kmiTag,
    aospaBranch,
    aospaSha,
    isAospa: Boolean(aospaBranch),
  };
}

export async function renderCompatMessage(env, raw) {
  const parsed = parseCompatUname(raw);
  if (parsed.error) return { text: parsed.error };
  const repo = repoFromEnv(env);
  const res = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases?per_page=30`);
  if (!res.ok) return { text: `Failed to fetch releases (HTTP ${res.status}).` };
  const rawReleases = await res.json();
  const releases = (Array.isArray(rawReleases) ? rawReleases : []).filter(
    (r) => r && !r.draft && !isProtectedInternalTag(r.tag_name),
  );

  const lkmMatches = [];
  const fullMatches = [];
  for (const rel of releases) {
    const tag = String(rel.tag_name || "");
    const body = String(rel.body || "");
    const hay = `${tag} ${rel.name || ""} ${body}`.toLowerCase();
    const isLkm = hay.includes("aospa-lkm") || hay.includes("kernelsu.ko") || hay.includes("nomount.ko");
    if (isLkm) {
      if (parsed.aospaSha && hay.includes(parsed.aospaSha)) {
        lkmMatches.push({ tag, exact: true });
      } else if (parsed.aospaBranch && hay.includes(parsed.aospaBranch)) {
        lkmMatches.push({ tag, exact: false });
      }
      continue;
    }
    const verMatch = body.match(/Kernel\s+`uname`[^|]*\|\s*`(\d+\.\d+)\./i);
    if (verMatch && verMatch[1] === parsed.majorMinor) {
      if (!parsed.isAospa || hay.includes("aospa") || hay.includes(parsed.aospaBranch)) {
        fullMatches.push({ tag, rom: classifyReleaseRom(rel) });
      }
    }
  }

  const lines = [
    `<b>Kernel Compatibility Check</b>`,
    `Input: <code>${escapeHtml(parsed.uname)}</code>`,
    `Series: Linux ${escapeHtml(parsed.majorMinor)}${parsed.isAospa ? ` (AOSPA ${escapeHtml(parsed.aospaBranch)} @ ${escapeHtml(parsed.aospaSha)})` : ""}`,
    "",
  ];
  const exactLkm = lkmMatches.filter((m) => m.exact);
  if (parsed.isAospa) {
    if (exactLkm.length > 0) {
      lines.push(`Exact AOSPA LKM match: ${exactLkm.slice(0, 3).map((m) => `<code>${escapeHtml(m.tag)}</code>`).join(", ")}`);
    } else {
      lines.push("Exact AOSPA LKM vermagic match: none yet (kernel commit differs).");
    }
  }
  if (fullMatches.length > 0) {
    lines.push("Compatible full kernel releases:");
    for (const m of fullMatches.slice(0, 5)) {
      lines.push(`- ${escapeHtml(m.rom)}: <code>${escapeHtml(m.tag)}</code>`);
    }
  } else {
    lines.push(`No published Linux ${escapeHtml(parsed.majorMinor)} full kernel releases matched.`);
  }
  lines.push("", "Warning: never flash a Linux 6.6 kernel on a 5.10 ROM or vice versa.");

  const kb = [];
  if (parsed.isAospa && exactLkm.length === 0 && parsed.aospaSha) {
    let cbData = `compat:lkm:${parsed.aospaBranch}:${parsed.aospaSha}`;
    if (new TextEncoder().encode(cbData).length > 64) {
      cbData = `compat:lkm:${parsed.aospaBranch}:${parsed.aospaSha.slice(0, 12)}`;
    }
    if (new TextEncoder().encode(cbData).length <= 64) {
      kb.push([
        {
          text: `Build AOSPA LKM (${parsed.aospaBranch} @ ${parsed.aospaSha.slice(0, 8)})`,
          callback_data: cbData,
        },
      ]);
    }
  }
  kb.push([{ text: "Menu", callback_data: "menu:root" }]);
  return { text: lines.join("\n"), parse_mode: "HTML", reply_markup: { inline_keyboard: kb } };
}

const CHANNEL_STATE_TAG = "telegram-channel-state";
const CHANNEL_STATE_MARKER_RE = /<!--\s*telegram-channel-state:(\{[\s\S]*?\})\s*-->/;
const NEWS_STATE_TAG = "telegram-news-state";
const NEWS_STATE_MARKER_RE = /<!--\s*telegram-news-state:(\{[\s\S]*?\})\s*-->/;
const VALID_NEWS_FEED_RE = /^[a-z0-9][a-z0-9-]{0,31}$/;
const PUBLIC_GITHUB_URL_RE = /https?:\/\/[^\s<>"']*?(?:github\.com|githubusercontent\.com|github\.io)[^\s<>"']*/i;

export function isProtectedInternalTag(tag) {
  const clean = String(tag || "").trim().toLowerCase();
  return clean === "melt-seed" || clean === CHANNEL_STATE_TAG || clean === NEWS_STATE_TAG;
}

export function parseChannelStateFromReleases(releases) {
  const list = Array.isArray(releases) ? releases : [];
  const stateRel = list.find((r) => r && String(r.tag_name || "").toLowerCase() === CHANNEL_STATE_TAG);
  if (!stateRel || !stateRel.body) {
    return { v: 1, updated_at: "", targets: {}, posts_by_tag: {} };
  }
  const body = String(stateRel.body);
  const m = body.match(CHANNEL_STATE_MARKER_RE);
  try {
    const parsed = JSON.parse(m ? m[1] : body);
    if (parsed && typeof parsed === "object") {
      return {
        v: parsed.v || 1,
        updated_at: String(parsed.updated_at || ""),
        targets: parsed.targets && typeof parsed.targets === "object" ? parsed.targets : {},
        posts_by_tag: parsed.posts_by_tag && typeof parsed.posts_by_tag === "object" ? parsed.posts_by_tag : {},
      };
    }
  } catch {
    // fall through to empty state
  }
  return { v: 1, updated_at: "", targets: {}, posts_by_tag: {} };
}

export function summarizeChannelState(state, repo) {
  const targets = state && state.targets && typeof state.targets === "object" ? state.targets : {};
  const postsByTag = state && state.posts_by_tag && typeof state.posts_by_tag === "object" ? state.posts_by_tag : {};
  const targetKeys = Object.keys(targets).sort();
  const lines = [`<b>Telegram Channel Manager</b> (${escapeHtml(repo)})`, ""];

  const trackedTags = [];
  const seenTags = new Set();

  if (targetKeys.length === 0) {
    lines.push("No promoted channel posts tracked yet.");
    lines.push("Promote a release with /promote &lt;tag&gt; to populate the live pinned index.");
  } else {
    for (const tkey of targetKeys.slice(0, 3)) {
      const t = targets[tkey] || {};
      const slots = t.slots && typeof t.slots === "object" ? t.slots : {};
      const slotKeys = Object.keys(slots).sort();
      const idxMid = t.index_message_id ? `#${t.index_message_id}` : "not pinned yet";
      const label = t.chat_username ? `@${t.chat_username}` : tkey;
      lines.push(`<b>Channel:</b> <code>${escapeHtml(label)}</code> (Index msg: <code>${escapeHtml(idxMid)}</code>)`);
      if (slotKeys.length === 0) {
        lines.push("- No active index slots.");
      } else {
        for (const sk of slotKeys.slice(0, 10)) {
          const slot = slots[sk] || {};
          const tag = String(slot.tag || "").trim();
          const title = String(slot.title || tag || sk);
          const mid = slot.message_id ? `#${slot.message_id}` : "";
          const when = String(slot.promoted_at || "").slice(0, 10);
          const meta = [mid, when].filter(Boolean).join(" | ");
          if (slot.link && String(slot.link).startsWith("https://t.me/")) {
            lines.push(`- <a href="${escapeHtml(slot.link)}">${escapeHtml(title)}</a> (${escapeHtml(meta || tag)})`);
          } else {
            lines.push(`- <b>${escapeHtml(title)}</b> (${escapeHtml(meta || tag)})`);
          }
          if (tag && !seenTags.has(tag)) {
            seenTags.add(tag);
            trackedTags.push(tag);
          }
        }
      }
      lines.push("");
    }
  }

  for (const tag of Object.keys(postsByTag)) {
    if (tag && !seenTags.has(tag)) {
      seenTags.add(tag);
      trackedTags.push(tag);
    }
  }

  if (state && state.updated_at) {
    lines.push(`State updated: <code>${escapeHtml(String(state.updated_at).replace("T", " ").replace("Z", " UTC"))}</code>`);
  }
  lines.push("Tip: /editcaption &lt;tag&gt; &lt;note&gt; or /editcaption &lt;tag&gt; --sync");

  const kb = [];
  for (const tag of trackedTags.slice(0, 6)) {
    const cb = `chan:tag:${tag}`;
    if (new TextEncoder().encode(cb).length <= 64) {
      kb.push([{ text: `Manage: ${tag.slice(0, 34)}`, callback_data: cb }]);
    }
  }
  kb.push([
    { text: "Refresh Index", callback_data: "chan:act:refresh-index" },
    { text: "Re-Pin Index", callback_data: "chan:act:repin-index" },
  ]);
  kb.push([
    { text: "Reload", callback_data: "chan:view" },
    { text: "Menu", callback_data: "menu:root" },
  ]);
  return { text: lines.join("\n").trim(), parse_mode: "HTML", reply_markup: { inline_keyboard: kb } };
}

export function summarizeChannelTag(state, tag) {
  const postsByTag = state && state.posts_by_tag && typeof state.posts_by_tag === "object" ? state.posts_by_tag : {};
  const posts = Array.isArray(postsByTag[tag]) ? postsByTag[tag] : [];
  const lines = [`<b>Channel Post: ${escapeHtml(tag)}</b>`, ""];
  let hasNote = false;
  if (posts.length === 0) {
    lines.push("No promoted channel message is recorded for this tag.");
  } else {
    for (const p of posts.slice(0, 5)) {
      const target = p.chat_username ? `@${p.chat_username}` : String(p.chat_id || "?");
      const mid = p.message_id ? `#${p.message_id}` : "?";
      lines.push(`- Target: <code>${escapeHtml(target)}</code> | Msg: <code>${escapeHtml(mid)}</code> (${escapeHtml(p.kind || "document")})`);
      if (p.file) lines.push(`  File: <code>${escapeHtml(p.file)}</code>`);
      if (p.slot_key) lines.push(`  Slot: <code>${escapeHtml(p.slot_key)}</code>`);
      if (p.custom_note) {
        hasNote = true;
        lines.push(`  Note: ${escapeHtml(p.custom_note)}`);
      }
      if (p.link && String(p.link).startsWith("https://t.me/")) {
        lines.push(`  Link: ${escapeHtml(p.link)}`);
      }
    }
  }
  lines.push("", `To set a custom note: <code>/editcaption ${escapeHtml(tag)} your note here</code>`);

  const kb = [];
  const syncCb = `chan:sync:${tag}`;
  const clrCb = `chan:clr:${tag}`;
  const rmAskCb = `chan:rmask:${tag}`;
  const row1 = [];
  if (new TextEncoder().encode(syncCb).length <= 64) {
    row1.push({ text: "Sync Caption", callback_data: syncCb });
  }
  if (hasNote && new TextEncoder().encode(clrCb).length <= 64) {
    row1.push({ text: "Clear Note", callback_data: clrCb });
  }
  if (row1.length > 0) kb.push(row1);
  if (new TextEncoder().encode(rmAskCb).length <= 64) {
    kb.push([{ text: "Remove From Index", callback_data: rmAskCb }]);
  }
  kb.push([
    { text: "Back to Channel", callback_data: "chan:view" },
    { text: "Menu", callback_data: "menu:root" },
  ]);
  return { text: lines.join("\n"), parse_mode: "HTML", reply_markup: { inline_keyboard: kb } };
}

async function fetchChannelState(env) {
  const repo = repoFromEnv(env);
  for (let page = 1; page <= 4; page += 1) {
    const suffix = page === 1 ? "" : `&page=${page}`;
    const res = await ghFetch(env, `/repos/${repo}/releases?per_page=100${suffix}`);
    if (!res.ok) return { ok: false, status: res.status, state: null, repo };
    const releases = await res.json();
    if (!Array.isArray(releases) || releases.length === 0) break;
    const found = releases.find((r) => r && String(r.tag_name || "").toLowerCase() === CHANNEL_STATE_TAG);
    if (found) {
      return { ok: true, status: 200, state: parseChannelStateFromReleases([found]), repo };
    }
    if (releases.length < 100) break;
  }
  return { ok: true, status: 200, state: { v: 1, updated_at: "", targets: {}, posts_by_tag: {} }, repo };
}

async function renderChannelMessage(env, tag = "") {
  const fetched = await fetchChannelState(env);
  if (!fetched.ok) {
    return {
      text: `Failed to read channel state (HTTP ${fetched.status}).`,
      reply_markup: { inline_keyboard: [[{ text: "Retry", callback_data: "chan:view" }]] },
    };
  }
  if (tag) {
    return summarizeChannelTag(fetched.state, tag);
  }
  return summarizeChannelState(fetched.state, fetched.repo);
}

function decodeBase64Utf8(b64) {
  const clean = String(b64 || "").replace(/\s+/g, "");
  if (!clean) return "";
  const bin = atob(clean);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new TextDecoder("utf-8").decode(bytes);
}

export function parseNewsStateFromReleases(releases) {
  const list = Array.isArray(releases) ? releases : [];
  const empty = { v: 1, updated_at: "", feeds: {}, muted_feeds: [], directory_items: {}, directory_messages: {} };
  const stateRel = list.find((r) => r && String(r.tag_name || "").trim().toLowerCase() === NEWS_STATE_TAG);
  if (!stateRel || !stateRel.body) {
    return empty;
  }
  const body = String(stateRel.body);
  const m = body.match(NEWS_STATE_MARKER_RE);
  try {
    const parsed = JSON.parse(m ? m[1] : body);
    if (parsed && typeof parsed === "object") {
      return {
        v: parsed.v || 1,
        updated_at: String(parsed.updated_at || ""),
        feeds: parsed.feeds && typeof parsed.feeds === "object" ? parsed.feeds : {},
        muted_feeds: Array.isArray(parsed.muted_feeds)
          ? parsed.muted_feeds.map((x) => String(x || "").trim().toLowerCase()).filter(Boolean)
          : [],
        directory_items: parsed.directory_items && typeof parsed.directory_items === "object" ? parsed.directory_items : {},
        directory_messages:
          parsed.directory_messages && typeof parsed.directory_messages === "object" ? parsed.directory_messages : {},
      };
    }
  } catch {
    // fall through to empty news state
  }
  return empty;
}

export function parseNewsCommand(rest) {
  const tokens = String(rest || "").trim().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) {
    return { mode: "view", feedId: "" };
  }
  const first = tokens[0].toLowerCase();
  const second = tokens[1] ? tokens[1].toLowerCase() : "";

  if (first === "directory" || first === "dir") {
    const isDry = second === "dry" || second === "--dry";
    if (tokens.length > 2 || (tokens.length === 2 && !isDry)) {
      return { error: "Format: /news directory [dry]" };
    }
    return {
      workflow: "news-feed.yml",
      label: `Refresh APK & Tools Directory${isDry ? " (dry-run)" : ""}`,
      inputs: { action: "refresh-directory", feed_id: "", dry_run: isDry ? "true" : "false", force_post: "false", seed_only: "false" },
    };
  }

  if (first === "repin") {
    const isDry = second === "dry" || second === "--dry";
    if (tokens.length > 2 || (tokens.length === 2 && !isDry)) {
      return { error: "Format: /news repin [dry]" };
    }
    return {
      workflow: "news-feed.yml",
      label: `Re-Pin APK & Tools Directory${isDry ? " (dry-run)" : ""}`,
      inputs: { action: "repin-directory", feed_id: "", dry_run: isDry ? "true" : "false", force_post: "false", seed_only: "false" },
    };
  }

  if (first === "mute" || first === "unmute") {
    if (!second || tokens.length > 2 || !VALID_NEWS_FEED_RE.test(second)) {
      return { error: `Format: /news ${first} <feed_id>` };
    }
    return {
      workflow: "news-feed.yml",
      label: `${first === "mute" ? "Mute" : "Unmute"} Feed (${second})`,
      inputs: { action: first, feed_id: second, dry_run: "false", force_post: "false", seed_only: "false" },
    };
  }

  if (first === "force") {
    if (!second || tokens.length > 2 || !VALID_NEWS_FEED_RE.test(second)) {
      return { error: "Format: /news force <feed_id>" };
    }
    return {
      workflow: "news-feed.yml",
      label: `News Force Post (${second})`,
      inputs: { action: "poll", feed_id: second, dry_run: "false", force_post: "true", seed_only: "false" },
    };
  }

  if (first === "check" || first === "run" || first === "poll") {
    if (tokens.length > 2 || (second && !VALID_NEWS_FEED_RE.test(second))) {
      return { error: "Format: /news check [feed_id]" };
    }
    return {
      workflow: "news-feed.yml",
      label: second ? `News Check (${second})` : "News Check (All Feeds)",
      inputs: { action: "poll", feed_id: second, dry_run: "false", force_post: "false", seed_only: "false" },
    };
  }

  if (first === "dry" || first === "dry-run" || first === "--dry") {
    if (tokens.length > 2 || (second && !VALID_NEWS_FEED_RE.test(second))) {
      return { error: "Format: /news dry [feed_id]" };
    }
    return {
      workflow: "news-feed.yml",
      label: second ? `News Dry-Run (${second})` : "News Dry-Run (All Feeds)",
      inputs: { action: "poll", feed_id: second, dry_run: "true", force_post: "false", seed_only: "false" },
    };
  }

  if (first === "seed" || first === "--seed") {
    if (tokens.length > 2 || (second && !VALID_NEWS_FEED_RE.test(second))) {
      return { error: "Format: /news seed [feed_id]" };
    }
    return {
      workflow: "news-feed.yml",
      label: second ? `Seed News State (${second})` : "Seed News State (All Feeds)",
      inputs: { action: "poll", feed_id: second, dry_run: "false", force_post: "false", seed_only: "true" },
    };
  }

  if (tokens.length === 1 && VALID_NEWS_FEED_RE.test(first)) {
    return { mode: "view", feedId: first };
  }

  return { error: "Format: /news [check | dry [feed] | seed [feed] | force <feed> | mute <feed> | unmute <feed> | directory | repin | <feed>]" };
}

function stripNewsEmojis(text) {
  return String(text || "").replace(/[\u{1F000}-\u{1FAFF}\u2139\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0E\uFE0F]/gu, "");
}

function hasSelfRepoUrl(text, selfRepo) {
  const clean = String(selfRepo || "").trim().replace(/^\/+|\/+$/g, "");
  if (!clean || !clean.includes("/")) return false;
  const [owner, repo] = clean.split("/", 2);
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const ghRe = new RegExp(`https?://[^\\s<>"']*?(?:github\\.com|githubusercontent\\.com)/${esc(owner)}/${esc(repo)}(?:[/?#]|$)`, "i");
  const pagesRe = new RegExp(`https?://${esc(owner)}\\.github\\.io/${esc(repo)}(?:[/?#]|$)`, "i");
  return ghRe.test(text) || pagesRe.test(text);
}

export function parseAnnounceCommand(rest, selfRepo = "tekocheng/kernel-builder") {
  const raw = String(rest || "").trim();
  if (!raw) {
    return { error: "Format: /announce <channel|news> [--silent] <message>" };
  }
  const mTarget = raw.match(/^(channel|news)(?:\s+([\s\S]+))?$/i);
  if (!mTarget) {
    return { error: "First argument must be 'channel' or 'news'. Example: /announce channel Maintenance done." };
  }
  const target = mTarget[1].toLowerCase();
  let body = (mTarget[2] || "").trim();
  let silent = false;
  const mSilent = body.match(/^(?:--silent|silent)(?:\s+([\s\S]*))?$/i);
  if (mSilent) {
    silent = true;
    body = (mSilent[1] || "").trim();
  }
  const cleanText = stripNewsEmojis(body).replace(/[ \t]+\n/g, "\n").trim();
  if (!cleanText) {
    return { error: "Announcement message cannot be empty." };
  }
  if (cleanText.length > 3500) {
    return { error: "Announcement message is too long (max 3500 characters)." };
  }
  if (hasSelfRepoUrl(cleanText, selfRepo)) {
    return { error: "Announcements cannot contain links to your own GitHub repository or Hub." };
  }
  if (target === "channel" && PUBLIC_GITHUB_URL_RE.test(cleanText)) {
    return { error: "Public channel announcements cannot contain GitHub links." };
  }
  return { target, silent, text: cleanText };
}

export function renderAnnounceConfirm(parsed) {
  const targetLabel = parsed.target === "channel" ? "channel (main build channel)" : "news (news channel / fallback)";
  const soundLabel = parsed.silent ? "silent" : "normal";
  return {
    text: [
      "<b>Confirm Announcement</b>",
      `Target: <code>${escapeHtml(targetLabel)}</code>`,
      `Sound: <code>${escapeHtml(soundLabel)}</code>`,
      "",
      `<pre>${escapeHtml(parsed.text)}</pre>`,
    ].join("\n"),
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Send Now", callback_data: `ann:go:${parsed.target}:${parsed.silent ? "1" : "0"}` },
          { text: "Cancel", callback_data: "ann:cancel" },
        ],
      ],
    },
  };
}

export function extractAnnounceFromPreviewMessage(msg) {
  const text = String((msg && msg.text) || "");
  const entities = Array.isArray(msg && msg.entities) ? msg.entities : [];
  const pre = entities.find((e) => e && e.type === "pre" && typeof e.offset === "number" && typeof e.length === "number");
  if (pre) {
    return text.slice(pre.offset, pre.offset + pre.length).trim();
  }
  const splitIdx = text.indexOf("\n\n");
  if (splitIdx !== -1) {
    return text.slice(splitIdx + 2).trim();
  }
  return "";
}

export function parseYankCommand(rest) {
  const raw = String(rest || "").trim();
  if (!raw) {
    return { error: "Format: /yank <tag> [reason] [--announce] [dry]" };
  }
  const tokens = raw.split(/\s+/);
  const tag = tokens.shift() || "";
  if (!/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag) || tag.toLowerCase() === "latest") {
    return { error: `Invalid or protected release tag '${tag}'.` };
  }
  let announce = false;
  let dry = false;
  const reasonParts = [];
  for (const tok of tokens) {
    const low = tok.toLowerCase();
    if (low === "--announce" || low === "announce") {
      announce = true;
    } else if (low === "--dry" || low === "dry") {
      dry = true;
    } else {
      reasonParts.push(tok);
    }
  }
  let reason = stripNewsEmojis(reasonParts.join(" ")).replace(/[ \t]{2,}/g, " ").trim();
  if (!reason) reason = "Pulled by maintainer";
  if (reason.length > 200) reason = reason.slice(0, 197).trimEnd() + "...";
  return { tag, announce, dry, reason };
}

export function renderYankConfirm(parsed) {
  const modeLabel = parsed.dry ? "dry-run (preview only)" : "live (revert to draft + prune index)";
  const advLabel = parsed.announce ? "yes (post pull notice to channel)" : "no (silent)";
  return {
    text: [
      "<b>Confirm Release Yank</b>",
      `Tag: <code>${escapeHtml(parsed.tag)}</code>`,
      `Mode: <code>${escapeHtml(modeLabel)}</code>`,
      `Channel notice: <code>${escapeHtml(advLabel)}</code>`,
      "",
      `<pre>${escapeHtml(parsed.reason)}</pre>`,
    ].join("\n"),
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [
        [
          { text: "Confirm Yank", callback_data: `yank:go:${parsed.announce ? "1" : "0"}:${parsed.dry ? "1" : "0"}` },
          { text: "Cancel", callback_data: "yank:cancel" },
        ],
      ],
    },
  };
}

export function extractYankFromPreviewMessage(msg) {
  const rawText = String((msg && msg.text) || "");
  const entities = Array.isArray(msg && msg.entities) ? msg.entities : [];
  const pre = entities.find((e) => e && e.type === "pre" && typeof e.offset === "number" && typeof e.length === "number");
  let reason = pre ? rawText.slice(pre.offset, pre.offset + pre.length).trim() : "";

  const plainText = rawText
    .replace(/<\/?(?:b|code|pre|i|u|s|a)(?:\s+[^>]*)?>/gi, "")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&");

  const mTag = plainText.match(/^Tag:\s*([A-Za-z0-9._-]+)$/m);
  const tag = mTag ? mTag[1].trim() : "";
  if (!reason) {
    const splitIdx = plainText.indexOf("\n\n");
    if (splitIdx !== -1) reason = plainText.slice(splitIdx + 2).trim();
  }
  return { tag, reason: reason || "Pulled by maintainer" };
}

export function summarizeNewsState(state, feeds, repo, focusFeedId = "", meta = {}) {
  const feedList = Array.isArray(feeds) ? feeds.filter((f) => f && f.id) : [];
  const stateFeeds = state && state.feeds && typeof state.feeds === "object" ? state.feeds : {};
  const mutedSet = new Set(Array.isArray(state && state.muted_feeds) ? state.muted_feeds.map((x) => String(x).toLowerCase()) : []);
  const dirMsgs = state && state.directory_messages && typeof state.directory_messages === "object" ? state.directory_messages : {};
  const cleanFocus = String(focusFeedId || "").trim().toLowerCase();

  if (cleanFocus) {
    const cfg = feedList.find((f) => String(f.id).toLowerCase() === cleanFocus) || null;
    const stEntry = stateFeeds[cleanFocus] && typeof stateFeeds[cleanFocus] === "object" ? stateFeeds[cleanFocus] : null;
    if (!cfg && !stEntry) {
      return {
        text: `Unknown news feed <code>${escapeHtml(cleanFocus)}</code>.`,
        parse_mode: "HTML",
        reply_markup: {
          inline_keyboard: [[{ text: "Back to News", callback_data: "news:view" }]],
        },
      };
    }
    const isMuted = mutedSet.has(cleanFocus);
    const target = cfg && (cfg.repo || cfg.url) ? String(cfg.repo || cfg.url) : "-";
    const tags = cfg && Array.isArray(cfg.hashtags) ? cfg.hashtags.join(" ") : "-";
    const lines = [
      `<b>News Feed:</b> <code>${escapeHtml(cleanFocus)}</code>`,
      ...(cfg ? [`Title: ${escapeHtml(cfg.title || cleanFocus)} (${escapeHtml(cfg.type || "?")})`] : []),
      ...(cfg ? [`Status: ${cfg.enabled === false ? "disabled" : (isMuted ? "muted" : "enabled")}`] : []),
      ...(cfg && cfg.topic_id ? [`Topic ID: <code>${escapeHtml(cfg.topic_id)}</code>`] : []),
      ...(cfg && cfg.respect_quiet_hours ? ["Quiet hours: respected"] : []),
      `Source: <code>${escapeHtml(target)}</code>`,
      `Tags: <code>${escapeHtml(tags || "-")}</code>`,
      `Last item: <code>${escapeHtml((stEntry && stEntry.last_id) || "none")}</code>`,
      ...(stEntry && stEntry.last_title ? [`Headline: ${escapeHtml(stEntry.last_title)}`] : []),
      `Seen history: ${stEntry && Array.isArray(stEntry.seen_ids) ? stEntry.seen_ids.length : 0} items`,
      `Last posted: <code>${escapeHtml((stEntry && stEntry.last_posted_at) || "never")}</code>`,
      `Last checked: <code>${escapeHtml((stEntry && stEntry.last_checked_at) || "never")}</code>`,
      ...(stEntry && stEntry.last_error ? [`Last error: <code>${escapeHtml(stEntry.last_error)}</code>`] : []),
    ];
    return {
      text: lines.join("\n"),
      parse_mode: "HTML",
      reply_markup: {
        inline_keyboard: [
          [
            { text: "Check Feed", callback_data: `news:run:${cleanFocus}` },
            { text: "Dry Run", callback_data: `news:dry:${cleanFocus}` },
          ],
          [
            { text: "Force Post Latest", callback_data: `news:force:${cleanFocus}` },
            isMuted
              ? { text: "Unmute Feed", callback_data: `news:unmute:${cleanFocus}` }
              : { text: "Mute Feed", callback_data: `news:mute:${cleanFocus}` },
          ],
          [
            { text: "Seed Feed", callback_data: `news:seed:${cleanFocus}` },
            { text: "Back to News", callback_data: "news:view" },
          ],
        ],
      },
    };
  }

  const enabledCount = feedList.filter((f) => f.enabled !== false && !mutedSet.has(String(f.id).toLowerCase())).length;
  const dirCount = Object.keys(dirMsgs).length;
  const lines = [
    "<b>Telegram News Feed</b>",
    `Repo: <code>${escapeHtml(repo)}</code>`,
    `Feeds: ${feedList.length} configured (${enabledCount} active${mutedSet.size ? `, ${mutedSet.size} muted` : ""})`,
    `Tools Directory: <code>${dirCount > 0 ? `pinned (${dirCount} target)` : "not created yet"}</code>`,
    `Updated: <code>${escapeHtml((state && state.updated_at) || "not seeded yet")}</code>`,
    ...(meta && meta.stateFound === false && Number(meta.releaseCount || 0) > 0
      ? ["Note: <code>draft state hidden (grant GH_TOKEN Contents: Read &amp; write)</code>"]
      : []),
    "",
  ];
  for (const cfg of feedList) {
    const fid = String(cfg.id);
    const stEntry = stateFeeds[fid] && typeof stateFeeds[fid] === "object" ? stateFeeds[fid] : null;
    const lastId = stEntry && stEntry.last_id ? stEntry.last_id : "unseeded";
    const mutedTag = mutedSet.has(fid.toLowerCase()) ? " [muted]" : "";
    const errSuffix = stEntry && stEntry.last_error ? ` [err: ${escapeHtml(String(stEntry.last_error).slice(0, 36))}]` : "";
    const enLabel = cfg.enabled === false ? "off" : "on";
    lines.push(`- <b>${escapeHtml(fid)}</b> (${escapeHtml(cfg.type || "?")}, ${enLabel})${mutedTag}: <code>${escapeHtml(lastId)}</code>${errSuffix}`);
  }
  lines.push("");
  lines.push("Use /news &lt;feed&gt; or tap a feed below; use /announce to broadcast.");

  const kb = [
    [
      { text: "Check Now", callback_data: "news:run" },
      { text: "Dry Run", callback_data: "news:dry" },
      { text: "Seed State", callback_data: "news:seed" },
    ],
    [
      { text: "Refresh Directory", callback_data: "news:dir" },
      { text: "Re-Pin Directory", callback_data: "news:repin" },
    ],
  ];
  for (let i = 0; i < feedList.length; i += 3) {
    kb.push(
      feedList.slice(i, i + 3).map((cfg) => ({
        text: String(cfg.id),
        callback_data: `news:feed:${cfg.id}`,
      }))
    );
  }
  kb.push([
    { text: "Refresh", callback_data: "news:view" },
    { text: "Menu", callback_data: "menu:root" },
  ]);
  return { text: lines.join("\n"), parse_mode: "HTML", reply_markup: { inline_keyboard: kb } };
}

async function fetchNewsContext(env) {
  const repo = repoFromEnv(env);
  const [relPage1, cfgRes] = await Promise.all([
    ghFetch(env, `/repos/${repo}/releases?per_page=100`),
    fetchGitHubPublicFallback(env, `/repos/${repo}/contents/config/news-feeds.json`),
  ]);

  let state = { v: 1, updated_at: "", feeds: {} };
  let stateFound = false;
  let releaseCount = 0;
  if (relPage1.ok) {
    let releases = await relPage1.json();
    releaseCount = Array.isArray(releases) ? releases.length : 0;
    let found = Array.isArray(releases)
      ? releases.find((r) => r && String(r.tag_name || "").trim().toLowerCase() === NEWS_STATE_TAG)
      : null;
    for (let page = 2; !found && Array.isArray(releases) && releases.length === 100 && page <= 4; page += 1) {
      const nextRes = await ghFetch(env, `/repos/${repo}/releases?per_page=100&page=${page}`);
      if (!nextRes.ok) break;
      releases = await nextRes.json();
      found = Array.isArray(releases)
        ? releases.find((r) => r && String(r.tag_name || "").trim().toLowerCase() === NEWS_STATE_TAG)
        : null;
    }
    if (found) {
      stateFound = true;
      state = parseNewsStateFromReleases([found]);
    }
  } else {
    return { ok: false, status: relPage1.status, state: null, feeds: [], repo, stateFound: false, releaseCount: 0 };
  }

  let feeds = [];
  if (cfgRes.ok) {
    try {
      const cfgFile = await cfgRes.json();
      const rawJson = cfgFile && cfgFile.content ? decodeBase64Utf8(cfgFile.content) : "";
      const parsedCfg = rawJson ? JSON.parse(rawJson) : null;
      if (parsedCfg && Array.isArray(parsedCfg.feeds)) {
        feeds = parsedCfg.feeds;
      }
    } catch {
      feeds = [];
    }
  }

  return { ok: true, status: 200, state, feeds, repo, stateFound, releaseCount };
}

async function renderNewsMessage(env, feedId = "") {
  const ctx = await fetchNewsContext(env);
  if (!ctx.ok) {
    return {
      text: `Failed to read news feed state (HTTP ${ctx.status}).`,
      reply_markup: { inline_keyboard: [[{ text: "Retry", callback_data: "news:view" }]] },
    };
  }
  return summarizeNewsState(ctx.state, ctx.feeds, ctx.repo, feedId, {
    stateFound: ctx.stateFound,
    releaseCount: ctx.releaseCount,
  });
}

export function parseEditCaptionCommand(rest) {
  const raw = String(rest || "").trim();
  if (!raw) {
    return { error: "Format: /editcaption <tag> [--sync | --clear | <note>] [dry]" };
  }
  const firstSpace = raw.search(/\s/);
  const tag = firstSpace === -1 ? raw : raw.slice(0, firstSpace);
  const tail = firstSpace === -1 ? "" : raw.slice(firstSpace + 1).trim();
  if (!/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
    return { error: `Invalid or protected release tag '${tag}'.` };
  }
  if (!tail) {
    return {
      workflow: "channel-manager.yml",
      label: `Sync Channel Caption (${tag})`,
      inputs: {
        action: "sync-caption",
        tag,
        note: "",
        clear_note: "false",
        slot: "",
        dry_run: "false",
      },
    };
  }

  const tokens = tail.split(/\s+/).filter(Boolean);
  const explicitDry = new Set(["--dry", "--dry-run", "dry_run"]);
  const explicitSync = new Set(["--sync"]);
  const explicitClear = new Set(["--clear", "--clear-note"]);
  const bareFlagWords = new Set(["dry", "sync", "clear"]);
  const allFlagOnly = tokens.every((tok) => {
    const low = tok.toLowerCase();
    return explicitDry.has(low) || explicitSync.has(low) || explicitClear.has(low) || bareFlagWords.has(low);
  });

  let dry_run = "false";
  let clear_note = "false";
  let syncMode = false;
  const noteParts = [];
  for (const tok of tokens) {
    const low = tok.toLowerCase();
    if (explicitDry.has(low) || (allFlagOnly && low === "dry")) {
      dry_run = "true";
    } else if (explicitSync.has(low) || (allFlagOnly && low === "sync")) {
      syncMode = true;
    } else if (explicitClear.has(low) || (allFlagOnly && low === "clear")) {
      clear_note = "true";
    } else {
      noteParts.push(tok);
    }
  }
  const note = noteParts.join(" ").trim();
  if (note && PUBLIC_GITHUB_URL_RE.test(note)) {
    return { error: "Public channel notes cannot contain GitHub links." };
  }
  const action = (syncMode || (!note && clear_note !== "true")) && !note && clear_note !== "true"
    ? "sync-caption"
    : "edit-caption";
  const label =
    action === "sync-caption"
      ? `Sync Channel Caption (${tag})${dry_run === "true" ? " (dry-run)" : ""}`
      : clear_note === "true"
        ? `Clear Caption Note (${tag})${dry_run === "true" ? " (dry-run)" : ""}`
        : `Edit Channel Caption (${tag})${dry_run === "true" ? " (dry-run)" : ""}`;
  return {
    workflow: "channel-manager.yml",
    label,
    inputs: {
      action,
      tag,
      note: clear_note === "true" ? "" : note,
      clear_note,
      slot: "",
      dry_run,
    },
  };
}

export function parsePinIndexCommand(rest) {
  const tokens = String(rest || "").trim().split(/\s+/).filter(Boolean);
  let action = "refresh-index";
  let dry_run = "false";
  for (const tok of tokens) {
    const low = tok.toLowerCase();
    if (low === "repin" || low === "--repin" || low === "pin") action = "repin-index";
    else if (low === "refresh" || low === "--refresh") action = "refresh-index";
    else if (low === "dry" || low === "--dry" || low === "dry_run") dry_run = "true";
    else return { error: `Unknown /pinindex option '${tok}'. Use repin or dry.` };
  }
  return {
    workflow: "channel-manager.yml",
    label: `${action === "repin-index" ? "Re-Pin" : "Refresh"} Channel Index${dry_run === "true" ? " (dry-run)" : ""}`,
    inputs: {
      action,
      tag: "",
      note: "",
      clear_note: "false",
      slot: "",
      dry_run,
    },
  };
}

export function parsePromoteCommand(rest) {
  const tokens = String(rest || "").trim().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) {
    return { error: "Format: /promote <tag> [dry] [nopublic] [force]" };
  }
  const tag = tokens[0];
  if (!/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
    return { error: `Invalid or protected release tag '${tag}'.` };
  }
  let dry_run = "false";
  let send_public = "true";
  let force = "false";
  for (const tok of tokens.slice(1)) {
    const low = tok.toLowerCase();
    if (low === "dry" || low === "dry_run") dry_run = "true";
    else if (low === "nopublic" || low === "no-public") send_public = "false";
    else if (low === "force") force = "true";
    else return { error: `Unknown /promote option '${tok}'. Use dry, nopublic, or force.` };
  }
  return {
    workflow: "promote-release.yml",
    label: `Promote Release ${tag}${dry_run === "true" ? " (dry-run)" : ""}${force === "true" ? " (force)" : ""}`,
    inputs: { tag, send_public, dry_run, force },
  };
}

const KB_VERIFIED_MARKER_RE = /<!--\s*kb-verified:\s*(\{[\s\S]*?\})\s*-->/;
const KB_VERIFIED_MARKER_GLOBAL_RE = /<!--\s*kb-verified:\s*\{[\s\S]*?\}\s*-->/g;
const KB_VERIFIED_LINE_GLOBAL_RE = /^[ \t]*>\s*\*\*Device Verified[^*\n]*:?\*\*:?[^\n]*$/gm;
const EMOJI_STRIP_RE = /[\u{1F000}-\u{1FAFF}\u2139\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]/gu;
const PREFLIGHT_ALLOWED_SOURCES = new Set(["aospa-shadedark", ...AOSP_SOURCES]);

function utf8ByteLen(s) {
  return new TextEncoder().encode(String(s || "")).length;
}

function fmtAgeShort(isoStr, nowMs = Date.now()) {
  const ms = Date.parse(String(isoStr || ""));
  if (!Number.isFinite(ms) || ms <= 0) return "n/a";
  const sec = Math.max(0, Math.round((nowMs - ms) / 1000));
  if (sec < 60) return `${sec}s`;
  const mins = Math.floor(sec / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 48) return `${hrs}h`;
  return `${Math.floor(hrs / 24)}d`;
}

export function sanitizeVerifiedNote(raw) {
  const ghGlobal = new RegExp(PUBLIC_GITHUB_URL_RE.source, "gi");
  let cleaned = String(raw || "")
    .replace(EMOJI_STRIP_RE, "")
    .replace(ghGlobal, "")
    .replace(/-->/g, "->")
    .replace(/[\r\n]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (cleaned.length > 140) {
    cleaned = cleaned.slice(0, 137).trimEnd() + "...";
  }
  return cleaned;
}

export function parseVerifiedStamp(body) {
  const m = String(body || "").match(KB_VERIFIED_MARKER_RE);
  if (!m) return null;
  try {
    const parsed = JSON.parse(m[1]);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
    return {
      verified: true,
      date: String(parsed.date || "").trim().slice(0, 10),
      device: String(parsed.device || "").trim().replace(/[^A-Za-z0-9._-]+/g, "").slice(0, 32),
      note: sanitizeVerifiedNote(parsed.note || ""),
    };
  } catch {
    return null;
  }
}

export function parseVerifyCommand(rest) {
  const trimmed = String(rest || "").trim();
  if (!trimmed) {
    return {
      error: "Format: /verify <tag> [note | --clear]\nTip: paste output of kb-check.sh --brief after the tag.",
    };
  }
  const m = trimmed.match(/^(\S+)([\s\S]*)$/);
  if (!m) {
    return { error: "Format: /verify <tag> [note | --clear]" };
  }
  const tag = m[1].trim();
  const tail = String(m[2] || "").trim();
  if (!/^[A-Za-z0-9._-]+$/.test(tag)) {
    return { error: `Invalid release tag '${tag}'.` };
  }
  if (isProtectedInternalTag(tag)) {
    return { error: `Refusing to verify internal tag '${tag}'.` };
  }
  const lowTail = tail.toLowerCase();
  if (lowTail === "--clear" || lowTail === "clear") {
    return { tag, clear: true, device: "", note: "", kmiError: false };
  }

  let device = "";
  let note = "";
  let kmiError = false;
  if (/\bfeatures:\s*/i.test(tail) || /\bkb-check\s+brief\b/i.test(tail)) {
    const mDev = tail.match(/\bdevice:\s*([A-Za-z0-9._-]+)/i);
    if (mDev) device = mDev[1].trim().slice(0, 32);
    const mSel = tail.match(/\bselinux:\s*([A-Za-z0-9._/-]+)/i);
    const mFeat = tail.match(/\bfeatures:\s*([^\n]+)/i);
    const mKmi = tail.match(/\bdmesg_kmi:\s*([A-Za-z0-9/_-]+)/i);
    if (mKmi && /error/i.test(mKmi[1])) kmiError = true;
    const parts = [];
    if (mFeat) parts.push(mFeat[1].trim());
    if (mSel && mSel[1].trim().toLowerCase() !== "n/a") parts.push(`SELinux ${mSel[1].trim()}`);
    if (kmiError) parts.push("dmesg_kmi=ERROR");
    note = sanitizeVerifiedNote(parts.length ? parts.join(" | ") : tail);
  } else {
    note = sanitizeVerifiedNote(tail);
  }

  return { tag, clear: false, device, note, kmiError };
}

export function upsertVerifiedStamp(body, stamp) {
  let cleaned = String(body || "")
    .replace(KB_VERIFIED_MARKER_GLOBAL_RE, "")
    .replace(KB_VERIFIED_LINE_GLOBAL_RE, "")
    .replace(/\r\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trimEnd();

  if (!stamp) return cleaned;

  const date = /^\d{4}-\d{2}-\d{2}$/.test(String(stamp.date || "").trim())
    ? String(stamp.date).trim()
    : new Date().toISOString().slice(0, 10);
  const device = String(stamp.device || "marble")
    .trim()
    .replace(/[^A-Za-z0-9._-]+/g, "")
    .slice(0, 32) || "marble";
  const note = sanitizeVerifiedNote(stamp.note || "");
  const payload = { date, device, note };
  const markerLine = `<!-- kb-verified: ${JSON.stringify(payload)} -->`;
  const quoteLine = `> **Device Verified (${date}):** \`${device}\`${note ? ` — ${note}` : ""}`;
  return cleaned ? `${cleaned}\n\n${markerLine}\n${quoteLine}` : `${markerLine}\n${quoteLine}`;
}

async function findReleaseByTagOrId(env, { tag = "", relId = "" }) {
  const repo = repoFromEnv(env);
  const permHint =
    "Ensure GH_TOKEN in Cloudflare Worker Secrets has Contents: Read & write (required to view/edit drafts & releases).";

  if (relId) {
    const res = await ghFetch(env, `/repos/${repo}/releases/${encodeURIComponent(relId)}`);
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        error:
          res.status === 403 || res.status === 401
            ? `Failed to load release #${relId} (HTTP ${res.status}). ${permHint}`
            : `Failed to load release #${relId} (HTTP ${res.status}).`,
      };
    }
    const rel = await res.json().catch(() => null);
    if (!rel || !rel.id) return { ok: false, status: 404, error: `Release #${relId} not found.` };
    return { ok: true, rel };
  }

  let authDenied = false;
  const listRes = await ghFetch(env, `/repos/${repo}/releases?per_page=50`);
  if (listRes.ok) {
    const arr = await listRes.json().catch(() => []);
    if (Array.isArray(arr)) {
      const hit = arr.find((r) => r && String(r.tag_name || "") === tag);
      if (hit && hit.id) return { ok: true, rel: hit };
    }
  } else if (listRes.status === 403 || listRes.status === 401) {
    authDenied = true;
  }

  const byTagRes = await ghFetch(env, `/repos/${repo}/releases/tags/${encodeURIComponent(tag)}`);
  if (byTagRes.ok) {
    const rel = await byTagRes.json().catch(() => null);
    if (rel && rel.id) return { ok: true, rel };
  } else if (byTagRes.status === 403 || byTagRes.status === 401) {
    authDenied = true;
  }

  if (authDenied) {
    return { ok: false, status: 403, error: `GitHub returned HTTP 403 for '${tag}'. ${permHint}` };
  }
  return { ok: false, status: 404, error: `Release '${tag}' not found.` };
}

async function applyReleaseVerification(env, { tag = "", relId = "", clear = false, device = "", note = "", kmiError = false }) {
  const found = await findReleaseByTagOrId(env, { tag, relId });
  if (!found.ok) return found;
  const rel = found.rel;
  const relTag = String(rel.tag_name || "").trim();
  if (!relTag || isProtectedInternalTag(relTag)) {
    return { ok: false, status: 400, error: `Refusing to modify internal tag '${relTag || relId}'.` };
  }
  const audit = parseAuditMarker(rel.body);
  const resolvedDevice =
    String(device || (audit && audit.device) || "marble")
      .trim()
      .replace(/[^A-Za-z0-9._-]+/g, "")
      .slice(0, 32) || "marble";
  const stamp = clear
    ? null
    : {
        date: new Date().toISOString().slice(0, 10),
        device: resolvedDevice,
        note: sanitizeVerifiedNote(note),
      };
  const newBody = upsertVerifiedStamp(rel.body || "", stamp);
  const repo = repoFromEnv(env);
  const patchRes = await ghFetch(env, `/repos/${repo}/releases/${encodeURIComponent(rel.id)}`, {
    method: "PATCH",
    body: JSON.stringify({ body: newBody }),
  });
  if (!patchRes.ok) {
    const hint =
      patchRes.status === 403 || patchRes.status === 401
        ? " Grant Contents: Read & write to GH_TOKEN in Cloudflare Worker Secrets to update release verification."
        : "";
    return { ok: false, status: patchRes.status, error: `Failed to update release '${relTag}' (HTTP ${patchRes.status}).${hint}` };
  }
  const updatedRel = await patchRes.json().catch(() => ({ ...rel, body: newBody }));
  return { ok: true, rel: updatedRel, stamp, clear, kmiError };
}

export function summarizeDraftReleases(releases, repo, nowMs = Date.now()) {
  const pending = (Array.isArray(releases) ? releases : [])
    .filter((r) => r && (r.draft || r.prerelease) && r.tag_name && !isProtectedInternalTag(r.tag_name))
    .sort(
      (a, b) =>
        (Date.parse(b.created_at || b.published_at || "") || 0) -
        (Date.parse(a.created_at || a.published_at || "") || 0),
    );

  const lines = [`<b>Pending Draft &amp; Pre-Release Builds</b> — <code>${escapeHtml(repo)}</code>`];
  const keyboard = [];

  if (pending.length === 0) {
    lines.push("");
    lines.push("No pending draft or pre-release builds found.");
    lines.push("Note: GitHub requires Contents: Read &amp; write on GH_TOKEN to list draft releases.");
  } else {
    lines.push(`Found <b>${pending.length}</b> pending release(s):`);
    lines.push("");
    for (const rel of pending.slice(0, 6)) {
      const tag = String(rel.tag_name || "").trim();
      const kindTag = rel.draft ? "DRAFT" : "PRE";
      const rom = classifyReleaseRom(rel);
      const age = fmtAgeShort(rel.created_at || rel.published_at || "", nowMs);
      const primaryZip = (Array.isArray(rel.assets) ? rel.assets : []).find(
        (a) => a && /\.zip$/i.test(String(a.name || "")) && !/^restore-boot-/i.test(String(a.name || "")),
      );
      const sizeStr = primaryZip ? fmtMiB(primaryZip.size) : "no ZIP";
      const bodyStr = String(rel.body || "");
      const verified = parseVerifiedStamp(bodyStr);
      const verLabel = verified ? "Verified" : "Unverified";
      const qgHeld =
        /pre-publish quality gate\s*\(blocked/i.test(bodyStr) ||
        (/quality\s+gate/i.test(bodyStr) && /\b(?:blocked|held|fail:)\b/i.test(bodyStr));
      const relUrl = rel.html_url || `https://github.com/${repo}/releases/tag/${encodeURIComponent(tag)}`;
      lines.push(
        `- [${kindTag}] <a href="${escapeHtml(relUrl)}">${escapeHtml(tag)}</a> (${escapeHtml(rom)}, ${escapeHtml(sizeStr)}, ${escapeHtml(age)}, ${verLabel}${qgHeld ? ", QG: HELD" : ""})`,
      );

      if (rel.id && keyboard.length < 5) {
        const shortTag = tag.length > 16 ? `${tag.slice(0, 14)}..` : tag;
        const row = [{ text: `Promote ${shortTag}`, callback_data: `draft:pask:${rel.id}` }];
        if (!verified) {
          row.push({ text: "Verify", callback_data: `draft:vgo:${rel.id}` });
        }
        if (rel.draft === true) {
          row.push({ text: "Delete", callback_data: `draft:dask:${rel.id}` });
        }
        keyboard.push(row);
      }
    }
    if (pending.length > 6) {
      lines.push(`... (+${pending.length - 6} more pending release(s))`);
    }
  }

  keyboard.push([
    { text: "Refresh", callback_data: "draft:list" },
    { text: "Menu", callback_data: "menu:root" },
  ]);

  return {
    text: lines.join("\n"),
    parse_mode: "HTML",
    reply_markup: { inline_keyboard: keyboard },
  };
}

async function renderDraftsMessage(env) {
  const repo = repoFromEnv(env);
  const res = await ghFetch(env, `/repos/${repo}/releases?per_page=30`);
  if (!res.ok) {
    const hint =
      res.status === 403 || res.status === 401
        ? "\nEnsure GH_TOKEN in Cloudflare Worker Secrets has Contents: Read & write (required by GitHub to list and manage draft releases)."
        : "";
    return {
      text: `Failed to fetch draft releases (HTTP ${res.status}).${hint}`,
      reply_markup: {
        inline_keyboard: [[{ text: "Retry", callback_data: "draft:list" }, { text: "Menu", callback_data: "menu:root" }]],
      },
    };
  }
  const releases = await res.json().catch(() => []);
  return summarizeDraftReleases(releases, repo);
}

export const UPSTREAM_HIGH_RISK_PREFIXES = [
  "fs/namespace.c",
  "fs/stat.c",
  "fs/namei.c",
  "fs/open.c",
  "fs/readdir.c",
  "fs/proc/",
  "fs/overlayfs/",
  "fs/devpts/",
  "kernel/reboot.c",
  "kernel/sys.c",
  "scripts/kallsyms.c",
  "scripts/mod/modpost.c",
  "security/selinux/",
  "drivers/kernelsu",
  "build.sh",
  "arch/arm64/configs/",
];

export const UPSTREAM_MEDIUM_RISK_PREFIXES = [
  "mm/",
  "net/ipv4/tcp",
  "include/linux/fs.h",
  "include/linux/mount.h",
  "include/linux/sched.h",
  "drivers/android/",
  "android/abi_gki_",
];

function matchUpstreamRiskPrefix(path, prefixes) {
  const clean = String(path || "").trim().replace(/^[./]+/, "");
  if (!clean) return false;
  for (const pref of prefixes) {
    if (pref.endsWith("/")) {
      if (clean.startsWith(pref)) return true;
    } else if (clean === pref || clean.startsWith(pref)) {
      return true;
    }
  }
  return false;
}

export function assessUpstreamChangedFiles(files) {
  if (!Array.isArray(files) || files.length === 0) {
    return {
      risk: "UNKNOWN",
      highFiles: [],
      mediumFiles: [],
      totalFiles: 0,
      summary: "no file list available",
    };
  }
  const highFiles = [];
  const mediumFiles = [];
  const seenHigh = new Set();
  const seenMed = new Set();
  let totalFiles = 0;

  for (const raw of files) {
    const clean = String(raw || "").trim().replace(/^[./]+/, "");
    if (!clean) continue;
    totalFiles += 1;
    if (matchUpstreamRiskPrefix(clean, UPSTREAM_HIGH_RISK_PREFIXES)) {
      if (!seenHigh.has(clean)) {
        seenHigh.add(clean);
        highFiles.push(clean);
      }
    } else if (matchUpstreamRiskPrefix(clean, UPSTREAM_MEDIUM_RISK_PREFIXES)) {
      if (!seenMed.has(clean)) {
        seenMed.add(clean);
        mediumFiles.push(clean);
      }
    }
  }

  if (totalFiles === 0) {
    return {
      risk: "UNKNOWN",
      highFiles: [],
      mediumFiles: [],
      totalFiles: 0,
      summary: "no file list available",
    };
  }
  if (highFiles.length > 0) {
    const preview = highFiles.slice(0, 3).join(", ");
    const extra = highFiles.length > 3 ? ` (+${highFiles.length - 3})` : "";
    return {
      risk: "HIGH",
      highFiles,
      mediumFiles,
      totalFiles,
      summary: `sensitive files touched: ${preview}${extra}`,
    };
  }
  if (mediumFiles.length > 0) {
    const preview = mediumFiles.slice(0, 3).join(", ");
    const extra = mediumFiles.length > 3 ? ` (+${mediumFiles.length - 3})` : "";
    return {
      risk: "MEDIUM",
      highFiles: [],
      mediumFiles,
      totalFiles,
      summary: `core mm/net/ABI headers: ${preview}${extra}`,
    };
  }
  return {
    risk: "LOW",
    highFiles: [],
    mediumFiles: [],
    totalFiles,
    summary: `${totalFiles} driver/board file(s), no sensitive hook paths`,
  };
}

const FALLBACK_UPSTREAM_SOURCES = {
  "aospa-shadedark": {
    display: "AOSPA",
    repo: "aospa-shadedark/android_kernel_xiaomi_sm8450",
    ref: "calcite",
  },
  evolutionx: {
    display: "Evolution X",
    repo: "Evolution-X-Devices/kernel_xiaomi_sm8450",
    ref: "cnb-6.6",
  },
  pixelos: {
    display: "PixelOS",
    repo: "tgiraud2007/android_kernel_xiaomi_sm8450-6.6",
    ref: "seventeen",
  },
  lineage: {
    display: "LineageOS",
    repo: "LineageOS/android_kernel_xiaomi_sm8450",
    ref: "lineage-24.0",
  },
  crdroid: {
    display: "crDroid",
    repo: "crdroidandroid/android_kernel_xiaomi_sm8450",
    ref: "17.0",
  },
  infinityx: {
    display: "InfinityX",
    repo: "aosp-pablo/android_kernel_xiaomi_sm8450",
    ref: "17",
  },
  lunaris: {
    display: "Lunaris",
    repo: "dhanush281/android_kernel_xiaomi_sm8450",
    ref: "5.10.276",
  },
  melt: {
    display: "Melt",
    repo: "Pzqqt/android_kernel_xiaomi_marble",
    ref: "melt-rebase-4LazyGoogle",
  },
  bouquet: {
    display: "Bouquet",
    repo: "Pzqqt/android_kernel_xiaomi_marble",
    ref: "bouquet_ci",
  },
};

async function loadLiveSourcesConfig(env) {
  const merged = {};
  for (const [k, v] of Object.entries(FALLBACK_UPSTREAM_SOURCES)) {
    merged[k] = { ...v };
  }
  try {
    const repo = repoFromEnv(env);
    const ref = refFromEnv(env);
    const rawUrl = `https://raw.githubusercontent.com/${repo}/${encodeURIComponent(ref)}/config/sources.json`;
    const res = await fetch(rawUrl, { headers: { "User-Agent": USER_AGENT } });
    if (res && res.ok) {
      const cfg = await res.json().catch(() => null);
      if (cfg && typeof cfg === "object") {
        for (const [k, v] of Object.entries(cfg)) {
          if (!v || typeof v !== "object") continue;
          if (v.fetch === "git" && v.repo && v.ref) {
            merged[k] = {
              display: String(v.display || (merged[k] && merged[k].display) || k),
              repo: String(v.repo).trim(),
              ref: String(v.ref).trim(),
            };
          }
        }
      }
    }
  } catch {
    // Non-fatal; keep fallback table.
  }
  return merged;
}

export function parseChangelogTarget(rawText, sourcesMap = null) {
  const tokens = String(rawText || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return { picker: true };

  const table = sourcesMap && typeof sourcesMap === "object" ? sourcesMap : FALLBACK_UPSTREAM_SOURCES;
  const rawFirst = tokens[0];
  const rawSecond = tokens[1] || "";

  let lkmBranch = "";
  if (rawFirst === "lkm" || rawFirst === "aospa-lkm") {
    const cand = rawSecond || "calcite";
    if (!LKM_BRANCHES.includes(cand)) {
      return { error: `Unknown AOSPA LKM branch '${cand}'. Use: ${LKM_BRANCHES.join(", ")}.` };
    }
    lkmBranch = cand;
  } else if (rawFirst.startsWith("lkm-")) {
    const cand = rawFirst.slice(4);
    if (!LKM_BRANCHES.includes(cand)) {
      return { error: `Unknown AOSPA LKM branch '${cand}'. Use: ${LKM_BRANCHES.join(", ")}.` };
    }
    lkmBranch = cand;
  }

  if (lkmBranch) {
    const baseAospa = table["aospa-shadedark"] || FALLBACK_UPSTREAM_SOURCES["aospa-shadedark"];
    const brIdx = Math.max(0, LKM_BRANCHES.indexOf(lkmBranch));
    return {
      key: `lkm-${lkmBranch}`,
      label: `AOSPA LKM (${lkmBranch})`,
      upstreamRepo: baseAospa.repo,
      upstreamRef: lkmBranch,
      releaseMatchKey: "aospa-lkm",
      preflightSource: "aospa-shadedark",
      buildState: { ...defaultState("l"), br: brIdx },
      lkmBranch,
    };
  }

  const aliasMap = {
    aospa: "aospa-shadedark",
    "aospa-shadedark": "aospa-shadedark",
    evox: "evolutionx",
    "evolution-x": "evolutionx",
    evolutionx: "evolutionx",
    pixel: "pixelos",
    "pixel-os": "pixelos",
    pixelos: "pixelos",
    los: "lineage",
    lineage: "lineage",
    lineageos: "lineage",
    crdroid: "crdroid",
    infinity: "infinityx",
    infinityx: "infinityx",
    lunaris: "lunaris",
    melt: "melt",
    glow: "melt",
    bouquet: "bouquet",
  };
  const canonical = aliasMap[rawFirst];
  if (!canonical || !table[canonical]) {
    return {
      error: `Unknown ROM '${rawFirst}'. Use: aospa, lkm [calcite|beryl|vauxite], evolutionx, pixelos, lineage, crdroid, infinityx, lunaris, melt, bouquet.`,
    };
  }

  const meta = table[canonical];
  if (canonical === "aospa-shadedark") {
    return {
      key: "aospa",
      label: "AOSPA",
      upstreamRepo: meta.repo,
      upstreamRef: meta.ref,
      releaseMatchKey: "aospa-shadedark",
      preflightSource: "aospa-shadedark",
      buildState: defaultState("p"),
      lkmBranch: "",
    };
  }
  if (canonical === "melt" || canonical === "bouquet") {
    return {
      key: canonical,
      label: meta.display,
      upstreamRepo: meta.repo,
      upstreamRef: meta.ref,
      releaseMatchKey: canonical,
      preflightSource: "",
      buildState: { ...defaultState("z"), v: canonical === "melt" ? "m" : "b" },
      lkmBranch: "",
    };
  }

  const aospIdx = Math.max(0, AOSP_SOURCES.indexOf(canonical));
  return {
    key: canonical,
    label: meta.display || canonical,
    upstreamRepo: meta.repo,
    upstreamRef: meta.ref,
    releaseMatchKey: canonical,
    preflightSource: PREFLIGHT_ALLOWED_SOURCES.has(canonical) ? canonical : "",
    buildState: { ...defaultState("a"), src: aospIdx },
    lkmBranch: "",
  };
}

export function extractBaselineFromReleases(releases, target) {
  const list = (Array.isArray(releases) ? releases : []).filter(
    (r) => r && r.tag_name && !isProtectedInternalTag(r.tag_name),
  );
  const expectedRom = SOURCE_KEY_TO_ROM[target.releaseMatchKey] || "";
  const matches = list.filter((r) => {
    const rom = classifyReleaseRom(r);
    if (expectedRom && rom.toLowerCase() !== expectedRom.toLowerCase()) return false;
    if (target.lkmBranch) {
      const hay = `${r.tag_name || ""} ${r.name || ""} ${r.body || ""}`.toLowerCase();
      if (!hay.includes(target.lkmBranch)) return false;
    }
    return true;
  });

  if (matches.length === 0) return null;
  const rel = matches.find((r) => !r.draft) || matches[0];
  const body = String(rel.body || "");
  const audit = parseAuditMarker(body);

  let sha = "";
  const candidates = [
    audit && audit.kernel_commit ? String(audit.kernel_commit).trim() : "",
    extractBodyKernelCommit(body).commit,
  ];
  if (target.key === "aospa" || target.lkmBranch) {
    const mUname =
      body.match(/\*?\*?Kernel\s+`uname`\*?\*?\s*\|\s*`([^`]+)`/i) ||
      body.match(/^\s*-\s*\*?\*?Vermagic:?\*?\*?\s*`([^`]+)`/im);
    if (mUname) {
      const compat = parseCompatUname(mUname[1]);
      if (compat && compat.aospaSha) candidates.push(compat.aospaSha);
    }
  }
  for (const cand of candidates) {
    if (cand && /^[0-9a-fA-F]{7,40}$/.test(cand)) {
      sha = cand.toLowerCase();
      break;
    }
  }
  return {
    tag: String(rel.tag_name || "").trim(),
    date: String(rel.published_at || rel.created_at || "").slice(0, 10) || "n/a",
    sha,
    isDraft: Boolean(rel.draft),
  };
}

export function renderChangelogPicker() {
  return {
    text: "Select a ROM kernel tree to check live upstream commits and risk level:",
    reply_markup: {
      inline_keyboard: [
        [
          { text: "AOSPA", callback_data: "cl:v:aospa" },
          { text: "AOSPA LKM", callback_data: "cl:v:lkm-calcite" },
          { text: "Evolution X", callback_data: "cl:v:evolutionx" },
        ],
        [
          { text: "PixelOS", callback_data: "cl:v:pixelos" },
          { text: "LineageOS", callback_data: "cl:v:lineage" },
          { text: "crDroid", callback_data: "cl:v:crdroid" },
        ],
        [
          { text: "InfinityX", callback_data: "cl:v:infinityx" },
          { text: "Lunaris", callback_data: "cl:v:lunaris" },
        ],
        [
          { text: "Melt", callback_data: "cl:v:melt" },
          { text: "Bouquet", callback_data: "cl:v:bouquet" },
          { text: "Menu", callback_data: "menu:root" },
        ],
      ],
    },
  };
}

function shaMatchesPrefix(a, b) {
  const sa = String(a || "").trim().toLowerCase();
  const sb = String(b || "").trim().toLowerCase();
  if (!sa || !sb || sa.length < 7 || sb.length < 7) return false;
  return sa === sb || sa.startsWith(sb) || sb.startsWith(sa);
}

export function formatUpstreamChangelog(target, baseline, compareData, fallbackCommits = [], headCommitPayload = null, errorMsg = "") {
  const treeUrl = `https://github.com/${target.upstreamRepo}/commits/${encodeURIComponent(target.upstreamRef)}`;
  const lines = [
    `<b>Upstream Changelog — ${escapeHtml(target.label)}</b>`,
    `Tree: <code>${escapeHtml(target.upstreamRepo)}@${escapeHtml(target.upstreamRef)}</code>`,
  ];
  if (baseline) {
    lines.push(
      `Last release: <code>${escapeHtml(baseline.tag)}</code> (${escapeHtml(baseline.date)}${baseline.sha ? ` · ${escapeHtml(baseline.sha.slice(0, 10))}` : ""})`,
    );
  } else {
    lines.push("Last release: none published yet");
  }
  lines.push("");

  let headSha = "";
  let riskLevel = "UNKNOWN";
  let compareUrl = treeUrl;

  if (errorMsg) {
    lines.push(`Failed to fetch upstream commits: ${escapeHtml(errorMsg)}`);
  } else if (compareData && (compareData.status === "identical" || Number(compareData.ahead_by || 0) === 0) && compareData.status !== "diverged") {
    headSha = baseline && baseline.sha ? baseline.sha : "";
    riskLevel = "NONE";
    lines.push(`Up to date! No new upstream commits since <code>${escapeHtml(baseline ? baseline.tag : target.upstreamRef)}</code>.`);
    lines.push("Risk: <code>NONE</code>");
  } else if (compareData && Array.isArray(compareData.commits) && compareData.commits.length > 0 && compareData.status !== "diverged") {
    const isMany = compareData.status === "many";
    const rawCommits = compareData.commits;
    const newestFirst = [...rawCommits].reverse();
    headSha = String(newestFirst[0].sha || "").trim();
    const totalAhead = isMany ? "10+" : Math.max(Number(compareData.ahead_by || 0), rawCommits.length);
    const filesList = Array.isArray(compareData.files)
      ? compareData.files.map((f) => (f && f.filename ? f.filename : "")).filter(Boolean)
      : [];
    const riskRep = assessUpstreamChangedFiles(filesList);
    riskLevel = riskRep.risk;
    compareUrl = String(compareData.html_url || compareUrl);

    if (isMany) {
      lines.push(`New commits: <b>10+</b> (or rebased) | Recent Risk: <code>${escapeHtml(riskRep.risk)}</code> (${escapeHtml(riskRep.summary)})`);
    } else {
      lines.push(`New commits: <b>${totalAhead}</b> | Risk: <code>${escapeHtml(riskRep.risk)}</code> (${escapeHtml(riskRep.summary)})`);
    }
    lines.push("");
    for (const item of newestFirst.slice(0, 10)) {
      const sha7 = String(item.sha || "").slice(0, 7);
      const cObj = (item && item.commit) || {};
      const subj = String(cObj.message || "").split(/\r?\n/)[0].trim().slice(0, 68);
      const dt = String(((cObj.committer || cObj.author || {}).date) || "").slice(0, 10);
      lines.push(`- <code>${escapeHtml(sha7)}</code> ${escapeHtml(subj)}${dt ? ` (${escapeHtml(dt)})` : ""}`);
    }
    if (isMany) {
      lines.push("... (compare truncated for speed — tap Compare on GitHub for full diff)");
    } else if (typeof totalAhead === "number" && totalAhead > 10) {
      lines.push(`... (+${totalAhead - 10} older commit(s))`);
    }
  } else if (Array.isArray(fallbackCommits) && fallbackCommits.length > 0) {
    headSha = String((fallbackCommits[0] && fallbackCommits[0].sha) || "").trim();
    const headFiles =
      headCommitPayload && Array.isArray(headCommitPayload.files)
        ? headCommitPayload.files.map((f) => (f && f.filename ? f.filename : "")).filter(Boolean)
        : [];
    const riskRep = assessUpstreamChangedFiles(headFiles);
    riskLevel = riskRep.risk;
    const reason =
      compareData && compareData.status === "diverged"
        ? `Baseline <code>${escapeHtml(baseline ? baseline.sha.slice(0, 10) : "")}</code> diverged (tree rebased)`
        : baseline && baseline.sha
          ? `Compare unavailable for <code>${escapeHtml(baseline.sha.slice(0, 10))}</code> (rebased/squashed)`
          : "No baseline commit recorded";
    lines.push(`${reason} — latest commits on <code>${escapeHtml(target.upstreamRef)}</code>:`);
    if (riskRep.risk !== "UNKNOWN") {
      lines.push(`HEAD Risk: <code>${escapeHtml(riskRep.risk)}</code> (${escapeHtml(riskRep.summary)})`);
    }
    lines.push("");
    for (const item of fallbackCommits.slice(0, 8)) {
      const sha7 = String(item.sha || "").slice(0, 7);
      const cObj = (item && item.commit) || {};
      const subj = String(cObj.message || "").split(/\r?\n/)[0].trim().slice(0, 68);
      const dt = String(((cObj.committer || cObj.author || {}).date) || "").slice(0, 10);
      lines.push(`- <code>${escapeHtml(sha7)}</code> ${escapeHtml(subj)}${dt ? ` (${escapeHtml(dt)})` : ""}`);
    }
  } else {
    lines.push("No upstream commits returned for this branch.");
  }

  const keyboard = [];
  const row1 = [{ text: `Build Now (${target.label})`, callback_data: encodeState(target.buildState) }];
  if (target.lkmBranch && /^[0-9a-f]{7,40}$/i.test(headSha)) {
    const lkmCb = `compat:lkm:${target.lkmBranch}:${headSha.slice(0, 12)}`;
    if (utf8ByteLen(lkmCb) <= 64) {
      row1.push({ text: `Build LKM @ ${headSha.slice(0, 8)}`, callback_data: lkmCb });
    }
  }
  keyboard.push(row1);

  if (riskLevel === "HIGH" && target.preflightSource && PREFLIGHT_ALLOWED_SOURCES.has(target.preflightSource)) {
    keyboard.push([{ text: "Pre-Flight Guard", callback_data: `cl:pf:${target.preflightSource}` }]);
  }

  keyboard.push([
    { text: compareData && compareData.html_url ? "Compare on GitHub" : "Upstream Commits", url: compareUrl },
    { text: "Refresh", callback_data: `cl:v:${target.key}` },
    { text: "Other ROM", callback_data: "cl:menu" },
  ]);

  return {
    text: lines.join("\n"),
    parse_mode: "HTML",
    reply_markup: { inline_keyboard: keyboard },
  };
}

async function fetchRecentCommitFilenames(env, upstreamRepo, commits, maxCount = 3) {
  const picked = (Array.isArray(commits) ? commits : []).slice(0, maxCount).filter((c) => c && c.sha);
  const payloads = await Promise.all(
    picked.map((c) =>
      fetchGitHubPublicFallback(env, `/repos/${upstreamRepo}/commits/${encodeURIComponent(c.sha)}`)
        .then((res) => (res && res.ok ? res.json().catch(() => null) : null))
        .catch(() => null),
    ),
  );
  const files = [];
  const seen = new Set();
  for (const p of payloads) {
    if (!p || !Array.isArray(p.files)) continue;
    for (const f of p.files) {
      const name = f && f.filename ? String(f.filename).trim() : "";
      if (name && !seen.has(name)) {
        seen.add(name);
        files.push(name);
      }
    }
  }
  return files;
}

async function renderChangelogMessage(env, rawArgs = "") {
  const sourcesMap = await loadLiveSourcesConfig(env);
  const parsed = parseChangelogTarget(rawArgs, sourcesMap);
  if (parsed.picker) return renderChangelogPicker();
  if (parsed.error) return { text: parsed.error, reply_markup: renderChangelogPicker().reply_markup };

  const repo = repoFromEnv(env);
  let releases = [];
  let commits = [];
  let errorMsg = "";

  const [relRes, commitsRes] = await Promise.all([
    fetchGitHubPublicFallback(env, `/repos/${repo}/releases?per_page=30`).catch(() => null),
    fetchGitHubPublicFallback(
      env,
      `/repos/${parsed.upstreamRepo}/commits?sha=${encodeURIComponent(parsed.upstreamRef)}&per_page=10`,
    ).catch(() => null),
  ]);

  if (relRes && relRes.ok) {
    const relData = await relRes.json().catch(() => []);
    if (Array.isArray(relData)) releases = relData;
  }

  if (!commitsRes || !commitsRes.ok) {
    errorMsg = `GitHub commits HTTP ${commitsRes ? commitsRes.status : "network error"}`;
    return formatUpstreamChangelog(parsed, extractBaselineFromReleases(releases, parsed), null, [], null, errorMsg);
  }
  const cData = await commitsRes.json().catch(() => []);
  if (Array.isArray(cData)) commits = cData;

  const baseline = extractBaselineFromReleases(releases, parsed);
  if (commits.length === 0) {
    return formatUpstreamChangelog(parsed, baseline, null, [], null, "");
  }

  const headCommit = commits[0];
  const headSha = String(headCommit.sha || "").trim();

  if (!baseline || !baseline.sha) {
    const hRes = headSha
      ? await fetchGitHubPublicFallback(env, `/repos/${parsed.upstreamRepo}/commits/${encodeURIComponent(headSha)}`).catch(() => null)
      : null;
    const headCommitPayload = hRes && hRes.ok ? await hRes.json().catch(() => null) : null;
    return formatUpstreamChangelog(parsed, baseline, null, commits, headCommitPayload, "");
  }

  if (shaMatchesPrefix(headSha, baseline.sha)) {
    return formatUpstreamChangelog(parsed, baseline, { status: "identical", ahead_by: 0, commits: [], files: [] }, [], null, "");
  }

  const baseIdx = commits.findIndex((c) => c && shaMatchesPrefix(c.sha, baseline.sha));
  if (baseIdx >= 1) {
    // Baseline is within the newest 10 commits: safe to call lightweight /compare for exact changed files.
    const spec = `${encodeURIComponent(baseline.sha)}...${encodeURIComponent(parsed.upstreamRef)}`;
    const cmpRes = await fetchGitHubPublicFallback(env, `/repos/${parsed.upstreamRepo}/compare/${spec}`).catch(() => null);
    if (cmpRes && cmpRes.ok) {
      const cmpJson = await cmpRes.json().catch(() => null);
      if (cmpJson && cmpJson.status !== "diverged") {
        return formatUpstreamChangelog(parsed, baseline, cmpJson, [], null, "");
      }
    }
    const recentFiles = await fetchRecentCommitFilenames(env, parsed.upstreamRepo, commits.slice(0, baseIdx), 3);
    const synthCompare = {
      status: "ahead",
      ahead_by: baseIdx,
      html_url: `https://github.com/${parsed.upstreamRepo}/compare/${encodeURIComponent(baseline.sha.slice(0, 12))}...${encodeURIComponent(headSha.slice(0, 12))}`,
      commits: commits.slice(0, baseIdx).reverse(),
      files: recentFiles.map((filename) => ({ filename })),
    };
    return formatUpstreamChangelog(parsed, baseline, synthCompare, [], null, "");
  }

  // Baseline is >= 10 commits behind (e.g. Linux LTS merge) or rebased: avoid 2 MB /compare payload in Cloudflare Worker.
  const recentFiles = await fetchRecentCommitFilenames(env, parsed.upstreamRepo, commits, 3);
  const manyCompare = {
    status: "many",
    ahead_by: "10+",
    html_url: `https://github.com/${parsed.upstreamRepo}/compare/${encodeURIComponent(baseline.sha.slice(0, 12))}...${encodeURIComponent(headSha.slice(0, 12))}`,
    commits: [...commits].reverse(),
    files: recentFiles.map((filename) => ({ filename })),
  };
  return formatUpstreamChangelog(parsed, baseline, manyCompare, [], null, "");
}

function parseTestSusfsCommand(rest) {
  const tokens = String(rest || "").trim().split(/\s+/).filter(Boolean);
  let kernel_source = "aospa-shadedark";
  let manager = "kernelsu";
  let susfs = "latest";
  let susfs_ref = "";
  let ksu_ref = "";

  const srcAliases = {
    aospa: "aospa-shadedark",
    los: "lineage",
    evox: "evolutionx",
    "evolution-x": "evolutionx",
    "pixel-os": "pixelos",
  };
  const mgrAliases = {
    ksu: "kernelsu",
    kernelsu: "kernelsu",
    "ksu-next": "kernelsu-next",
    ksunext: "kernelsu-next",
    next: "kernelsu-next",
    "kernelsu-next": "kernelsu-next",
    sukisu: "sukisu-nova",
    suki: "sukisu-nova",
    nova: "sukisu-nova",
    "sukisu-nova": "sukisu-nova",
    baka: "bakasu",
    bakasu: "bakasu",
  };
  const validSources = new Set(["aospa-shadedark", ...AOSP_SOURCES, "bouquet", "melt"]);

  for (const tok of tokens) {
    const low = tok.toLowerCase();
    if (low.startsWith("susfs=")) {
      const v = low.slice(6);
      if (v !== "latest" && v !== "stable") return { error: `Invalid susfs channel '${v}'. Use latest or stable.` };
      susfs = v;
    } else if (low.startsWith("susfs_ref=") || low.startsWith("ref=")) {
      const v = tok.slice(tok.indexOf("=") + 1).trim();
      if (!/^[A-Za-z0-9_./+-]{4,64}$/.test(v)) return { error: `Invalid susfs_ref '${v}'.` };
      susfs_ref = v;
    } else if (low.startsWith("ksu_ref=") || low.startsWith("ksu=")) {
      const v = tok.slice(tok.indexOf("=") + 1).trim();
      if (!/^[A-Za-z0-9_./+-]{2,64}$/.test(v)) return { error: `Invalid ksu_ref '${v}'.` };
      ksu_ref = v;
    } else if (mgrAliases[low]) {
      manager = mgrAliases[low];
    } else if (srcAliases[low] || validSources.has(low)) {
      kernel_source = srcAliases[low] || low;
    } else {
      return { error: `Unknown /testsusfs token '${tok}'. Example: /testsusfs aospa ksu susfs=latest` };
    }
  }

  return {
    workflow: "test-susfs.yml",
    label: `SUSFS Sandbox (${kernel_source} / ${manager} / ${susfs}${susfs_ref ? ` @ ${susfs_ref.slice(0, 12)}` : ""})`,
    inputs: { kernel_source, manager, susfs, susfs_ref, ksu_ref },
  };
}

function parseMatrixCommand(rest) {
  const tok = String(rest || "").trim().toLowerCase() || "both";
  if (tok !== "both" && tok !== "latest" && tok !== "stable") {
    return { error: `Invalid /matrix channel '${tok}'. Use both, latest, or stable.` };
  }
  return {
    workflow: "compat-matrix.yml",
    label: `SUSFS Compatibility Matrix (${tok})`,
    inputs: { channel: tok },
  };
}

async function handleMessage(msg, env) {
  const fromId = msg.from && msg.from.id;
  if (!isAllowedUser(fromId, env)) return;

  const text = String(msg.text || "").trim();
  if (!text.startsWith("/")) return;

  const chatId = msg.chat.id;
  const threadId = msg.message_thread_id;
  const replyBase = {
    chat_id: chatId,
    disable_web_page_preview: true,
    ...(threadId ? { message_thread_id: threadId } : {}),
  };

  const match = text.match(/^\/([a-zA-Z0-9_]+)(?:@[a-zA-Z0-9_]+)?(?:\s+([\s\S]*))?$/);
  if (!match) return;
  const cmd = match[1].toLowerCase();
  const rest = (match[2] || "").trim();

  try {
    if (cmd === "start" || cmd === "help") {
      const root = renderRootMenu();
      await tgApi(env, "sendMessage", { ...replyBase, text: helpText(), reply_markup: root.reply_markup });
      return;
    }

    if (cmd === "build" || cmd === "menu") {
      const root = renderRootMenu();
      await tgApi(env, "sendMessage", { ...replyBase, text: root.text, reply_markup: root.reply_markup });
      return;
    }

    if (cmd === "presets" || cmd === "preset") {
      if (rest) {
        const confirmView = renderPresetConfirm(rest);
        if (!confirmView) {
          const ids = BUILD_PRESETS.map((p) => p.id).join(", ");
          await tgApi(env, "sendMessage", { ...replyBase, text: `Unknown preset '${rest}'. Available: ${ids}` });
          return;
        }
        await tgApi(env, "sendMessage", { ...replyBase, text: confirmView.text, reply_markup: confirmView.reply_markup });
        return;
      }
      const view = renderPresetsMenu();
      await tgApi(env, "sendMessage", { ...replyBase, text: view.text, reply_markup: view.reply_markup });
      return;
    }

    if (cmd === "ops") {
      if (rest) {
        const confirmView = renderOpsConfirm(rest);
        if (!confirmView) {
          const ids = OPS_ACTIONS.map((op) => op.id).join(", ");
          await tgApi(env, "sendMessage", { ...replyBase, text: `Unknown operation '${rest}'. Available: ${ids}` });
          return;
        }
        await tgApi(env, "sendMessage", { ...replyBase, text: confirmView.text, reply_markup: confirmView.reply_markup });
        return;
      }
      const view = renderOpsMenu();
      await tgApi(env, "sendMessage", { ...replyBase, text: view.text, reply_markup: view.reply_markup });
      return;
    }

    if (cmd === "health") {
      const view = await renderHealthMessage(env);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      return;
    }

    if (cmd === "stats") {
      const view = await renderStatsMessage(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      return;
    }

    if (cmd === "check") {
      const view = renderCheckCommandMessage();
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        parse_mode: view.parse_mode,
        reply_markup: view.reply_markup,
      });
      return;
    }

    if (cmd === "verify" || cmd === "verified") {
      const parsed = parseVerifyCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const res = await applyReleaseVerification(env, parsed);
      if (!res.ok) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Verification failed: ${res.error}` });
        return;
      }
      const rel = res.rel;
      const relTag = String(rel.tag_name || parsed.tag).trim();
      const lines = res.clear
        ? [`<b>Cleared Device Verification</b> — <code>${escapeHtml(relTag)}</code>`]
        : [
            `<b>Device Verification Saved</b> — <code>${escapeHtml(relTag)}</code>`,
            `Device: <code>${escapeHtml(res.stamp.device)}</code> | Date: <code>${escapeHtml(res.stamp.date)}</code>`,
            ...(res.stamp.note ? [`Summary: ${escapeHtml(res.stamp.note)}`] : []),
            ...(res.kmiError ? ["Warning: dmesg_kmi=ERROR detected in pasted report. Review before promoting."] : []),
          ];
      const kb = [];
      const row1 = [];
      if (rel.draft || rel.prerelease) {
        const promCb = `promote:ask:${relTag}`;
        if (utf8ByteLen(promCb) <= 64) {
          row1.push({ text: "Promote to Public", callback_data: promCb });
        }
        row1.push({ text: "Drafts", callback_data: "draft:list" });
      } else {
        const syncCb = `chan:sync:${relTag}`;
        if (utf8ByteLen(syncCb) <= 64) {
          row1.push({ text: "Sync Channel Caption", callback_data: syncCb });
        }
      }
      if (row1.length > 0) kb.push(row1);
      if (rel.html_url) {
        kb.push([{ text: "Open Release", url: rel.html_url }]);
      }
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: lines.join("\n"),
        parse_mode: "HTML",
        ...(kb.length ? { reply_markup: { inline_keyboard: kb } } : {}),
      });
      return;
    }

    if (cmd === "drafts" || cmd === "draft") {
      const view = await renderDraftsMessage(env);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
      });
      return;
    }

    if (cmd === "changelog" || cmd === "cl") {
      const view = await renderChangelogMessage(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
      });
      return;
    }

    if (cmd === "compat") {
      const view = await renderCompatMessage(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
      });
      return;
    }

    if (cmd === "promote") {
      const parsed = parsePromoteCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: dispatched.ok
          ? `Promotion started: ${parsed.label}\nWorkflow: promote-release.yml`
          : `Failed to dispatch promote-release.yml: ${dispatched.error}`,
        ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
      });
      return;
    }

    if (cmd === "channel" || cmd === "chan") {
      const view = await renderChannelMessage(env, rest.trim());
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
      });
      return;
    }

    if (cmd === "editcaption" || cmd === "caption") {
      const parsed = parseEditCaptionCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: dispatched.ok
          ? `Channel update started: ${parsed.label}\nWorkflow: channel-manager.yml`
          : `Failed to dispatch channel-manager.yml: ${dispatched.error}`,
        ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
      });
      return;
    }

    if (cmd === "pinindex" || cmd === "index") {
      const parsed = parsePinIndexCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: dispatched.ok
          ? `Channel index job started: ${parsed.label}\nWorkflow: channel-manager.yml`
          : `Failed to dispatch channel-manager.yml: ${dispatched.error}`,
        ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
      });
      return;
    }

    if (cmd === "news") {
      const parsed = parseNewsCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      if (parsed.mode === "view") {
        const view = await renderNewsMessage(env, parsed.feedId);
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: dispatched.ok
          ? `News feed job started: ${parsed.label}\nWorkflow: news-feed.yml`
          : `Failed to dispatch news-feed.yml: ${dispatched.error}`,
        ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
      });
      return;
    }

    if (cmd === "announce") {
      const parsed = parseAnnounceCommand(rest, repoFromEnv(env));
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const confirmView = renderAnnounceConfirm(parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: confirmView.text,
        parse_mode: confirmView.parse_mode,
        reply_markup: confirmView.reply_markup,
      });
      return;
    }

    if (cmd === "yank") {
      const parsed = parseYankCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const confirmView = renderYankConfirm(parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: confirmView.text,
        parse_mode: confirmView.parse_mode,
        reply_markup: confirmView.reply_markup,
      });
      return;
    }

    if (cmd === "logs" || cmd === "log") {
      const view = await renderLogsMessage(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
      });
      return;
    }

    if (cmd === "status") {
      const view = await renderStatusMessage(env);
      await tgApi(env, "sendMessage", { ...replyBase, text: view.text, reply_markup: view.reply_markup });
      return;
    }

    if (cmd === "latest") {
      const view = await renderLatestMessage(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      return;
    }

    if (cmd === "releases" || cmd === "rel") {
      const view = await renderReleasesMessage(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      return;
    }

    if (cmd === "diff") {
      const view = await renderDiffMessage(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
      });
      return;
    }

    if (cmd === "id" || cmd === "whoami") {
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: `Telegram User ID: <code>${escapeHtml(fromId)}</code>\nChat ID: <code>${escapeHtml(chatId)}</code>\n\nSet this User ID in GitHub Secret/Variable <code>TELEGRAM_ADMIN_CHAT_ID</code> for private build notifications.`,
        parse_mode: "HTML",
      });
      return;
    }

    if (cmd === "rebuild" || cmd === "reproduce") {
      const parsed = parseRebuildCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      if (dispatched.ok) {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Workflow started: ${parsed.label}\nWorkflow: reproduce.yml`,
          reply_markup: {
            inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]],
          },
        });
      } else {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Failed to dispatch reproduce.yml: ${dispatched.error}`,
        });
      }
      return;
    }

    if (cmd === "dryrun" || cmd === "dry_run") {
      const parsed = parseDryRunCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      if (dispatched.ok) {
        const tgNote = parsed.inputs.send_telegram === "true"
          ? "\nMatrix summary will be sent to Telegram upon completion (~2-3 min)."
          : "\nTelegram notification disabled (check GitHub Actions).";
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Dry-run started: ${parsed.label}${tgNote}`,
          reply_markup: {
            inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]],
          },
        });
      } else {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Failed to dispatch dry-run.yml: ${dispatched.error}`,
        });
      }
      return;
    }

    if (cmd === "preflight" || cmd === "pre_flight") {
      const parsed = parsePreflightCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid /preflight command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: dispatched.ok
          ? `Pre-flight guard started: ${parsed.label}\n${parsed.inputs.notify_telegram === "true" ? "Report will be sent to Admin chat (~20s)." : "Telegram report disabled (check GitHub Actions)."}`
          : `Failed to dispatch preflight.yml: ${dispatched.error}`,
        ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
      });
      return;
    }

    if (cmd === "testsusfs" || cmd === "test_susfs") {
      const parsed = parseTestSusfsCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: dispatched.ok
          ? `Sandbox started: ${parsed.label}\nResult will be sent to Admin DM (~60s).`
          : `Failed to dispatch test-susfs.yml: ${dispatched.error}`,
        ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
      });
      return;
    }

    if (cmd === "matrix") {
      const parsed = parseMatrixCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: dispatched.ok
          ? `Matrix started: ${parsed.label}\nSummary will be sent to Admin DM (~2 min).`
          : `Failed to dispatch compat-matrix.yml: ${dispatched.error}`,
        ...(dispatched.ok ? { reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] } } : {}),
      });
      return;
    }

    if (cmd === "queue" || cmd === "q") {
      const view = await renderQueueMessage(env);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      return;
    }

    if (cmd === "rollback" || cmd === "rb") {
      const view = await renderRollbackMessage(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      return;
    }

    if (cmd === "cancel") {
      if (!/^\d+$/.test(rest)) {
        await tgApi(env, "sendMessage", { ...replyBase, text: "Format: /cancel <run_id> (or use /status and tap Cancel)." });
        return;
      }
      const res = await cancelWorkflowRun(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: res.ok ? `Cancel requested for run #${rest}.` : `Failed to cancel run #${rest} (${res.error}).`,
      });
      return;
    }

    if (cmd === "lkm") {
      const parsed = parseLkmCommand(rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      if (dispatched.ok) {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Workflow started: ${parsed.label}\nWorkflow: ${parsed.workflow}`,
          reply_markup: {
            inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]],
          },
        });
      } else {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Failed to dispatch ${parsed.workflow}: ${dispatched.error}`,
        });
      }
      return;
    }

    if (cmd === "aospa" || cmd === "aosp" || cmd === "melt" || cmd === "bouquet") {
      const parsed = parseQuickCommand(cmd, rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${parsed ? parsed.error : "Invalid command."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      if (dispatched.ok) {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Workflow started: ${parsed.label}\nWorkflow: ${parsed.workflow}`,
          reply_markup: {
            inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]],
          },
        });
      } else {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `Failed to dispatch ${parsed.workflow}: ${dispatched.error}`,
        });
      }
    }
  } catch (err) {
    await tgApi(env, "sendMessage", { ...replyBase, text: `Error: ${sanitizeError(err, env)}` });
  }
}

async function handleCallback(cb, env) {
  const fromId = cb.from && cb.from.id;
  if (!isAllowedUser(fromId, env)) {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unauthorized", show_alert: false });
    return;
  }

  const data = String(cb.data || "");
  const msg = cb.message;
  if (!msg || !msg.chat) {
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
    return;
  }

  const editBase = {
    chat_id: msg.chat.id,
    message_id: msg.message_id,
    disable_web_page_preview: true,
  };

  try {
    if (data === "menu:root") {
      const root = renderRootMenu();
      await tgApi(env, "editMessageText", { ...editBase, text: root.text, reply_markup: root.reply_markup });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    if (data.startsWith("chan:")) {
      if (data === "chan:view") {
        const view = await renderChannelMessage(env);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("chan:tag:")) {
        const tag = data.slice("chan:tag:".length).trim();
        if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid tag.", show_alert: true });
          return;
        }
        const view = await renderChannelMessage(env, tag);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data === "chan:act:refresh-index" || data === "chan:act:repin-index") {
        const action = data.endsWith("repin-index") ? "repin-index" : "refresh-index";
        const dispatched = await dispatchWorkflow(env, {
          workflow: "channel-manager.yml",
          label: action === "repin-index" ? "Re-Pin Channel Index" : "Refresh Channel Index",
          inputs: { action, tag: "", note: "", clear_note: "false", slot: "", dry_run: "false" },
        });
        if (dispatched.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Dispatched ${action}...`,
          });
          await tgApi(env, "sendMessage", {
            chat_id: msg.chat.id,
            ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
            text: `Channel index job started (${action}).\nWorkflow: channel-manager.yml`,
            disable_web_page_preview: true,
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
          });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }

      if (data.startsWith("chan:sync:") || data.startsWith("chan:clr:")) {
        const clearNote = data.startsWith("chan:clr:");
        const tag = data.slice(clearNote ? "chan:clr:".length : "chan:sync:".length).trim();
        if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid tag.", show_alert: true });
          return;
        }
        const action = clearNote ? "edit-caption" : "sync-caption";
        const dispatched = await dispatchWorkflow(env, {
          workflow: "channel-manager.yml",
          label: `${clearNote ? "Clear Caption Note" : "Sync Caption"} (${tag})`,
          inputs: {
            action,
            tag,
            note: "",
            clear_note: clearNote ? "true" : "false",
            slot: "",
            dry_run: "false",
          },
        });
        if (dispatched.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Dispatched ${action} for ${tag}...`,
          });
          await tgApi(env, "sendMessage", {
            chat_id: msg.chat.id,
            ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
            text: `Channel caption job started for ${tag} (${action}).\nWorkflow: channel-manager.yml`,
            disable_web_page_preview: true,
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
          });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }

      if (data.startsWith("chan:rmask:")) {
        const tag = data.slice("chan:rmask:".length).trim();
        if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid tag.", show_alert: true });
          return;
        }
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: `<b>Confirm Remove Slot</b>\n\nRemove <code>${escapeHtml(tag)}</code> from the live pinned Latest Releases Index?\n(This does not delete the ZIP message in the channel.)`,
          parse_mode: "HTML",
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Confirm Remove", callback_data: `chan:rmgo:${tag}` },
                { text: "Cancel", callback_data: `chan:tag:${tag}` },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("chan:rmgo:")) {
        const tag = data.slice("chan:rmgo:".length).trim();
        if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid tag.", show_alert: true });
          return;
        }
        const dispatched = await dispatchWorkflow(env, {
          workflow: "channel-manager.yml",
          label: `Remove Channel Index Slot (${tag})`,
          inputs: {
            action: "remove-slot",
            tag: "",
            note: "",
            clear_note: "false",
            slot: tag,
            dry_run: "false",
          },
        });
        if (dispatched.ok) {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: `Remove slot job started for <code>${escapeHtml(tag)}</code>.\nWorkflow: channel-manager.yml`,
            parse_mode: "HTML",
            reply_markup: {
              inline_keyboard: [
                [{ text: "Open Actions", url: dispatched.actionsUrl }],
                [{ text: "Back to Channel", callback_data: "chan:view" }],
              ],
            },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Removing ${tag} from index...` });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }
    }

    if (data.startsWith("news:")) {
      if (data === "news:view") {
        const view = await renderNewsMessage(env);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data.startsWith("news:feed:")) {
        const fid = data.slice("news:feed:".length).trim().toLowerCase();
        if (!fid || !VALID_NEWS_FEED_RE.test(fid)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid feed id.", show_alert: true });
          return;
        }
        const view = await renderNewsMessage(env, fid);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (data === "news:dir" || data === "news:repin") {
        const action = data === "news:repin" ? "repin-directory" : "refresh-directory";
        const dispatched = await dispatchWorkflow(env, {
          workflow: "news-feed.yml",
          label: action === "repin-directory" ? "Re-Pin APK & Tools Directory" : "Refresh APK & Tools Directory",
          inputs: { action, feed_id: "", dry_run: "false", force_post: "false", seed_only: "false" },
        });
        if (dispatched.ok) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Dispatched ${action}...` });
          await tgApi(env, "sendMessage", {
            chat_id: msg.chat.id,
            ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
            text: `News directory job started (${action}).\nWorkflow: news-feed.yml`,
            disable_web_page_preview: true,
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
          });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }

      const parts = data.split(":");
      const op = parts[1] || "";
      const fid = (parts[2] || "").trim().toLowerCase();
      if ((op === "run" || op === "dry" || op === "seed" || op === "force" || op === "mute" || op === "unmute") && (!fid || VALID_NEWS_FEED_RE.test(fid))) {
        if ((op === "force" || op === "mute" || op === "unmute") && !fid) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Missing feed id.", show_alert: true });
          return;
        }
        const wfAction = (op === "mute" || op === "unmute") ? op : "poll";
        const dispatched = await dispatchWorkflow(env, {
          workflow: "news-feed.yml",
          label: `News ${op}${fid ? ` (${fid})` : ""}`,
          inputs: {
            action: wfAction,
            feed_id: fid,
            dry_run: op === "dry" ? "true" : "false",
            force_post: op === "force" ? "true" : "false",
            seed_only: op === "seed" ? "true" : "false",
          },
        });
        if (dispatched.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Dispatched news ${op}${fid ? ` (${fid})` : ""}...`,
          });
          await tgApi(env, "sendMessage", {
            chat_id: msg.chat.id,
            ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
            text: `News feed job started (${op}${fid ? `: ${fid}` : ""}).\nWorkflow: news-feed.yml`,
            disable_web_page_preview: true,
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
          });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }
    }

    if (data.startsWith("ann:")) {
      if (data === "ann:cancel") {
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: "Announcement cancelled.",
          reply_markup: { inline_keyboard: [] },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Cancelled" });
        return;
      }
      const mAnn = data.match(/^ann:go:(channel|news):(0|1)$/);
      if (mAnn) {
        const target = mAnn[1];
        const silent = mAnn[2] === "1";
        const bodyText = extractAnnounceFromPreviewMessage(msg);
        if (!bodyText) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Could not read announcement body.", show_alert: true });
          return;
        }
        const rechecked = parseAnnounceCommand(`${target}${silent ? " --silent" : ""} ${bodyText}`, repoFromEnv(env));
        if (!rechecked || rechecked.error) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: rechecked ? rechecked.error : "Invalid announcement", show_alert: true });
          return;
        }
        const dispatched = await dispatchWorkflow(env, {
          workflow: "news-feed.yml",
          label: `Announcement (${target}${silent ? ", silent" : ""})`,
          inputs: {
            action: "announce",
            feed_id: "",
            dry_run: "false",
            force_post: "false",
            seed_only: "false",
            announce_target: target,
            announce_text: rechecked.text,
            announce_silent: silent ? "true" : "false",
          },
        });
        if (dispatched.ok) {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: `<b>Announcement dispatched</b>\nTarget: <code>${escapeHtml(target)}</code> (${silent ? "silent" : "normal"})\n\n<pre>${escapeHtml(rechecked.text)}</pre>`,
            parse_mode: "HTML",
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Announcement dispatched!" });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }
    }

    if (data.startsWith("yank:")) {
      if (data === "yank:cancel") {
        await tgApi(env, "editMessageText", { ...editBase, text: "Release yank cancelled." });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Cancelled" });
        return;
      }
      if (data.startsWith("yank:go:")) {
        const parts = data.split(":");
        const announceFlag = parts[2] === "1" ? "true" : "false";
        const dryFlag = parts[3] === "1" ? "true" : "false";
        const extracted = extractYankFromPreviewMessage(msg);
        if (!extracted.tag || !/^[A-Za-z0-9._-]+$/.test(extracted.tag) || isProtectedInternalTag(extracted.tag)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Could not read release tag.", show_alert: true });
          return;
        }
        const dispatched = await dispatchWorkflow(env, {
          workflow: "channel-manager.yml",
          label: `Yank ${extracted.tag}`,
          inputs: {
            action: "yank-release",
            tag: extracted.tag,
            note: extracted.reason,
            clear_note: "false",
            slot: "",
            announce_yank: announceFlag,
            dry_run: dryFlag,
          },
        });
        if (dispatched.ok) {
          await tgApi(env, "editMessageText", {
            ...editBase,
            text: `Release yank started for ${extracted.tag} (${dryFlag === "true" ? "dry-run" : "live"}).\nWorkflow: channel-manager.yml`,
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Yanking ${extracted.tag}...` });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }
    }

    if (data.startsWith("promote:")) {
      const firstColon = data.indexOf(":");
      const secondColon = data.indexOf(":", firstColon + 1);
      const action = secondColon > firstColon ? data.slice(firstColon + 1, secondColon) : "";
      const tag = secondColon > firstColon ? data.slice(secondColon + 1).trim() : "";
      if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: "Invalid or protected release tag.",
          show_alert: true,
        });
        return;
      }
      const existingRows = Array.isArray(msg.reply_markup?.inline_keyboard)
        ? msg.reply_markup.inline_keyboard.filter(
            (row) => Array.isArray(row) && !row.some((btn) => String(btn?.callback_data || "").startsWith("promote:")),
          )
        : [];
      const markupBase = { chat_id: msg.chat.id, message_id: msg.message_id };

      if (action === "ask") {
        await tgApi(env, "editMessageReplyMarkup", {
          ...markupBase,
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Confirm Promote", callback_data: `promote:go:${tag}` },
                { text: "Cancel", callback_data: `promote:no:${tag}` },
              ],
              ...existingRows,
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Tap Confirm Promote to publish ${tag} to public channel.`,
        });
        return;
      }

      if (action === "no") {
        await tgApi(env, "editMessageReplyMarkup", {
          ...markupBase,
          reply_markup: {
            inline_keyboard: [
              [{ text: "Promote to Public", callback_data: `promote:ask:${tag}` }],
              ...existingRows,
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Cancelled." });
        return;
      }

      if (action === "go" || action === "run") {
        const dispatched = await dispatchWorkflow(env, {
          workflow: "promote-release.yml",
          label: `Promote Release ${tag}`,
          inputs: { tag, send_public: "true", dry_run: "false", force: "false" },
        });
        if (dispatched.ok) {
          await tgApi(env, "editMessageReplyMarkup", {
            ...markupBase,
            reply_markup: { inline_keyboard: existingRows },
          });
          await tgApi(env, "sendMessage", {
            chat_id: msg.chat.id,
            ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
            text: `Promotion started: Promote Release ${tag}\nWorkflow: promote-release.yml`,
            disable_web_page_preview: true,
            reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
          });
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Promoting ${tag}...` });
        } else {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed to dispatch promote: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
        }
        return;
      }
    }

    if (data.startsWith("compat:lkm:")) {
      const parts = data.split(":");
      const branch = String(parts[2] || "").trim().toLowerCase();
      const sha = String(parts[3] || "").trim();
      if (!LKM_BRANCHES.includes(branch) || (sha && !/^[0-9a-fA-F]{7,40}$/.test(sha))) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: "Invalid LKM branch or commit SHA.",
          show_alert: true,
        });
        return;
      }
      const dispatched = await dispatchWorkflow(env, {
        workflow: "build-aospa-lkm.yml",
        label: `AOSPA LKM (${branch}${sha ? ` @ ${sha}` : ""})`,
        inputs: {
          source_branch: branch,
          ksu_variant: "KernelSU-Official",
          include_nomount: "true",
          ...(sha ? { kernel_ref: sha } : {}),
        },
      });
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: dispatched.ok
          ? `AOSPA LKM build started for ${branch} @ ${sha}\nWorkflow: build-aospa-lkm.yml`
          : `Failed to dispatch build-aospa-lkm.yml: ${dispatched.error}`,
        reply_markup: {
          inline_keyboard: [
            ...(dispatched.ok ? [[{ text: "Open Actions", url: dispatched.actionsUrl }]] : []),
            [{ text: "Menu", callback_data: "menu:root" }],
          ],
        },
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    if (data.startsWith("fix:") || data.startsWith("lkm:go:")) {
      const stripAndNotify = async (prefix, text, actionsUrl, toastText) => {
        const remainingRows = Array.isArray(msg.reply_markup?.inline_keyboard)
          ? msg.reply_markup.inline_keyboard.filter(
              (row) => Array.isArray(row) && !row.some((btn) => String(btn?.callback_data || "").startsWith(prefix)),
            )
          : [];
        await tgApi(env, "editMessageReplyMarkup", {
          chat_id: msg.chat.id,
          message_id: msg.message_id,
          reply_markup: { inline_keyboard: remainingRows },
        });
        await tgApi(env, "sendMessage", {
          chat_id: msg.chat.id,
          ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
          text,
          disable_web_page_preview: true,
          reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: actionsUrl }]] },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: toastText });
      };

      if (data.startsWith("fix:")) {
        const parts = data.split(":");
        const code = String(parts[1] || "").trim();
        const runId = String(parts[2] || "").trim();
        const fixSpecs = {
          thin: { label: "Retry with ThinLTO", overrides: { override_lto: "thin" } },
          sus_s: { label: "Retry with SUSFS=stable", overrides: { override_susfs: "stable" } },
          sus_0: { label: "Retry without SUSFS", overrides: { override_susfs: "none" } },
          nm_0: { label: "Retry without NoMount", overrides: { override_nomount: "none" } },
          same: { label: "Retry Failed Jobs", overrides: {} },
        };
        const spec = Object.prototype.hasOwnProperty.call(fixSpecs, code) ? fixSpecs[code] : null;
        if (!spec || !/^\d+$/.test(runId)) {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid recovery action or run ID.", show_alert: true });
          return;
        }
        const repo = repoFromEnv(env);
        let ok = false;
        let errMsg = "";
        let mode = "reproduce.yml";
        let actionsUrl = `https://github.com/${repo}/actions/runs/${encodeURIComponent(runId)}`;
        if (code === "same") {
          try {
            const rerunRes = await ghFetch(
              env,
              `/repos/${repo}/actions/runs/${encodeURIComponent(runId)}/rerun-failed-jobs`,
              { method: "POST" },
            );
            if (rerunRes.ok || rerunRes.status === 201) {
              ok = true;
              mode = "rerun-failed-jobs";
            }
          } catch {
            // Fall back to reproduce.yml below.
          }
        }
        if (!ok) {
          const dispatched = await dispatchWorkflow(env, {
            workflow: "reproduce.yml",
            label: `${spec.label} (#${runId})`,
            inputs: { run_id: runId, ...spec.overrides },
          });
          ok = dispatched.ok;
          errMsg = dispatched.error || "";
          if (dispatched.actionsUrl) actionsUrl = dispatched.actionsUrl;
        }
        if (ok) {
          await stripAndNotify("fix:", `Recovery started: ${spec.label} (run #${runId})\nMode: ${mode}`, actionsUrl, `${spec.label}...`);
        } else {
          await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Recovery failed: ${String(errMsg || "unknown").slice(0, 140)}`, show_alert: true });
        }
        return;
      }

      const parts = data.split(":");
      const branch = String(parts[2] || "").trim().toLowerCase();
      const triple = String(parts[3] || "").trim().toLowerCase();
      const validTriple = triple === "latest" || /^[0-9a-f]{7,12}-m[0-9a-f]{6,12}-d[0-9a-f]{6,12}$/.test(triple);
      if (!LKM_BRANCHES.includes(branch) || !validTriple) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid AOSPA LKM branch or triple.", show_alert: true });
        return;
      }
      const dispatched = await dispatchWorkflow(env, {
        workflow: "build-aospa-lkm.yml",
        label: `AOSPA LKM (${branch} @ ${triple})`,
        inputs: {
          source_branch: branch,
          ksu_variant: "All",
          include_nomount: "true",
          kernel_ref: triple === "latest" ? "" : triple,
          draft_release: "true",
        },
      });
      if (dispatched.ok) {
        await stripAndNotify("lkm:go:", `AOSPA LKM All build started (${branch} @ ${triple})\nWorkflow: build-aospa-lkm.yml`, dispatched.actionsUrl, `Dispatched LKM (${branch})...`);
      } else {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Failed to dispatch LKM: ${String(dispatched.error || "unknown").slice(0, 140)}`, show_alert: true });
      }
      return;
    }

    if (data === "presets:list") {
      const view = renderPresetsMenu();
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    if (data.startsWith("preset:ask:")) {
      const pid = data.slice("preset:ask:".length);
      const view = renderPresetConfirm(pid);
      if (!view) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unknown preset" });
        return;
      }
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    if (data.startsWith("preset:go:")) {
      const pid = data.slice("preset:go:".length);
      const preset = getBuildPreset(pid);
      if (!preset) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unknown preset" });
        return;
      }
      const dispatched = await dispatchWorkflow(env, {
        workflow: preset.workflow,
        label: preset.label,
        inputs: preset.inputs,
      });
      if (dispatched.ok) {
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: [
            `Build started: ${preset.label}`,
            `Workflow: ${preset.workflow}`,
            `Profile: ${preset.summary}`,
          ].join("\n"),
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Open Actions", url: dispatched.actionsUrl },
                { text: "Status", callback_data: "status:refresh" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Workflow dispatched" });
      } else {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Failed: ${dispatched.error}`.slice(0, 190),
          show_alert: true,
        });
      }
      return;
    }

    if (data === "ops:list") {
      const view = renderOpsMenu();
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    if (data.startsWith("ops:ask:")) {
      const opId = data.slice("ops:ask:".length);
      const view = renderOpsConfirm(opId);
      if (!view) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unknown operation" });
        return;
      }
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    if (data.startsWith("ops:go:")) {
      const opId = data.slice("ops:go:".length);
      const op = getOpsAction(opId);
      if (!op) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Unknown operation" });
        return;
      }
      const dispatched = await dispatchWorkflow(env, {
        workflow: op.workflow,
        label: op.label,
        inputs: op.inputs,
      });
      if (dispatched.ok) {
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: [
            `Operation started: ${op.label}`,
            `Workflow: ${op.workflow}`,
            `Action: ${op.summary}`,
          ].join("\n"),
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Open Actions", url: dispatched.actionsUrl },
                { text: "Health", callback_data: "health:refresh" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Operation dispatched" });
      } else {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Failed: ${dispatched.error}`.slice(0, 190),
          show_alert: true,
        });
      }
      return;
    }

    if (data === "health:refresh") {
      const view = await renderHealthMessage(env);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
      return;
    }

    if (data.startsWith("logs:")) {
      const runId = data.slice("logs:".length);
      if (!/^\d+$/.test(runId)) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid run ID" });
        return;
      }
      const view = await renderLogsMessage(env, runId);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Loaded logs" });
      return;
    }

    if (data === "status:refresh") {
      const view = await renderStatusMessage(env);
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
      return;
    }

    if (data === "latest:refresh" || data.startsWith("latest:r:")) {
      const filterQ = data.startsWith("latest:r:") ? data.slice("latest:r:".length) : "";
      const view = await renderLatestMessage(env, filterQ);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
      return;
    }

    if (data === "queue:refresh") {
      const view = await renderQueueMessage(env);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Queue updated" });
      return;
    }

    if (data.startsWith("queue:cancel:")) {
      const runId = data.slice("queue:cancel:".length);
      if (!/^\d+$/.test(runId)) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid run ID", show_alert: true });
        return;
      }
      const res = await cancelWorkflowRun(env, runId);
      const view = await renderQueueMessage(env);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: res.ok ? `Cancel requested for #${runId}` : `Failed: ${res.error}`,
        show_alert: !res.ok,
      });
      return;
    }

    if (data === "queue:dedup") {
      const repo = repoFromEnv(env);
      const runsRes = await ghFetch(env, `/repos/${repo}/actions/runs?per_page=30`);
      if (!runsRes.ok) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Failed to fetch runs (HTTP ${runsRes.status})`,
          show_alert: true,
        });
        return;
      }
      const payload = await runsRes.json().catch(() => ({}));
      const runs = Array.isArray(payload.workflow_runs) ? payload.workflow_runs : [];
      const stale = findStaleDuplicateRuns(runs);
      let cancelled = 0;
      for (const r of stale) {
        const res = await cancelWorkflowRun(env, r.id);
        if (res.ok) cancelled += 1;
      }
      const view = await renderQueueMessage(env);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: stale.length === 0 ? "No stale duplicates found" : `Cancelled ${cancelled}/${stale.length} stale duplicate(s)`,
      });
      return;
    }

    if (data.startsWith("rb:list:")) {
      const filterQ = data.slice("rb:list:".length);
      const view = await renderRollbackMessage(env, filterQ);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
      return;
    }

    if (data.startsWith("rb:ask:")) {
      const tag = data.slice("rb:ask:".length);
      const view = renderRollbackConfirm(tag, repoFromEnv(env));
      if (!view) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: "Invalid or protected release tag.",
          show_alert: true,
        });
        return;
      }
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        parse_mode: view.parse_mode,
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    if (data.startsWith("rb:repost:") || data.startsWith("rb:rebuild:")) {
      const isRepost = data.startsWith("rb:repost:");
      const tag = data.slice(isRepost ? "rb:repost:".length : "rb:rebuild:".length);
      if (!isValidRollbackTag(tag)) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: "Invalid or protected release tag.",
          show_alert: true,
        });
        return;
      }
      const dispatchSpec = isRepost
        ? {
            workflow: "promote-release.yml",
            label: `Rollback Re-Post (${tag})`,
            inputs: { tag, send_public: "true", dry_run: "false", force: "true" },
          }
        : {
            workflow: "reproduce.yml",
            label: `Rollback Pinned Rebuild (${tag})`,
            inputs: { release_tag: tag, dry_run: "false" },
          };
      const dispatched = await dispatchWorkflow(env, dispatchSpec);
      if (dispatched.ok) {
        await tgApi(env, "sendMessage", {
          chat_id: msg.chat.id,
          ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
          text: `Rollback started: ${dispatchSpec.label}\nWorkflow: ${dispatchSpec.workflow}`,
          disable_web_page_preview: true,
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Open Actions", url: dispatched.actionsUrl },
                { text: "Queue", callback_data: "queue:refresh" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Dispatched ${dispatchSpec.workflow}` });
      } else {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
          show_alert: true,
        });
      }
      return;
    }

    if (data.startsWith("rel:f:")) {
      const filterQ = data.slice("rel:f:".length);
      const view = await renderReleasesMessage(env, filterQ);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
      return;
    }

    if (data.startsWith("diff:f:")) {
      const filterQ = data.slice("diff:f:".length);
      const view = await renderDiffMessage(env, filterQ);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
      return;
    }

    if (data.startsWith("stats:f:")) {
      const filterQ = data.slice("stats:f:".length);
      const view = await renderStatsMessage(env, filterQ);
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Updated" });
      return;
    }

    if (data.startsWith("rel:ask:")) {
      const relId = data.slice("rel:ask:".length);
      if (!/^\d+$/.test(relId)) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid release ID" });
        return;
      }
      const view = await renderReleaseRebuildConfirm(env, relId);
      if (view.error) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: view.error.slice(0, 190),
          show_alert: true,
        });
        return;
      }
      await tgApi(env, "editMessageText", {
        ...editBase,
        text: view.text,
        reply_markup: view.reply_markup,
      });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
      return;
    }

    if (data.startsWith("rel:go:")) {
      const relId = data.slice("rel:go:".length);
      if (!/^\d+$/.test(relId)) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid release ID" });
        return;
      }
      const repo = repoFromEnv(env);
      const relRes = await fetchGitHubPublicFallback(env, `/repos/${repo}/releases/${encodeURIComponent(relId)}`);
      if (!relRes.ok) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Failed to load release #${relId} (HTTP ${relRes.status})`.slice(0, 190),
          show_alert: true,
        });
        return;
      }
      const rel = await relRes.json();
      const parsed = parseRebuildCommand(String(rel.tag_name || "").trim());
      if (!parsed || parsed.error) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: (parsed && parsed.error ? parsed.error : "Invalid release tag").slice(0, 190),
          show_alert: true,
        });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      if (dispatched.ok) {
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: [
            `Rebuild started: ${parsed.inputs.release_tag}`,
            `Workflow: reproduce.yml`,
          ].join("\n"),
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Open Actions", url: dispatched.actionsUrl },
                { text: "Status", callback_data: "status:refresh" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Rebuild dispatched" });
      } else {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Failed: ${dispatched.error}`.slice(0, 190),
          show_alert: true,
        });
      }
      return;
    }

    if (data.startsWith("cancel:")) {
      const runId = data.slice("cancel:".length);
      if (!/^\d+$/.test(runId)) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid run ID" });
        return;
      }
      const res = await cancelWorkflowRun(env, runId);
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: res.ok ? "Cancel requested" : `Failed: ${res.error}`,
        show_alert: !res.ok,
      });
      const view = await renderStatusMessage(env);
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      return;
    }

    if (data.startsWith("draft:")) {
      const repo = repoFromEnv(env);
      if (data === "draft:list") {
        const view = await renderDraftsMessage(env);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      const parts = data.split(":");
      const act = String(parts[1] || "").trim();
      const relId = String(parts[2] || "").trim();
      if (!/^\d+$/.test(relId) || !["pask", "pgo", "dask", "dgo", "vgo"].includes(act)) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Invalid draft action or release ID.", show_alert: true });
        return;
      }

      if (act === "vgo") {
        const res = await applyReleaseVerification(env, { relId, clear: false, device: "", note: "" });
        if (!res.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: String(res.error || "Verification failed").slice(0, 190),
            show_alert: true,
          });
          return;
        }
        const view = await renderDraftsMessage(env);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          reply_markup: view.reply_markup,
        });
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Marked ${res.rel.tag_name || relId} as Tested on device.`,
        });
        return;
      }

      const found = await findReleaseByTagOrId(env, { relId });
      if (!found.ok) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: String(found.error || "Release not found").slice(0, 190),
          show_alert: true,
        });
        return;
      }
      const rel = found.rel;
      const tag = String(rel.tag_name || "").trim();
      if (!tag || !/^[A-Za-z0-9._-]+$/.test(tag) || isProtectedInternalTag(tag)) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: "Invalid or protected release tag.",
          show_alert: true,
        });
        return;
      }

      if (act === "pask") {
        const verified = parseVerifiedStamp(rel.body);
        const warnLine = verified
          ? `Device Verified (${escapeHtml(verified.date || "yes")}): <code>${escapeHtml(verified.device || "marble")}</code>`
          : "Warning: Not marked Verified on device yet (use /verify &lt;tag&gt; or tap Verify first if desired).";
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: [
            `<b>Confirm Promote Release</b>`,
            `Tag: <code>${escapeHtml(tag)}</code>`,
            warnLine,
            "",
            "This publishes the release to stable and uploads its ZIP to the public Telegram channel.",
          ].join("\n"),
          parse_mode: "HTML",
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Confirm Promote", callback_data: `draft:pgo:${rel.id}` },
                { text: "Back", callback_data: "draft:list" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (act === "pgo") {
        const dispatched = await dispatchWorkflow(env, {
          workflow: "promote-release.yml",
          label: `Promote Release ${tag}`,
          inputs: { tag, send_public: "true", dry_run: "false", force: "false" },
        });
        if (!dispatched.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
          return;
        }
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: `Promotion started: <code>${escapeHtml(tag)}</code>\nWorkflow: promote-release.yml`,
          parse_mode: "HTML",
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Open Actions", url: dispatched.actionsUrl },
                { text: "Back to Drafts", callback_data: "draft:list" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Promoting ${tag}...` });
        return;
      }

      if (rel.draft !== true) {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Refused: '${tag}' is not a draft release (already published).`,
          show_alert: true,
        });
        return;
      }

      if (act === "dask") {
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: [
            `<b>Confirm Delete Draft</b>`,
            `Tag: <code>${escapeHtml(tag)}</code>`,
            `Title: ${escapeHtml(rel.name || tag)}`,
            "",
            "This permanently removes the untested draft release from GitHub.",
          ].join("\n"),
          parse_mode: "HTML",
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Confirm Delete Draft", callback_data: `draft:dgo:${rel.id}` },
                { text: "Cancel", callback_data: "draft:list" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }

      if (act === "dgo") {
        const delRes = await ghFetch(env, `/repos/${repo}/releases/${encodeURIComponent(rel.id)}`, {
          method: "DELETE",
        });
        if (!delRes.ok && delRes.status !== 204) {
          const hint =
            delRes.status === 403 || delRes.status === 401
              ? " Ensure GH_TOKEN has Contents: Read & write."
              : "";
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Delete failed (HTTP ${delRes.status}).${hint}`.slice(0, 190),
            show_alert: true,
          });
          return;
        }
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Deleted draft ${tag}` });
        const view = await renderDraftsMessage(env);
        const refreshedText = view.parse_mode === "HTML" ? view.text : escapeHtml(view.text);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: `Deleted draft <code>${escapeHtml(tag)}</code>.\n\n${refreshedText}`,
          parse_mode: "HTML",
          reply_markup: view.reply_markup,
        });
        return;
      }
    }

    if (data.startsWith("cl:")) {
      if (data === "cl:menu") {
        const view = renderChangelogPicker();
        await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }
      if (data.startsWith("cl:v:")) {
        const targetKey = data.slice("cl:v:".length).trim();
        const view = await renderChangelogMessage(env, targetKey);
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: view.text,
          ...(view.parse_mode ? { parse_mode: view.parse_mode } : {}),
          ...(view.reply_markup ? { reply_markup: view.reply_markup } : {}),
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
        return;
      }
      if (data.startsWith("cl:pf:")) {
        const srcKey = data.slice("cl:pf:".length).trim().toLowerCase();
        if (!PREFLIGHT_ALLOWED_SOURCES.has(srcKey)) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Pre-flight is not supported for '${srcKey}'.`,
            show_alert: true,
          });
          return;
        }
        const dispatched = await dispatchWorkflow(env, {
          workflow: "preflight.yml",
          label: `Pre-Flight Guard (${srcKey})`,
          inputs: {
            device: "marble",
            kernel_source: srcKey,
            source_ref: "",
            susfs: "latest",
            extra_kconfig: "",
            notify_telegram: "true",
          },
        });
        if (!dispatched.ok) {
          await tgApi(env, "answerCallbackQuery", {
            callback_query_id: cb.id,
            text: `Failed: ${String(dispatched.error || "unknown").slice(0, 140)}`,
            show_alert: true,
          });
          return;
        }
        await tgApi(env, "sendMessage", {
          chat_id: msg.chat.id,
          ...(msg.message_thread_id ? { message_thread_id: msg.message_thread_id } : {}),
          text: `Pre-Flight Guard started (${srcKey}).\nWorkflow: preflight.yml`,
          disable_web_page_preview: true,
          reply_markup: { inline_keyboard: [[{ text: "Open Actions", url: dispatched.actionsUrl }]] },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: `Pre-Flight started (${srcKey})` });
        return;
      }
    }

    const decoded = decodeState(data);
    if (!decoded) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Menu expired, run /build again." });
      return;
    }

    if (decoded.action === "go") {
      const payload = buildWorkflowPayload(decoded.state);
      const dispatched = await dispatchWorkflow(env, payload);
      if (dispatched.ok) {
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: [
            `Build started: ${payload.label}`,
            `Workflow: ${payload.workflow}`,
          ].join("\n"),
          reply_markup: {
            inline_keyboard: [
              [
                { text: "Open Actions", url: dispatched.actionsUrl },
                { text: "Status", callback_data: "status:refresh" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Workflow dispatched" });
      } else {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Failed: ${dispatched.error}`.slice(0, 190),
          show_alert: true,
        });
      }
      return;
    }

    const updated = decoded.action ? applyStateAction(decoded.state, decoded.action) : decoded.state;
    if (decoded.state.kind === "l" && decoded.action === "nm" && LKM_VARIANTS[decoded.state.vr] === "NoMount-only") {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: "NoMount-only requires NoMount enabled.",
        show_alert: false,
      });
      return;
    }
    if (decoded.action && decoded.action.startsWith("m") && updated.m === decoded.state.m) {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: "At least 1 manager must stay enabled.",
        show_alert: false,
      });
      return;
    }
    const view = renderMenu(updated);
    await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
    await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id });
  } catch (err) {
    await tgApi(env, "answerCallbackQuery", {
      callback_query_id: cb.id,
      text: `Error: ${sanitizeError(err, env)}`.slice(0, 190),
      show_alert: true,
    });
  }
}

async function notifyAdminCronAlert(env, text) {
  const token = String((env && env.TELEGRAM_BOT_TOKEN) || "").trim();
  const adminIds = getAllowedUserIds(env);
  if (!token || adminIds.length === 0 || !String(text || "").trim()) return;
  for (const chatId of adminIds) {
    try {
      await tgApi(env, "sendMessage", {
        chat_id: chatId,
        text: stripNewsEmojis(text),
        disable_web_page_preview: true,
      });
    } catch {
      // ignore alert delivery failure inside cron
    }
  }
}

export async function handleScheduledCron(event, env, nowMs = Date.now()) {
  if (!env || !String(env.GH_TOKEN || "").trim()) {
    return { ok: false, skipped: true, reason: "missing GH_TOKEN" };
  }
  if (String(env.NEWS_CRON_ENABLED || "").trim().toLowerCase() === "false") {
    return { ok: true, skipped: true, reason: "NEWS_CRON_ENABLED=false" };
  }

  const repo = repoFromEnv(env);
  let tokenExpiry = null;
  try {
    const runsRes = await ghFetch(
      env,
      `/repos/${repo}/actions/workflows/news-feed.yml/runs?per_page=3`
    );
    const expHdr = runsRes.headers && runsRes.headers.get("github-authentication-token-expiration");
    tokenExpiry = parseTokenExpiryHeader(expHdr, nowMs);
    if (runsRes.ok) {
      const data = await runsRes.json();
      const runs = Array.isArray(data && data.workflow_runs) ? data.workflow_runs : [];
      const activeStates = new Set(["queued", "in_progress", "waiting", "pending", "requested"]);
      if (runs.some((r) => r && activeStates.has(String(r.status || "").toLowerCase()))) {
        return { ok: true, skipped: true, reason: "run already active" };
      }
      const latestSuccess = runs.find(
        (r) =>
          r &&
          String(r.status || "").toLowerCase() === "completed" &&
          String(r.conclusion || "").toLowerCase() === "success"
      );
      if (latestSuccess) {
        const ts = Date.parse(String(latestSuccess.created_at || latestSuccess.updated_at || ""));
        if (Number.isFinite(ts) && nowMs >= ts && nowMs - ts < 15 * 60 * 1000) {
          return { ok: true, skipped: true, reason: "recent run within 15m" };
        }
      }
    }
  } catch {
    // Fail open if run-history pre-check fails transiently.
  }

  if (tokenExpiry && (tokenExpiry.status === "expiring" || tokenExpiry.status === "expired") && new Date(nowMs).getUTCHours() === 2) {
    await notifyAdminCronAlert(
      env,
      `Token Expiry Alert (${repo})\nGH_TOKEN ${tokenExpiry.status.toUpperCase()}: ${tokenExpiry.daysLeft < 0 ? "already expired" : `${tokenExpiry.daysLeft} day(s) remaining`} (expires ${tokenExpiry.isoDate} UTC).`
    );
  }

  const dispatched = await dispatchWorkflow(env, {
    workflow: "news-feed.yml",
    inputs: {
      action: "poll",
      feed_id: "",
      dry_run: "false",
      force_post: "false",
      seed_only: "false",
      scheduled_trigger: "true",
    },
  });
  if (!dispatched.ok) {
    console.error("Scheduled cron dispatch failed:", dispatched.error || "unknown error");
    await notifyAdminCronAlert(env, `Worker Cron dispatch failed for news-feed.yml (${repo}): ${dispatched.error || "unknown"}`);
  }
  return {
    ok: dispatched.ok,
    skipped: false,
    cron: String((event && event.cron) || ""),
    ...(tokenExpiry ? { tokenExpiry } : {}),
    ...(dispatched.ok ? { actionsUrl: dispatched.actionsUrl } : { error: dispatched.error }),
  };
}

export default {
  async fetch(request, env) {
    if (request.method === "GET") {
      return new Response("kernel-builder telegram bot ok", { status: 200 });
    }
    if (request.method !== "POST") {
      return new Response("Method Not Allowed", { status: 405 });
    }
    if (!verifyWebhookSecret(request, env)) {
      return new Response("Unauthorized", { status: 401 });
    }

    let update;
    try {
      update = await request.json();
    } catch {
      return new Response("Bad Request", { status: 400 });
    }

    try {
      if (update && update.message) {
        await handleMessage(update.message, env);
      } else if (update && update.callback_query) {
        await handleCallback(update.callback_query, env);
      }
    } catch (err) {
      console.error("Worker error:", err && err.message ? err.message : String(err));
    }

    return new Response("ok", { status: 200 });
  },

  async scheduled(event, env, ctx) {
    const task = handleScheduledCron(event, env).catch((err) => {
      console.error("Scheduled cron error:", err && err.message ? err.message : String(err));
    });
    if (ctx && typeof ctx.waitUntil === "function") {
      ctx.waitUntil(task);
    } else {
      await task;
    }
  },
};
