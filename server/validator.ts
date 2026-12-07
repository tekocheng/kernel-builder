import type { BuilderConfigState } from "./configs.ts";
import { ANYKERNEL_KERNEL_ONLY_TEMPLATE, ANYKERNEL_PATCH_MENU_TEMPLATE } from "./ak3.ts";

export interface ValidationResult {
  valid: boolean;
  checks: string[];
  errors: string[];
}

const MANAGER_FIELDS = new Set([
  "aliases",
  "display",
  "repo",
  "ref",
  "setup",
  "susfs",
  "susfs_ref",
  "notes",
  "apk",
]);

const RESERVED_PATCH_NAMES = new Set([
  "none",
  "off",
  "no",
  "false",
  "0",
  "true",
  "yes",
  "on",
  "1",
]);

export function validateBuilderConfig(config: BuilderConfigState): ValidationResult {
  const errors: string[] = [];
  const requireCond = (cond: boolean, msg: string) => {
    if (!cond) errors.push(msg);
  };

  const deviceEntries = Object.entries(config.devices);
  requireCond(deviceEntries.length > 0, "No device profiles found");

  for (const [key, source] of Object.entries(config.sources)) {
    requireCond(/^[a-z0-9][a-z0-9-]*$/.test(key), `Invalid source key: ${key}`);
    requireCond(["git", "manifest"].includes(source.fetch), `Source '${key}' has invalid fetch method`);
    requireCond(Boolean(source.display), `Source '${key}' needs display`);
    requireCond(Boolean(source.rom), `Source '${key}' needs rom label`);
    requireCond(
      ["auto", "single", "gki_fragments"].includes(source.defconfig_mode || "auto"),
      `Source '${key}' has invalid defconfig_mode`
    );
    requireCond(
      (source.toolchain || "") in config.toolchains,
      `Source '${key}' refers to unknown toolchain '${source.toolchain}'`
    );
    if (source.fetch === "git") {
      requireCond(
        Boolean(source.repo) && Boolean(source.ref),
        `Git source '${key}' needs repo and ref`
      );
    } else {
      const template = key === "custom";
      const requiredFields = template
        ? (["manifest_file", "kernel_path"] as const)
        : (["manifest_repo", "manifest_ref", "manifest_file", "kernel_path"] as const);
      for (const field of requiredFields) {
        requireCond(Boolean(source[field]), `Manifest source '${key}' needs ${field}`);
      }
      if (template) {
        requireCond(
          !source.manifest_repo && !source.manifest_ref,
          "The custom source template must not have a manifest_repo or manifest_ref; custom_source provides them"
        );
      }
    }
    if (source.defconfig_mode === "single") {
      requireCond(Boolean(source.defconfig), `Single-defconfig source '${key}' needs defconfig`);
    }
    for (const item of source.extra ?? []) {
      requireCond(
        Boolean(item.repo) && Boolean(item.ref) && Boolean(item.dest),
        `Source '${key}' has an incomplete extra repository entry`
      );
      requireCond(
        !item.dest.startsWith("/") && !item.dest.includes("\\"),
        `Source '${key}' has unsafe extra destination '${item.dest}'`
      );
    }
  }

  const seenManagerNames = new Set([...Object.keys(config.managers), "all"]);
  for (const [key, manager] of Object.entries(config.managers)) {
    requireCond(/^[a-z0-9][a-z0-9-]*$/.test(key), `Invalid manager key: ${key}`);
    requireCond(Boolean(manager.display), `Manager '${key}' needs display`);
    const unknownFields = Object.keys(manager).filter((f) => !MANAGER_FIELDS.has(f));
    requireCond(
      unknownFields.length === 0,
      `Manager '${key}' has unknown fields [${unknownFields.join(", ")}]`
    );
    if (manager.apk) {
      requireCond(manager.apk.startsWith("https://"), `Manager '${key}' apk must be an HTTPS URL`);
    }
    for (const alias of manager.aliases ?? []) {
      requireCond(/^[a-z0-9-]+$/.test(alias), `Manager '${key}' has a bad short name '${alias}'`);
      requireCond(!seenManagerNames.has(alias), `Short name '${alias}' of manager '${key}' is already used`);
      seenManagerNames.add(alias);
    }
    if (key !== "none") {
      requireCond(
        Boolean(manager.repo) && Boolean(manager.ref) && Boolean(manager.setup),
        `Manager '${key}' needs repo, ref, and setup`
      );
    }
  }

  for (const [key, toolchain] of Object.entries(config.toolchains)) {
    requireCond(/^[a-z0-9][a-z0-9.-]*$/.test(key), `Invalid toolchain key: ${key}`);
    if (toolchain.git) {
      requireCond(toolchain.git.startsWith("https://"), `Toolchain '${key}' needs an HTTPS git URL`);
      requireCond(!toolchain.url, `Toolchain '${key}' must use either url or git, not both`);
      requireCond(
        /^[A-Za-z0-9._-]+$/.test(toolchain.branch || ""),
        `Toolchain '${key}' needs a valid git branch`
      );
      requireCond(
        /^[A-Za-z0-9._-]+$/.test(toolchain.dir || ""),
        `Toolchain '${key}' needs the clang directory name in 'dir'`
      );
      requireCond(!toolchain.sha256, `Toolchain '${key}' is a git toolchain, so sha256 does not apply`);
    } else {
      requireCond(
        (toolchain.url || "").startsWith("https://"),
        `Toolchain '${key}' needs an HTTPS url (or git, branch and dir)`
      );
    }
    if (toolchain.max_jobs !== undefined) {
      requireCond(
        Number.isInteger(toolchain.max_jobs) && toolchain.max_jobs > 0,
        `Toolchain '${key}' max_jobs must be a positive integer`
      );
    }
    if (toolchain.sha256) {
      requireCond(
        /^[0-9a-fA-F]{64}$/.test(toolchain.sha256),
        `Toolchain '${key}' sha256 must contain 64 hex characters`
      );
    }
  }

  for (const [key, device] of deviceEntries) {
    requireCond(Boolean(device.ARCH), `Device '${key}' needs ARCH`);
    requireCond(Boolean(device.DEVICE_NAME_1), `Device '${key}' needs DEVICE_NAME_1`);
    requireCond(
      Boolean(device.DEFCONFIG_SINGLE || device.GKI_FRAGMENTS),
      `Device '${key}' needs a defconfig or GKI fragments`
    );
  }

  for (const kind of ["susfs", "nomount"] as const) {
    const spec = config.patches[kind];
    requireCond(
      spec.repo.startsWith("https://") || spec.repo.startsWith("git@"),
      `patch config: ${kind} repo must be an https:// or git@ address`
    );
    const channelNames = Object.keys(spec.channels);
    requireCond(channelNames.length > 0, `patch config: ${kind} needs at least one channel`);
    requireCond(
      spec.default in spec.channels,
      `patch config: the ${kind} default must be one of its channels`
    );
    for (const [name, channel] of Object.entries(spec.channels)) {
      requireCond(
        /^[a-z0-9][a-z0-9-]*$/.test(name),
        `patch config: ${kind} channel '${name}' has invalid characters`
      );
      requireCond(
        !RESERVED_PATCH_NAMES.has(name),
        `patch config: ${kind} channel '${name}' uses a reserved name`
      );
      if (kind === "nomount") {
        requireCond(Boolean(channel.ref), `patch config: nomount channel '${name}' needs a ref`);
      }
    }
  }

  for (const placeholder of ["__KERNEL_STRING__", "__DEVICE_NAME_1__", "__DEVICE_NAME_2__"]) {
    requireCond(
      ANYKERNEL_KERNEL_ONLY_TEMPLATE.split(placeholder).length - 1 === 1,
      `AnyKernel template must contain exactly one ${placeholder}`
    );
    requireCond(
      ANYKERNEL_PATCH_MENU_TEMPLATE.split(placeholder).length - 1 === 1,
      `Patch-menu AnyKernel template must contain exactly one ${placeholder}`
    );
  }

  const checks = [
    `Validated ${Object.keys(config.sources).length} kernel sources, ${Object.keys(config.managers).length} managers, ${Object.keys(config.toolchains).length} toolchains, and ${deviceEntries.length} device(s).`,
    "SUSFS and NoMount patch channels and reserved-word rules verified.",
    "Manager short-name alias uniqueness and toolchain reference checks passed.",
    "AnyKernel3 kernel-only and patch-menu template placeholder checks passed.",
  ];

  return {
    valid: errors.length === 0,
    checks,
    errors,
  };
}
