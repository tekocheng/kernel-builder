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
 *   GH_TOKEN                - GitHub Fine-Grained PAT with Actions: Read & write (Secret)
 * Optional Variables:
 *   GH_REPO                 - "owner/repo" (default: "tekocheng/kernel-builder")
 *   GH_REF                  - Branch to dispatch on (default: "main")
 */

const DEFAULT_REPO = "tekocheng/kernel-builder";
const DEFAULT_REF = "main";
const USER_AGENT = "kernel-builder-tg-worker";

export const AOSP_SOURCES = [
  "evolutionx",
  "pixelos",
  "lineage",
  "crdroid",
  "infinityx",
  "shinkai",
  "lunaris",
];

export const MANAGERS = [
  { bit: 1, key: "kernelsu", input: "build_kernelsu", label: "KSU" },
  { bit: 2, key: "kernelsu-next", input: "build_kernelsu_next", label: "KSU-Next" },
  { bit: 4, key: "sukisu-nova", input: "build_sukisu_nova", label: "SukiSU" },
  { bit: 8, key: "bakasu", input: "build_bakasu", label: "BakaSU" },
];

export const KCONFIG_PRESETS = [
  { bit: 1, key: "bbr", label: "bbr" },
  { bit: 2, key: "ntsync", label: "ntsync" },
  { bit: 4, key: "mglru", label: "mglru" },
  { bit: 8, key: "ntfs3", label: "ntfs3" },
];

export const TOOLCHAINS_PZQQT = [
  "llvm-slim-23.1.7",
  "alchemist-llvm-23",
  "android-r510928",
  "android-r596125",
  "android-r614150",
  "llvm-23.1.7",
];

export const TOOLCHAINS_STANDARD = ["auto", ...TOOLCHAINS_PZQQT];

const BUILD_WORKFLOW_NAMES = new Set([
  "Build Kernel AOSPA",
  "Build Kernel AOSP",
  "Build Kernel Custom",
  "Build Kernel Bouquet / Melt",
  "Smart Auto-Build",
  "Fast Dry-Run (Patch & Config Check)",
  "Reproduce Build",
  "Auto-Retry Watcher",
]);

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
  if (!expected) return true;
  const provided = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
  return timingSafeEqual(provided, expected);
}

export function isAllowedUser(userId, env) {
  const raw = String(env.ALLOWED_USER_IDS || "").trim();
  if (!raw || userId === undefined || userId === null) return false;
  const target = String(userId).trim();
  if (!/^\d+$/.test(target)) return false;
  const allowed = raw
    .split(/[\s,;]+/)
    .map((s) => s.trim())
    .filter((s) => /^\d+$/.test(s));
  return allowed.includes(target);
}

function defaultState(kind) {
  if (kind === "p") {
    return { kind: "p", m: 1, s: "l", nm: "n", d: 0, l: "t", sc: "i", h: 1, dr: 0, k: 0 };
  }
  if (kind === "a") {
    return { kind: "a", src: 0, m: 1, s: "l", nm: "n", d: 0, l: "t", sc: "m", h: 1, dr: 0, k: 0 };
  }
  return { kind: "z", v: "m", s: "l", h: 1, dr: 0, k: 0 };
}

