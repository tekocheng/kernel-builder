import crypto from "node:crypto";
import path from "node:path";
import type {
  BuilderConfigState,
  DeviceConfig,
  KernelSource,
  ToolchainConfig,
} from "./configs.ts";

export class PlanError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "PlanError";
  }
}

export interface PlanInput {
  device: string;
  kernelName?: string;
  kernelSource: string;
  sourceRef?: string;
  customType?: string;
  customSource?: string;
  customPath?: string;
  manager: string;
  managerRef?: string;
  susfs: string;
  nomount: string;
  toolchain: string;
  lto: string;
  buildScope: string;
  ccache: boolean | string;
  unameHash?: boolean | string;
  unameRunId?: string;
  unameStyle?: string;
  buildDate?: string;
}

export interface MatrixInput {
  device: string;
  kernelSource: string;
  sourceRef?: string;
  customType?: string;
  customSource?: string;
  customPath?: string;
  manager: string;
  managerRef?: string;
  toolchain: string;
  buildScope: string;
}

export interface MatrixRow {
  source: string;
  manager: string;
  toolchain: string;
  toolchain_id: string;
}

export interface PlanResult {
  planEnv: string;
  planMap: Record<string, string>;
  extraTsv: string;
  warnings: string[];
  manifestPreview: Record<string, unknown>;
  buildInfoPreview: string;
  cliCommand: string;
  zipNamePreview: string;
}

const UNAME_TEXT = /^[A-Za-z0-9._-]{1,24}$/;
const CUSTOM_REPO_SHORT = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const CUSTOM_REPO_SCP = /^git@[A-Za-z0-9.-]+:[A-Za-z0-9_./-]+$/;
const CUSTOM_REF = /^[A-Za-z0-9_.][A-Za-z0-9_./+-]*$/;
const PLACEHOLDER = "CHANGE_ME";
const OFF_WORDS = new Set(["", "off", "none", "no", "false", "0"]);
const DEFAULT_WORDS = new Set(["true", "yes", "on", "1"]);

export function requireSingleLine(value: string, label: string): string {
  const str = String(value ?? "");
  if (/[\x00\n\r\t]/.test(str)) {
    throw new PlanError(`${label} must not contain NUL, newline, carriage return, or tab characters`);
  }
  return str;
}

export function safeRelativePath(value: string, label: string, allowDot = false): string {
  const cleaned = requireSingleLine(value.trim(), label);
  if (cleaned.includes("\\")) {
    throw new PlanError(`${label} must use POSIX '/' separators, not backslashes`);
  }
  const normalized = path.posix.normalize(cleaned || ".");
  if (path.posix.isAbsolute(normalized) || normalized.split("/").some((part) => part === "..")) {
    throw new PlanError(`Unsafe ${label}: '${cleaned}'; absolute paths and '..' are not allowed`);
  }
  if (normalized === "." && !allowDot) {
    throw new PlanError(`${label} must be a non-empty relative path`);
  }
  return normalized;
}

export function truthy(value: boolean | string | undefined): boolean {
  if (typeof value === "boolean") return value;
  return ["1", "true", "yes", "y", "on"].includes(String(value ?? "").trim().toLowerCase());
}

export function shellQuote(value: string): string {
  if (value === "") return "''";
  if (/^[A-Za-z0-9_@%+=:,./-]+$/.test(value)) return value;
  return "'" + value.replace(/'/g, "'\\''") + "'";
}

export function redactUrl(url: string): string {
  if (!url) return "";
  try {
    const parsed = new URL(url);
    const host = parsed.port ? `${parsed.hostname}:${parsed.port}` : parsed.hostname;
    return `${parsed.protocol}//${host}${parsed.pathname}`;
  } catch {
    return url;
  }
}

export function normalizeRunId(value: string): string {
  const text = (value || "").trim();
  if (["", "auto", "true"].includes(text.toLowerCase())) return "auto";
  if (["off", "false", "none", "no"].includes(text.toLowerCase())) return "off";
  if (!UNAME_TEXT.test(text)) {
    throw new PlanError(
      "uname_run_id must be auto, off, none, or 1 to 24 characters from letters, digits, dot, underscore and dash."
    );
  }
  return text;
}

export function resolveUnameParts(
  hashOn: boolean | string | undefined,
  runId: string | undefined,
  entry: Partial<KernelSource>
): [boolean, string] {
  if (entry.uname_suffix === false) {
    return [false, "off"];
  }
  return [truthy(hashOn ?? true), normalizeRunId(runId ?? "auto")];
}

export function customRepo(value: string, label: string): string {
  const cleaned = requireSingleLine(value.trim(), label);
  if (!cleaned) return "";
  if (cleaned.startsWith("-") || /\s/.test(cleaned)) {
    throw new PlanError(`${label} must be a repository URL or owner/repo without spaces`);
  }
  if (CUSTOM_REPO_SHORT.test(cleaned) || CUSTOM_REPO_SCP.test(cleaned)) {
    return cleaned;
  }
  let parsed: URL;
  try {
    parsed = new URL(cleaned);
  } catch {
    throw new PlanError(`Unsupported ${label} '${cleaned}'; use owner/repo or an HTTPS, SSH or git:// URL`);
  }
  const scheme = parsed.protocol.replace(":", "");
  if (!["https", "ssh", "git"].includes(scheme) || !parsed.hostname) {
    throw new PlanError(`Unsupported ${label} '${cleaned}'; use owner/repo or an HTTPS, SSH or git:// URL`);
  }
  if (parsed.password || (parsed.username && scheme !== "ssh") || parsed.search || parsed.hash) {
    throw new PlanError(
      `${label} must not contain credentials, a query string or a fragment; private repositories are not supported`
    );
  }
  return cleaned;
}

export function customRef(value: string, label: string): string {
  const cleaned = requireSingleLine(value.trim(), label);
  if (cleaned && (!CUSTOM_REF.test(cleaned) || cleaned.includes(".."))) {
    throw new PlanError(`${label} must be a branch, tag or commit made of letters, digits and . _ / + -`);
  }
  return cleaned;
}

export function buildManagerAliases(config: BuilderConfigState): Record<string, string> {
  const map: Record<string, string> = {};
  for (const [key, entry] of Object.entries(config.managers)) {
    for (const alias of entry.aliases ?? []) {
      map[alias.toLowerCase()] = key;
    }
  }
  return map;
}

export function canonicalManager(name: string, config: BuilderConfigState): string {
  const aliases = buildManagerAliases(config);
  const text = name.trim().toLowerCase();
  if (text in config.managers) return text;
  if (text in aliases) return aliases[text];
  const short = Object.keys(aliases).sort().join(", ");
  throw new PlanError(
    `Unknown manager '${name.trim()}'. Known: ${Object.keys(config.managers).join(", ")}; short names: ${short}; or all`
  );
}

export function parseManagers(text: string, config: BuilderConfigState): [string[], boolean] {
  const parts = (text || "")
    .trim()
    .toLowerCase()
    .split(/[,;\s]+/)
    .filter(Boolean);
  const effective = parts.length > 0 ? parts : ["kernelsu"];
  if (effective.includes("all")) {
    return [Object.keys(config.managers), true];
  }
  const managers: string[] = [];
  for (const part of effective) {
    const key = canonicalManager(part, config);
    if (!managers.includes(key)) {
      managers.push(key);
    }
  }
  return [managers, false];
}

export function resolveManager(
  name: string,
  susfs: boolean,
  managerRef: string,
  config: BuilderConfigState,
  warnings: string[] = []
): Record<string, string> {
  const canonical = canonicalManager(name, config);
  const entry = config.managers[canonical];
  if (canonical === "none") {
    return {
      MANAGER: "none",
      MANAGER_DISPLAY: entry.display,
      MANAGER_REPO: "",
      MANAGER_REF: "",
      MANAGER_SETUP: "",
      ENABLE_SUSFS: "false",
    };
  }
  let ref = requireSingleLine((managerRef || "").trim(), "manager_ref");
  if (!ref) {
    ref = susfs && entry.susfs_ref ? entry.susfs_ref : entry.ref || "";
  }
  const enabled = susfs && Boolean(entry.susfs) ? "true" : "false";
  if (susfs && !entry.susfs) {
    warnings.push(`${entry.display} has no SUSFS support; building without it`);
  }
  return {
    MANAGER: canonical,
    MANAGER_DISPLAY: entry.display,
    MANAGER_REPO: entry.repo || "",
    MANAGER_REF: ref,
    MANAGER_SETUP: entry.setup || "",
    ENABLE_SUSFS: enabled,
  };
}

export function resolveToolchain(
  name: string,
  source: Partial<KernelSource>,
  config: BuilderConfigState
): [string, ToolchainConfig] {
  let resolvedName = (name || "").trim() || "auto";
  if (resolvedName === "auto") {
    const defaults = Object.entries(config.toolchains)
      .filter(([, value]) => value.default)
      .map(([key]) => key);
    resolvedName = source.toolchain || defaults[0] || "";
  }
  if (!(resolvedName in config.toolchains)) {
    throw new PlanError(
      `Unknown toolchain '${resolvedName}'. Known: auto, ${Object.keys(config.toolchains).join(", ")}. Add it to config/toolchains.json`
    );
  }
  return [resolvedName, { ...config.toolchains[resolvedName] }];
}

export function toolchainCacheId(entry: ToolchainConfig): string {
  const where: Record<string, string> = {
    branch: entry.branch ?? "",
    dir: entry.dir ?? "",
    git: entry.git ?? "",
    sha256: entry.sha256 ?? "",
    url: entry.url ?? "",
  };
  return crypto.createHash("sha256").update(JSON.stringify(where)).digest("hex").slice(0, 12);
}

export function resolvePatch(
  kind: "susfs" | "nomount",
  choice: string,
  device: DeviceConfig,
  config: BuilderConfigState
): { enabled: boolean; repo: string; ref: string; branch?: string } {
  const spec = config.patches[kind];
  let word = String(choice ?? "").trim().toLowerCase();
  const channels = spec.channels;
  if (DEFAULT_WORDS.has(word)) {
    word = spec.default;
  }
  const enabled = !OFF_WORDS.has(word);
  let channel: { ref?: string; branch?: string; note?: string } = {};
  if (enabled) {
    if (!(word in channels)) {
      throw new PlanError(
        `Unknown ${kind} choice '${String(choice).trim()}'. Use none or one of: ${Object.keys(channels).join(", ")} (see config/patch.json)`
      );
    }
    channel = channels[word];
    if (channel.ref === PLACEHOLDER) {
      throw new PlanError(
        `config/patch.json: the '${word}' ${kind} channel still says ${PLACEHOLDER}. Put a commit, tag or branch there, or pick another channel.`
      );
    }
    if (kind === "nomount" && !channel.ref) {
      throw new PlanError(`config/patch.json: the '${word}' nomount channel needs a ref`);
    }
  }
  const result: { enabled: boolean; repo: string; ref: string; branch?: string } = {
    enabled,
    repo: spec.repo,
    ref: requireSingleLine(String(channel.ref ?? ""), `${kind} ref`),
  };
  if (kind === "susfs") {
    result.branch = requireSingleLine(
      String(channel.branch || device.SUSFS_BRANCH || "gki-android12-5.10"),
      "susfs branch"
    );
  }
  return result;
}

export function resolveSourceEntry(
  key: string,
  input: { customType?: string; customSource?: string; customPath?: string },
  config: BuilderConfigState
): KernelSource {
  if (!(key in config.sources)) {
    throw new PlanError(`Unknown kernel source '${key}'. Known: ${Object.keys(config.sources).join(", ")}`);
  }
  const base = { ...config.sources[key] };
  if (key !== "custom") return base;

  const kind = (input.customType || "manifest").trim().toLowerCase();
  const rawCustom = (input.customSource || "").trim();
  const hashIdx = rawCustom.indexOf("#");
  const rawRepo = hashIdx === -1 ? rawCustom : rawCustom.slice(0, hashIdx);
  const rawRef = hashIdx === -1 ? "" : rawCustom.slice(hashIdx + 1);
  const source = customRepo(rawRepo, "custom_source");
  const ref = customRef(rawRef, "the #ref part of custom_source");
  const pathVal = (input.customPath || "").trim();

  if (!source) {
    throw new PlanError("custom_source is empty. Write the repository to build, for example username/repo#branch");
  }
  if (kind === "manifest") {
    if (!ref) {
      throw new PlanError("custom_source needs a #branch (for example username/repo#branch) with custom_type=manifest");
    }
    base.manifest_repo = source;
    base.manifest_ref = ref;
    if (pathVal) {
      base.kernel_path = safeRelativePath(pathVal, "custom_path");
    }
    base.rom = `Custom manifest ${base.manifest_repo} @ ${base.manifest_ref}`;
  } else if (kind === "git") {
    delete base.manifest_repo;
    delete base.manifest_ref;
    delete base.manifest_file;
    delete base.manifest_skip;
    delete base.modules_src;
    delete base.modules_list;
    base.fetch = "git";
    base.repo = source;
    base.ref = ref || "HEAD";
    base.kernel_path = pathVal ? safeRelativePath(pathVal, "custom_path", true) : ".";
    base.rom = `Custom Git ${source} @ ${base.ref}`;
  } else {
    throw new PlanError(`custom_type must be manifest or git, not '${kind}'`);
  }
  return base;
}

export function loadDevice(name: string, config: BuilderConfigState): DeviceConfig {
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(name)) {
    throw new PlanError(`Invalid device key '${name}'`);
  }
  if (!(name in config.devices)) {
    throw new PlanError(
      `Unknown device '${name}'. Known devices: ${Object.keys(config.devices).sort().join(", ")}`
    );
  }
  return config.devices[name];
}