export function encodeState(st, action = "") {
  let base;
  if (st.kind === "p") {
    base = `p:${st.m}:${st.s}${st.nm}${st.d}${st.l}${st.sc}${st.h}${st.dr}:${st.k}`;
  } else if (st.kind === "a") {
    base = `a:${st.src}:${st.m}:${st.s}${st.nm}${st.d}${st.l}${st.sc}${st.h}${st.dr}:${st.k}`;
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
    if (!Number.isInteger(m) || m < 1 || m > 15 || f.length !== 7) return null;
    if (!Number.isInteger(k) || k < 0 || k > 15) return null;
    const [s, nm, d, l, sc, h, dr] = f;
    if (!SUSFS_CODES[s] || !NOMOUNT_CODES[nm] || !LTO_CODES[l] || !SCOPE_CODES[sc]) return null;
    return {
      state: { kind: "p", m, s, nm, d: d === "1" ? 1 : 0, l, sc, h: h === "0" ? 0 : 1, dr: dr === "1" ? 1 : 0, k },
      action: parts[4] || "",
    };
  }
  if (kind === "a" && parts.length >= 5) {
    const src = Number.parseInt(parts[1], 10);
    const m = Number.parseInt(parts[2], 10);
    const f = parts[3];
    const k = Number.parseInt(parts[4], 10);
    if (!Number.isInteger(src) || src < 0 || src >= AOSP_SOURCES.length) return null;
    if (!Number.isInteger(m) || m < 1 || m > 15 || f.length !== 7) return null;
    if (!Number.isInteger(k) || k < 0 || k > 15) return null;
    const [s, nm, d, l, sc, h, dr] = f;
    if (!SUSFS_CODES[s] || !NOMOUNT_CODES[nm] || !LTO_CODES[l] || !SCOPE_CODES[sc]) return null;
    return {
      state: { kind: "a", src, m, s, nm, d: d === "1" ? 1 : 0, l, sc, h: h === "0" ? 0 : 1, dr: dr === "1" ? 1 : 0, k },
      action: parts[5] || "",
    };
  }
  if (kind === "z" && parts.length >= 3) {
    const f = parts[1];
    const k = Number.parseInt(parts[2], 10);
    if (f.length !== 4 || !Number.isInteger(k) || k < 0 || k > 15) return null;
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
  if (action.startsWith("m")) {
    const bit = Number.parseInt(action.slice(1), 10);
    if ([1, 2, 4, 8].includes(bit)) {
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

  if (st.kind === "p") {
    const inputs = {
      device: overrides.device || "marble",
      build_kernelsu: (st.m & 1) ? "true" : "false",
      build_kernelsu_next: (st.m & 2) ? "true" : "false",
      build_sukisu_nova: (st.m & 4) ? "true" : "false",
      build_bakasu: (st.m & 8) ? "true" : "false",
      susfs: SUSFS_CODES[st.s],
      nomount: NOMOUNT_CODES[st.nm],
      droidspaces: st.d ? "true" : "false",
      extra_kconfig: extraKconfig,
      lto: LTO_CODES[st.l],
      uname_hash: st.h ? "true" : "false",
      build_scope: SCOPE_CODES[st.sc],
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
      build_kernelsu: (st.m & 1) ? "true" : "false",
      build_kernelsu_next: (st.m & 2) ? "true" : "false",
      build_sukisu_nova: (st.m & 4) ? "true" : "false",
      build_bakasu: (st.m & 8) ? "true" : "false",
      susfs: SUSFS_CODES[st.s],
      nomount: NOMOUNT_CODES[st.nm],
      droidspaces: st.d ? "true" : "false",
      extra_kconfig: extraKconfig,
      lto: LTO_CODES[st.l],
      uname_hash: st.h ? "true" : "false",
      build_scope: SCOPE_CODES[st.sc],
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
      "⚙️ Kernel Builder Control",
      "",
      "Pilih workflow yang mau di-build:",
    ].join("\n"),
    reply_markup: {
      inline_keyboard: [
        [
          { text: "🟣 Build Kernel AOSPA", callback_data: encodeState(defaultState("p")) },
          { text: "🔵 Build Kernel AOSP", callback_data: encodeState(defaultState("a")) },
        ],
        [
          { text: "🔥 Melt (HyperOS)", callback_data: encodeState({ ...defaultState("z"), v: "m" }) },
          { text: "💐 Bouquet (AOSP)", callback_data: encodeState({ ...defaultState("z"), v: "b" }) },
        ],
        [{ text: "📊 Cek Status Workflow", callback_data: "status:refresh" }],
      ],
    },
  };
}

export function renderMenu(st) {
  const kcText = extraKconfigFromMask(st.k) || "none";
  const kcRow = KCONFIG_PRESETS.map((p) => ({
    text: `${(st.k & p.bit) ? "✅" : "⬜"} ${p.label}`,
    callback_data: encodeState(st, `k${p.bit}`),
  }));

  if (st.kind === "z") {
    const variant = PZQQT_VARIANTS[st.v];
    const text = [
      `🔥 Build Kernel Bouquet / Melt`,
      `Variant: ${variant} · LTO: thin`,
      `SUSFS: ${SUSFS_CODES[st.s]} · Hash: ${st.h ? "ON" : "OFF"} · Draft: ${st.dr ? "ON" : "OFF"}`,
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
            { text: "⬅️ Menu", callback_data: "menu:root" },
            { text: "🚀 Start Build", callback_data: encodeState(st, "go") },
          ],
        ],
      },
    };
  }

  const mgrRow = MANAGERS.map((m) => ({
    text: `${(st.m & m.bit) ? "✅" : "⬜"} ${m.label}`,
    callback_data: encodeState(st, `m${m.bit}`),
  }));

  const isAosp = st.kind === "a";
  const title = isAosp
    ? `🔵 Build Kernel AOSP (${AOSP_SOURCES[st.src]})`
    : "🟣 Build Kernel AOSPA (aospa-shadedark)";

  const text = [
    title,
    `Managers: ${managersFromMask(st.m).join(", ")}`,
    `Scope: ${SCOPE_CODES[st.sc]} · LTO: ${LTO_CODES[st.l]}`,
    `SUSFS: ${SUSFS_CODES[st.s]} · NoMount: ${NOMOUNT_CODES[st.nm]} · Droidspaces: ${st.d ? "ON" : "OFF"}`,
    `Hash: ${st.h ? "ON" : "OFF"} · Draft: ${st.dr ? "ON" : "OFF"} · Kconfig: ${kcText}`,
  ].join("\n");

  const rows = [];
  if (isAosp) {
    rows.push([{ text: `ROM Source: ${AOSP_SOURCES[st.src]} ▸`, callback_data: encodeState(st, "src") }]);
  }
  rows.push(
    mgrRow,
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
      { text: `Draft: ${st.dr ? "ON" : "OFF"}`, callback_data: encodeState(st, "dr") },
    ],
    kcRow,
    [
      { text: "⬅️ Menu", callback_data: "menu:root" },
      { text: "🚀 Start Build", callback_data: encodeState(st, "go") },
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

  if (cmd === "aospa") {
    st = defaultState("p");
  } else if (cmd === "aosp") {
    st = defaultState("a");
    if (tokens.length > 0 && !tokens[0].includes("=")) {
      const idx = AOSP_SOURCES.indexOf(tokens[0].toLowerCase());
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
        return { error: "Melt/Bouquet selalu memakai KernelSU bawaan (tidak bisa pilih manager lain)." };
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
        return { error: "Melt/Bouquet tidak mendukung opsi 'droidspaces'." };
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
    const eq = raw.indexOf("=");
    if (eq === -1) {
      return { error: `Argumen tidak dikenal: '${raw}'` };
    }
    const key = raw.slice(0, eq).toLowerCase();
    const val = raw.slice(eq + 1);
    const valLow = val.toLowerCase();

    if (key === "source" && st.kind === "a") {
      const idx = AOSP_SOURCES.indexOf(valLow);
      if (idx === -1) return { error: `Source AOSP tidak valid: '${val}'. Pilihan: ${AOSP_SOURCES.join(", ")}` };
      st.src = idx;
    } else if (key === "susfs") {
      if (!revSusfs[valLow]) return { error: `susfs harus latest, stable, atau none` };
      st.s = revSusfs[valLow];
    } else if (key === "nomount") {
      if (st.kind === "z") return { error: "Melt/Bouquet tidak mendukung opsi 'nomount'." };
      if (!revNomount[valLow]) return { error: `nomount harus none, stable, atau dev` };
      st.nm = revNomount[valLow];
    } else if (key === "droidspaces") {
      if (st.kind === "z") return { error: "Melt/Bouquet tidak mendukung opsi 'droidspaces'." };
      st.d = valLow === "true" || valLow === "1" || valLow === "on" ? 1 : 0;
    } else if (key === "lto") {
      if (st.kind === "z") return { error: "Melt/Bouquet terkunci pada ThinLTO (tidak bisa ubah lto)." };
      if (!revLto[valLow]) return { error: `lto harus thin, full, atau none` };
      st.l = revLto[valLow];
    } else if (key === "scope") {
      if (st.kind === "z") return { error: "Melt/Bouquet tidak mendukung opsi 'scope'." };
      if (!revScope[valLow]) return { error: `scope harus image-only, full, atau image-menu` };
      st.sc = revScope[valLow];
    } else if (key === "hash" || key === "uname_hash") {
      st.h = valLow === "false" || valLow === "0" || valLow === "off" ? 0 : 1;
    } else if (key === "draft" || key === "draft_release") {
      st.dr = valLow === "true" || valLow === "1" || valLow === "on" ? 1 : 0;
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
      if (!allowedTc.includes(val)) {
        return { error: `Toolchain '${val}' tidak valid. Pilihan: ${allowedTc.join(", ")}` };
      }
      overrides.toolchain = val;
    } else {
      return { error: `Opsi tidak dikenal: '${key}'` };
    }
  }

  if (kconfigTokens.length > 0) {
    overrides.extra_kconfig = kconfigTokens.join(", ");
  }

  return buildWorkflowPayload(st, overrides);
}

export function repoFromEnv(env) {
  let raw = String(env.GH_REPO || DEFAULT_REPO).trim();
  if (!raw) return DEFAULT_REPO;
  raw = raw
    .replace(/^https?:\/\/github\.com\//i, "")
    .replace(/^\/+|\/+$/g, "")
    .replace(/\.git$/i, "");
  if (!/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(raw)) {
    throw new Error(`GH_REPO tidak valid ('${raw}'); gunakan format owner/repo.`);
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
  if (!token) throw new Error("GH_TOKEN belum diisi di Cloudflare Worker Secrets.");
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
  if (run.status === "queued" || run.status === "waiting" || run.status === "pending") return "⏳";
  if (run.status === "in_progress") return "🟡";
  if (run.conclusion === "success") return "✅";
  if (run.conclusion === "cancelled") return "⚠️";
  if (run.conclusion === "failure") return "❌";
  return "ℹ️";
}

async function renderStatusMessage(env) {
  const repo = repoFromEnv(env);
  const res = await ghFetch(env, `/repos/${repo}/actions/runs?per_page=25`);
  if (!res.ok) {
    return {
      text: `❌ Gagal mengambil status workflow (HTTP ${res.status}).`,
      reply_markup: {
        inline_keyboard: [[{ text: "🔄 Coba Lagi", callback_data: "status:refresh" }]],
      },
    };
  }
  const data = await res.json();
  const allRuns = Array.isArray(data.workflow_runs) ? data.workflow_runs : [];
  if (allRuns.length === 0) {
    return {
      text: "📊 Belum ada riwayat workflow run.",
      reply_markup: {
        inline_keyboard: [[{ text: "⬅️ Menu", callback_data: "menu:root" }]],
      },
    };
  }
  const isActive = (r) => r.status === "in_progress" || r.status === "queued" || r.status === "waiting" || r.status === "pending";
  const buildRuns = allRuns.filter((r) => isActive(r) || BUILD_WORKFLOW_NAMES.has(r.name));
  const runs = (buildRuns.length > 0 ? buildRuns : allRuns).slice(0, 6);
  const stamp = new Date().toISOString().slice(11, 19);
  const lines = [`📊 Status Build (${repo})`, ""];
  const cancelRow = [];
  for (const r of runs) {
    const state = r.status === "completed" ? r.conclusion || "done" : r.status;
    lines.push(`${statusIcon(r)} ${r.name} #${r.run_number} — ${state}`);
    if ((r.status === "in_progress" || r.status === "queued") && cancelRow.length < 3) {
      cancelRow.push({ text: `🛑 Cancel #${r.run_number}`, callback_data: `cancel:${r.id}` });
    }
  }
  lines.push("", `Updated ${stamp} UTC`);
  const keyboard = [];
  if (cancelRow.length > 0) keyboard.push(cancelRow);
  keyboard.push([
    { text: "🔄 Refresh", callback_data: "status:refresh" },
    { text: "📋 Buka Actions", url: `https://github.com/${repo}/actions` },
    { text: "⬅️ Menu", callback_data: "menu:root" },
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

async function tgApi(env, method, body) {
  const token = String(env.TELEGRAM_BOT_TOKEN || "").trim();
  if (!token) return null;
  const res = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json().catch(() => null);
}

function helpText() {
  return [
    "🤖 Kernel Builder Bot",
    "",
    "Perintah:",
    "• /build atau /menu — Buka menu tombol interaktif",
    "• /status — Cek workflow terbaru & tombol cancel",
    "• /cancel <run_id> — Batalkan workflow run tertentu",
    "",
    "Perintah cepat:",
    "• /aospa [ksu|ksu-next|sukisu|bakasu] [susfs=stable] [nomount=stable] [droidspaces] [lto=full] [scope=image-only] [kconfig=ntsync,mglru] [nohash] [draft]",
    "• /aosp <rom> [opsi sama seperti /aospa]",
    `  ROM: ${AOSP_SOURCES.join(", ")}`,
    "• /melt [susfs=stable] [kconfig=ntsync] [nohash] [draft]",
    "• /bouquet [susfs=stable] [kconfig=ntsync] [nohash] [draft]",
  ].join("\n");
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

    if (cmd === "status") {
      const view = await renderStatusMessage(env);
      await tgApi(env, "sendMessage", { ...replyBase, text: view.text, reply_markup: view.reply_markup });
      return;
    }

    if (cmd === "cancel") {
      if (!/^\d+$/.test(rest)) {
        await tgApi(env, "sendMessage", { ...replyBase, text: "Format: /cancel <run_id> (atau pakai /status lalu klik tombol Cancel)." });
        return;
      }
      const res = await cancelWorkflowRun(env, rest);
      await tgApi(env, "sendMessage", {
        ...replyBase,
        text: res.ok ? `⚠️ Permintaan cancel terkirim untuk run #${rest}.` : `❌ Gagal cancel run #${rest} (${res.error}).`,
      });
      return;
    }

    if (cmd === "aospa" || cmd === "aosp" || cmd === "melt" || cmd === "bouquet") {
      const parsed = parseQuickCommand(cmd, rest);
      if (!parsed || parsed.error) {
        await tgApi(env, "sendMessage", { ...replyBase, text: `❌ ${parsed ? parsed.error : "Perintah tidak valid."}` });
        return;
      }
      const dispatched = await dispatchWorkflow(env, parsed);
      if (dispatched.ok) {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `✅ Workflow dimulai: ${parsed.label}\nTunggu ~15 detik untuk notifikasi 🚀 Build started.`,
          reply_markup: {
            inline_keyboard: [[{ text: "📋 Buka Actions", url: dispatched.actionsUrl }]],
          },
        });
      } else {
        await tgApi(env, "sendMessage", {
          ...replyBase,
          text: `❌ Gagal menjalankan ${parsed.workflow}: ${dispatched.error}`,
        });
      }
    }
  } catch (err) {
    await tgApi(env, "sendMessage", { ...replyBase, text: `❌ Error: ${sanitizeError(err, env)}` });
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

    if (data === "status:refresh") {
      const view = await renderStatusMessage(env);
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Diperbarui" });
      return;
    }

    if (data.startsWith("cancel:")) {
      const runId = data.slice("cancel:".length);
      if (!/^\d+$/.test(runId)) {
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Run ID tidak valid" });
        return;
      }
      const res = await cancelWorkflowRun(env, runId);
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: res.ok ? "Cancel terkirim!" : `Gagal: ${res.error}`,
        show_alert: !res.ok,
      });
      const view = await renderStatusMessage(env);
      await tgApi(env, "editMessageText", { ...editBase, text: view.text, reply_markup: view.reply_markup });
      return;
    }

    const decoded = decodeState(data);
    if (!decoded) {
      await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "Menu kadaluarsa, ketik /build lagi." });
      return;
    }

    if (decoded.action === "go") {
      const payload = buildWorkflowPayload(decoded.state);
      const dispatched = await dispatchWorkflow(env, payload);
      if (dispatched.ok) {
        await tgApi(env, "editMessageText", {
          ...editBase,
          text: [
            `✅ Build dimulai: ${payload.label}`,
            `Workflow: ${payload.workflow}`,
            "Tunggu ~15 detik untuk notifikasi 🚀 Build started.",
          ].join("\n"),
          reply_markup: {
            inline_keyboard: [
              [
                { text: "📋 Buka Actions", url: dispatched.actionsUrl },
                { text: "📊 Status", callback_data: "status:refresh" },
              ],
            ],
          },
        });
        await tgApi(env, "answerCallbackQuery", { callback_query_id: cb.id, text: "🚀 Workflow dispatched!" });
      } else {
        await tgApi(env, "answerCallbackQuery", {
          callback_query_id: cb.id,
          text: `Gagal: ${dispatched.error}`.slice(0, 190),
          show_alert: true,
        });
      }
      return;
    }

    const updated = decoded.action ? applyStateAction(decoded.state, decoded.action) : decoded.state;
    if (decoded.action && decoded.action.startsWith("m") && updated.m === decoded.state.m) {
      await tgApi(env, "answerCallbackQuery", {
        callback_query_id: cb.id,
        text: "Minimal 1 manager harus aktif!",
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
};