export function generateMatrix(
  input: MatrixInput,
  config: BuilderConfigState
): { include: MatrixRow[]; warnings: string[] } {
  const warnings: string[] = [];
  const entry = resolveSourceEntry(input.kernelSource, input, config);
  loadDevice(input.device, config);
  const [managers, pickedAll] = parseManagers(input.manager, config);
  const scope = input.buildScope || "image-only";

  if (scope === "image-menu") {
    if (managers.length === 1 && managers[0] === "none") {
      throw new PlanError("build_scope=image-menu needs a root manager. Pick one or use manager=all.");
    }
    const noneIdx = managers.indexOf("none");
    if (noneIdx !== -1) {
      if (!pickedAll) {
        warnings.push("Leaving 'none' out of the matrix: build_scope=image-menu needs a root manager");
      }
      managers.splice(noneIdx, 1);
    }
  }

  const [toolchainName, toolchainEntry] = resolveToolchain(input.toolchain, entry, config);
  if (managers.length > 1 && (input.managerRef || "").trim()) {
    warnings.push(
      "manager_ref is shared by every manager in this matrix; verify that the ref exists in each selected manager"
    );
  }

  const toolchainId = toolchainCacheId(toolchainEntry);
  const include: MatrixRow[] =
    scope === "image-menu"
      ? [
          {
            source: input.kernelSource,
            manager: managers.join(","),
            toolchain: toolchainName,
            toolchain_id: toolchainId,
          },
        ]
      : managers.map((mgr) => ({
          source: input.kernelSource,
          manager: mgr,
          toolchain: toolchainName,
          toolchain_id: toolchainId,
        }));

  return { include, warnings };
}

export function generatePlan(input: PlanInput, config: BuilderConfigState): PlanResult {
  const warnings: string[] = [];
  const device = loadDevice(input.device, config);
  const entry = resolveSourceEntry(input.kernelSource, input, config);
  const susfsPatch = resolvePatch("susfs", input.susfs, device, config);
  const nomountPatch = resolvePatch("nomount", input.nomount, device, config);
  const susfs = susfsPatch.enabled;
  const nomount = nomountPatch.enabled;

  const [managers, pickedAll] = parseManagers(input.manager, config);
  if (pickedAll) {
    throw new PlanError("manager=all is expanded by the matrix job. Pass one manager, or a list with build_scope=image-menu.");
  }
  if (managers.length > 1 && input.buildScope !== "image-menu") {
    throw new PlanError("A manager list needs build_scope=image-menu. Otherwise every manager is its own job.");
  }

  const resolvedManagers = managers.map((name) =>
    resolveManager(name, susfs, input.managerRef || "", config, warnings)
  );
  const primaryManager = resolvedManagers[0];

  if (!["none", "thin", "full"].includes(input.lto)) {
    throw new PlanError("lto must be none, thin, or full");
  }
  if (!["image-only", "full", "image-menu"].includes(input.buildScope)) {
    throw new PlanError("build_scope must be image-only, full or image-menu");
  }

  const fetch = entry.fetch || "git";
  let kernelPath = ".";
  if (fetch === "git") {
    kernelPath = safeRelativePath(entry.kernel_path || ".", "kernel_path", true);
  } else if (fetch === "manifest") {
    kernelPath = safeRelativePath(entry.kernel_path || "", "manifest kernel_path");
  } else {
    throw new PlanError(`Unsupported fetch method '${fetch}' for ${input.kernelSource}`);
  }

  let kernelRef = entry.ref || "";
  if (fetch === "git" && (input.sourceRef || "").trim()) {
    kernelRef = input.sourceRef!.trim();
  }
  kernelRef = requireSingleLine(kernelRef, "kernel_ref");
  const kernelName = requireSingleLine((input.kernelName || "").trim() || device.KERNEL_NAME || "", "kernel_name");

  const [toolchain, toolchainEntry] = resolveToolchain(input.toolchain, entry, config);
  const [unameHashBool, unameRunId] = resolveUnameParts(input.unameHash, input.unameRunId, entry);
  const mode = entry.defconfig_mode || "auto";
  const gkiFragments = entry.config_fragments?.length
    ? entry.config_fragments.join(" ")
    : device.GKI_FRAGMENTS || "";

  const unameStyle = input.unameStyle === "aospa" ? "aospa" : "default";
  if (unameStyle === "aospa" && fetch !== "manifest") {
    warnings.push("uname_style=aospa requires a manifest source with sm8450-modules and sm8450-devicetrees; non-manifest sources ignore it.");
  }
  if (input.lto === "full" && managers.length > 1) {
    warnings.push("lto=full combined with multiple managers increases sequential link duration; lto=thin is recommended.");
  }

  const rawPlanMap: Record<string, string> = {
    DEVICE: input.device,
    ARCH: device.ARCH || "arm64",
    DEVICE_NAME_1: device.DEVICE_NAME_1 || input.device,
    DEVICE_NAME_2: device.DEVICE_NAME_2 || "",
    KERNEL_NAME: kernelName,
    DEFCONFIG_SINGLE: entry.defconfig || device.DEFCONFIG_SINGLE || "",
    GKI_FRAGMENTS: gkiFragments,
    SOURCE_KEY: input.kernelSource,
    SOURCE_DISPLAY: entry.display || input.kernelSource,
    ROM_LABEL: entry.rom || "",
    FETCH: fetch,
    KERNEL_REPO: entry.repo || "",
    KERNEL_REF: kernelRef,
    KERNEL_PATH: kernelPath,
    MANIFEST_REPO: entry.manifest_repo || "",
    MANIFEST_REF: entry.manifest_ref || "",
    MANIFEST_FILE: entry.manifest_file || "default.xml",
    MANIFEST_SKIP: (entry.manifest_skip || []).join(" "),
    SOURCE_REF_OVERRIDE: requireSingleLine((input.sourceRef || "").trim(), "source_ref"),
    DEFCONFIG_MODE: mode,
    UNAME_HASH: unameHashBool ? "true" : "false",
    UNAME_RUN_ID: unameRunId,
    BUILTIN_NOMOUNT: entry.builtin_nomount === true ? "true" : "false",
    TOOLCHAIN: toolchain,
    TOOLCHAIN_URL: redactUrl(toolchainEntry.url || ""),
    TOOLCHAIN_GIT: toolchainEntry.git || "",
    TOOLCHAIN_GIT_BRANCH: toolchainEntry.branch || "",
    TOOLCHAIN_GIT_DIR: toolchainEntry.dir || "",
    TOOLCHAIN_SHA256: toolchainEntry.sha256 || "",
    TOOLCHAIN_MAX_JOBS: toolchainEntry.max_jobs ? String(toolchainEntry.max_jobs) : "",
    LTO: input.lto,
    BUILD_SCOPE: input.buildScope,
    MODULES_SRC: entry.modules_src || "",
    MODULES_LIST: entry.modules_list || "",
    SUSFS_REPO: susfsPatch.repo,
    SUSFS_BRANCH: susfsPatch.branch || "",
    SUSFS_REF: susfsPatch.ref,
    ENABLE_NOMOUNT: nomount ? "true" : "false",
    NOMOUNT_REPO: nomountPatch.repo,
    NOMOUNT_REF: nomountPatch.ref,
    ANYKERNEL_REPO: device.ANYKERNEL_REPO || "https://github.com/osm0sis/AnyKernel3.git",
    ANYKERNEL_REF: device.ANYKERNEL_REF || "master",
    KBUILD_BUILD_USER: device.KBUILD_BUILD_USER || input.device,
    KBUILD_BUILD_HOST: device.KBUILD_BUILD_HOST || "github-actions",
    USE_CCACHE: truthy(input.ccache) ? "true" : "false",
    ...primaryManager,
    MANAGER_LIST: managers.join(" "),
    SUSFS_REQUESTED: susfs ? "true" : "false",
  };

  for (const [k, v] of Object.entries(rawPlanMap)) {
    requireSingleLine(v, k);
  }

  const planEnv =
    Object.entries(rawPlanMap)
      .map(([k, v]) => `${k}=${shellQuote(v)}`)
      .join("\n") + "\n";

  const extraRows: string[] = [];
  for (const item of entry.extra ?? []) {
    const dest = requireSingleLine(item.dest || "", "extra repository destination");
    const repo = requireSingleLine(item.repo || "", "extra repository URL");
    const ref = requireSingleLine(item.ref || "", "extra repository ref");
    if (!repo || !dest || !ref) {
      throw new PlanError(`extra repo entry for ${input.kernelSource} needs repo, ref, and dest`);
    }
    if (dest.includes("\\") || dest.startsWith("/")) {
      throw new PlanError(`Unsafe extra repository destination: '${dest}'`);
    }
    extraRows.push(`${repo}\t${ref}\t${dest}`);
  }
  const extraTsv = extraRows.length > 0 ? extraRows.join("\n") + "\n" : "";

  const dateStr = (input.buildDate || new Date().toISOString().slice(0, 10).replace(/-/g, ""));
  const zipManagerLabel = input.buildScope === "image-menu" ? "multi" : primaryManager.MANAGER;
  const zipNamePreview = `${input.device}-${input.kernelSource}-${zipManagerLabel}-${dateStr}.zip`;

  const manifestPreview = {
    schema_version: 1,
    generated_at_utc: new Date().toISOString(),
    device: {
      key: input.device,
      architecture: rawPlanMap.ARCH,
      name1: rawPlanMap.DEVICE_NAME_1,
      name2: rawPlanMap.DEVICE_NAME_2,
    },
    source: {
      key: rawPlanMap.SOURCE_KEY,
      display: rawPlanMap.SOURCE_DISPLAY,
      rom: rawPlanMap.ROM_LABEL,
      fetch_method: rawPlanMap.FETCH,
      repository: rawPlanMap.KERNEL_REPO,
      requested_revision: rawPlanMap.KERNEL_REF,
      manifest_repository: rawPlanMap.MANIFEST_REPO,
      manifest_revision: rawPlanMap.MANIFEST_REF,
      kernel_revision_override: rawPlanMap.SOURCE_REF_OVERRIDE,
      kernel_path: rawPlanMap.KERNEL_PATH,
    },
    manager: {
      key: input.buildScope === "image-menu" ? managers.join(",") : primaryManager.MANAGER,
      display:
        input.buildScope === "image-menu"
          ? resolvedManagers.map((m) => m.MANAGER_DISPLAY).join(", ")
          : primaryManager.MANAGER_DISPLAY,
      repository: primaryManager.MANAGER_REPO,
      requested_revision: primaryManager.MANAGER_REF,
    },
    features: {
      susfs: rawPlanMap.SUSFS_REQUESTED === "true",
      susfs_repository: rawPlanMap.SUSFS_REPO,
      susfs_branch: rawPlanMap.SUSFS_BRANCH,
      susfs_requested_revision: rawPlanMap.SUSFS_REF || "branch tip",
      nomount: rawPlanMap.ENABLE_NOMOUNT === "true",
      nomount_repository: rawPlanMap.NOMOUNT_REPO,
      nomount_revision: rawPlanMap.NOMOUNT_REF,
    },
    toolchain: {
      name: rawPlanMap.TOOLCHAIN,
      url: rawPlanMap.TOOLCHAIN_URL,
      expected_sha256: rawPlanMap.TOOLCHAIN_SHA256,
      git: rawPlanMap.TOOLCHAIN_GIT,
      git_branch: rawPlanMap.TOOLCHAIN_GIT_BRANCH,
      git_dir: rawPlanMap.TOOLCHAIN_GIT_DIR,
    },
    build: {
      lto: rawPlanMap.LTO,
      scope: rawPlanMap.BUILD_SCOPE,
      defconfig_mode: rawPlanMap.DEFCONFIG_MODE,
      single_defconfig: rawPlanMap.DEFCONFIG_SINGLE,
      gki_fragments: rawPlanMap.GKI_FRAGMENTS.split(/\s+/).filter(Boolean),
      ccache: rawPlanMap.USE_CCACHE === "true",
      build_user: rawPlanMap.KBUILD_BUILD_USER,
      build_host: rawPlanMap.KBUILD_BUILD_HOST,
    },
  };

  const kernelRepository = rawPlanMap.KERNEL_REPO || rawPlanMap.MANIFEST_REPO;
  let kernelRevision = rawPlanMap.KERNEL_REF || rawPlanMap.MANIFEST_REF;
  if (rawPlanMap.SOURCE_REF_OVERRIDE && rawPlanMap.FETCH === "manifest") {
    kernelRevision += ` (kernel project override: ${rawPlanMap.SOURCE_REF_OVERRIDE})`;
  }

  const buildInfoPreview = [
    `device: ${input.device} (${rawPlanMap.DEVICE_NAME_1} ${rawPlanMap.DEVICE_NAME_2})`,
    `architecture: ${rawPlanMap.ARCH}`,
    `kernel_name: ${rawPlanMap.KERNEL_NAME || "default"} (${rawPlanMap.KBUILD_BUILD_USER}@${rawPlanMap.KBUILD_BUILD_HOST})`,
    `source: ${rawPlanMap.SOURCE_DISPLAY} [${rawPlanMap.SOURCE_KEY}] ${rawPlanMap.ROM_LABEL}`,
    `fetch: ${rawPlanMap.FETCH}`,
    `kernel/manifest: ${kernelRepository} @ ${kernelRevision}`,
    `manager: ${manifestPreview.manager.display} ${rawPlanMap.MANAGER_REPO}@${rawPlanMap.MANAGER_REF}`,
    `susfs: ${rawPlanMap.SUSFS_REQUESTED} ${rawPlanMap.SUSFS_BRANCH} ${rawPlanMap.SUSFS_REF || "branch tip"}`,
    `nomount: ${rawPlanMap.ENABLE_NOMOUNT} ${rawPlanMap.NOMOUNT_REF}`,
    `toolchain: ${rawPlanMap.TOOLCHAIN}`,
    `lto: ${rawPlanMap.LTO}`,
    `scope: ${rawPlanMap.BUILD_SCOPE}`,
    `zip: ${zipNamePreview}`,
  ].join("\n");

  const cliParts = [
    "RESOLVE_ONLY=1",
    "SKIP_APT=1",
    `DEVICE=${shellQuote(input.device)}`,
    `KERNEL_SOURCE=${shellQuote(input.kernelSource)}`,
    input.sourceRef ? `SOURCE_REF=${shellQuote(input.sourceRef)}` : "",
    input.kernelSource === "custom" ? `CUSTOM_TYPE=${shellQuote(input.customType || "manifest")}` : "",
    input.kernelSource === "custom" ? `CUSTOM_SOURCE=${shellQuote(input.customSource || "")}` : "",
    input.kernelSource === "custom" && input.customPath ? `CUSTOM_PATH=${shellQuote(input.customPath)}` : "",
    `MANAGER=${shellQuote(managers.join(","))}`,
    input.managerRef ? `MANAGER_REF=${shellQuote(input.managerRef)}` : "",
    `SUSFS_CHOICE=${shellQuote(input.susfs)}`,
    `NOMOUNT_CHOICE=${shellQuote(input.nomount)}`,
    `TOOLCHAIN=${shellQuote(input.toolchain)}`,
    `LTO=${shellQuote(input.lto)}`,
    `BUILD_SCOPE=${shellQuote(input.buildScope)}`,
    `USE_CCACHE=${rawPlanMap.USE_CCACHE}`,
    input.kernelName ? `KERNEL_NAME=${shellQuote(input.kernelName)}` : "",
    `USE_UNAME_HASH=${rawPlanMap.UNAME_HASH}`,
    `USE_UNAME_RUN_ID=${shellQuote(rawPlanMap.UNAME_RUN_ID)}`,
    unameStyle !== "default" ? `USE_UNAME_STYLE=${shellQuote(unameStyle)}` : "",
    "bash scripts/build.sh",
  ].filter(Boolean);

  return {
    planEnv,
    planMap: rawPlanMap,
    extraTsv,
    warnings,
    manifestPreview,
    buildInfoPreview,
    cliCommand: cliParts.join(" "),
    zipNamePreview,
  };
}
