export interface ExtraRepo {
  repo: string;
  ref: string;
  dest: string;
}

export interface KernelSource {
  display: string;
  rom: string;
  fetch: "manifest" | "git";
  manifest_repo?: string;
  manifest_ref?: string;
  manifest_file?: string;
  kernel_path?: string;
  manifest_skip?: string[];
  repo?: string;
  ref?: string;
  defconfig_mode: "auto" | "single" | "gki_fragments";
  defconfig?: string;
  config_fragments?: string[];
  toolchain: string;
  modules_src?: string;
  modules_list?: string;
  extra?: ExtraRepo[];
  builtin_nomount?: boolean;
  uname_suffix?: boolean;
  notes?: string;
}

export interface ManagerConfig {
  aliases?: string[];
  display: string;
  repo: string;
  apk?: string;
  ref: string;
  susfs_ref?: string;
  setup: string;
  susfs: boolean;
  notes?: string;
}

export interface PatchChannel {
  ref?: string;
  branch?: string;
  note?: string;
}

export interface PatchSpec {
  repo: string;
  default: string;
  channels: Record<string, PatchChannel>;
}

export interface ToolchainConfig {
  url?: string;
  git?: string;
  branch?: string;
  dir?: string;
  sha256?: string;
  max_jobs?: number;
  default?: boolean;
  notes?: string;
}

export interface DeviceConfig {
  ARCH: string;
  DEVICE_NAME_1: string;
  DEVICE_NAME_2: string;
  KERNEL_NAME?: string;
  DEFCONFIG_SINGLE: string;
  GKI_FRAGMENTS: string;
  SUSFS_BRANCH: string;
  ANYKERNEL_REPO: string;
  ANYKERNEL_REF: string;
  KBUILD_BUILD_USER: string;
  KBUILD_BUILD_HOST: string;
}

export const DEFAULT_SOURCES: Record<string, KernelSource> = {
  "aospa-shadedark": {
    display: "AOSPA",
    rom: "Paranoid Android calcite",
    fetch: "manifest",
    manifest_repo: "aospa-shadedark/kernel_manifest",
    manifest_ref: "calcite-xiaomi-sm8450",
    manifest_file: "default.xml",
    kernel_path: "kernel_platform/xiaomi/sm8450",
    manifest_skip: ["prebuilts/clang", "prebuilts-master", "gcc/linux-x86"],
    defconfig_mode: "gki_fragments",
    toolchain: "android-r596125",
    modules_src: "../sm8450-modules/qcom/opensource",
    modules_list: "config/techpack-sm8450.txt",
    notes:
      "Reads the manifest and clones its GitHub projects. AOSP clang and host gcc prebuilts are skipped; the selected toolchain is used instead.",
  },
  custom: {
    display: "Custom",
    rom: "Custom manifest or Git source",
    fetch: "manifest",
    manifest_file: "default.xml",
    kernel_path: "kernel_platform/xiaomi/sm8450",
    manifest_skip: ["prebuilts/clang", "prebuilts-master", "gcc/linux-x86"],
    defconfig_mode: "auto",
    toolchain: "android-r596125",
    modules_src: "../sm8450-modules/qcom/opensource",
    modules_list: "config/techpack-sm8450.txt",
    notes:
      "Settings that the custom_* inputs of Build Kernel Custom do not cover. The manifest or Git repository itself has no default here: custom_source must be filled in at run time.",
  },
  lineage: {
    display: "LineageOS",
    rom: "LineageOS official",
    fetch: "git",
    repo: "LineageOS/android_kernel_xiaomi_sm8450",
    ref: "lineage-24.0",
    defconfig_mode: "gki_fragments",
    toolchain: "llvm-23.1.7",
    modules_src: "../sm8450-modules/qcom/opensource",
    modules_list: "config/techpack-sm8450.txt",
    extra: [
      {
        repo: "LineageOS/android_kernel_xiaomi_sm8450-modules",
        ref: "lineage-24.0",
        dest: "../sm8450-modules",
      },
      {
        repo: "LineageOS/android_kernel_xiaomi_sm8450-devicetrees",
        ref: "lineage-24.0",
        dest: "../sm8450-devicetrees",
      },
    ],
  },
  infinityx: {
    display: "InfinityX",
    rom: "InfinityX (AOSP Pablo kernel base)",
    fetch: "git",
    repo: "aosp-pablo/android_kernel_xiaomi_sm8450",
    ref: "17",
    defconfig_mode: "gki_fragments",
    toolchain: "llvm-23.1.7",
    modules_src: "../sm8450-modules/qcom/opensource",
    modules_list: "config/techpack-sm8450.txt",
    extra: [
      {
        repo: "aosp-pablo/android_kernel_xiaomi_sm8450-modules",
        ref: "17",
        dest: "../sm8450-modules",
      },
      {
        repo: "aosp-pablo/android_kernel_xiaomi_sm8450-devicetrees",
        ref: "17",
        dest: "../sm8450-devicetrees",
      },
    ],
  },
  shinkai: {
    display: "Shinkai",
    rom: "AOSP / Shinkai Project",
    fetch: "git",
    repo: "nekoshirro/platform_kernel_xiaomi_marble",
    ref: "17",
    defconfig_mode: "gki_fragments",
    config_fragments: [
      "vendor/waipio_GKI.config",
      "vendor/marble_GKI.config",
      "vendor/debugfs.config",
      "vendor/extra.config",
    ],
    builtin_nomount: true,
    toolchain: "llvm-23.1.7",
    modules_src: "../sm8450-modules/qcom/opensource",
    modules_list: "config/techpack-sm8450.txt",
    extra: [
      {
        repo: "nekoshirro/platform_kernel_xiaomi_marble-modules",
        ref: "16",
        dest: "../sm8450-modules",
      },
      {
        repo: "nekoshirro/platform_kernel_xiaomi_marble-devicetrees",
        ref: "16",
        dest: "../sm8450-devicetrees",
      },
    ],
    notes:
      "Kernel branch 17 (Android 17). The modules and devicetrees repos only publish branch 16; use source_ref=16 to build the kernel from branch 16 as well.",
  },
  lunaris: {
    display: "Lunaris",
    rom: "Lunaris AOSP",
    fetch: "git",
    repo: "dhanush281/android_kernel_xiaomi_sm8450",
    ref: "5.10.276",
    defconfig_mode: "gki_fragments",
    toolchain: "llvm-23.1.7",
    modules_src: "../sm8450-modules/qcom/opensource",
    modules_list: "config/techpack-sm8450.txt",
    extra: [
      {
        repo: "dhanush281/android_kernel_xiaomi_sm8450-modules",
        ref: "16.2",
        dest: "../sm8450-modules",
      },
      {
        repo: "dhanush281/android_kernel_xiaomi_sm8450-devicetrees",
        ref: "16.2",
        dest: "../sm8450-devicetrees",
      },
    ],
    notes:
      "Kernel branch 5.10.276 of dhanush281/android_kernel_xiaomi_sm8450, with the modules and devicetrees from their 16.2 branches.",
  },
  melt: {
    display: "Melt",
    rom: "HyperOS",
    fetch: "git",
    repo: "Pzqqt/android_kernel_xiaomi_marble",
    ref: "melt-rebase",
    defconfig_mode: "single",
    defconfig: "marble_defconfig",
    toolchain: "llvm-23.1.7",
    notes: "Single-tree HyperOS kernel. Flash the Image on stock HyperOS only.",
  },
  bouquet: {
    display: "Bouquet",
    rom: "AOSP / LOS-based",
    fetch: "git",
    repo: "Pzqqt/android_kernel_xiaomi_marble",
    ref: "bouquet_ci",
    defconfig_mode: "single",
    defconfig: "marble_defconfig",
    toolchain: "llvm-slim-23.1.7",
  },
};

export const DEFAULT_MANAGERS: Record<string, ManagerConfig> = {
  none: {
    display: "No manager",
    repo: "",
    ref: "",
    setup: "",
    susfs: false,
  },
  kernelsu: {
    aliases: ["ksu"],
    display: "KernelSU",
    repo: "tiann/KernelSU",
    apk: "https://t.me/KernelSU_group/3234",
    ref: "main",
    setup: "kernel/setup.sh",
    susfs: true,
    notes:
      "Official KernelSU. SUSFS is the gki-android12-5.10 kernel patch plus 10_enable_susfs_for_ksu.patch from the same commit.",
  },
  "kernelsu-next": {
    aliases: ["ksunext", "next"],
    display: "KernelSU-Next",
    repo: "pershoot/KernelSU-Next",
    apk: "https://t.me/ksunext_ci",
    ref: "dev-susfs",
    setup: "kernel/setup.sh",
    susfs: true,
    notes:
      "Always built from pershoot's dev-susfs fork. That branch already carries manager-side KSU_SUSFS, so the official SUSFS patch is not needed (it did not apply to KernelSU-Next's own dev).",
  },
  "sukisu-nova": {
    aliases: ["sukisu", "suki", "nova"],
    display: "SukiSU Nova",
    repo: "SukiSU-Nova/SukiSU-Nova",
    apk: "https://t.me/Sukiksu/7114",
    ref: "main",
    susfs_ref: "builtin",
    setup: "kernel/setup.sh",
    susfs: true,
    notes: "SUSFS builds check out the builtin branch, which already carries manager-side KSU_SUSFS.",
  },
  bakasu: {
    aliases: ["baka"],
    display: "BakaSU",
    repo: "Baka-SU/BakaSU",
    apk: "https://t.me/BakaSU_Grp/4",
    ref: "main",
    setup: "kernel/setup.sh",
    susfs: true,
    notes: "Official main already contains manager-side KSU_SUSFS.",
  },
};

export const DEFAULT_PATCHES: Record<"susfs" | "nomount", PatchSpec> = {
  susfs: {
    repo: "https://gitlab.com/simonpunk/susfs4ksu.git",
    default: "latest",
    channels: {
      latest: {
        note: "Tip of the device's SUSFS branch (SUSFS_BRANCH in config/devices/<name>.env).",
      },
      stable: {
        ref: "45a057536ddba12fd59fb583a8f5375f83be703e",
        note: 'Put the commit or tag you trust in ref. Add "branch" too when it is not on the device\'s branch.',
      },
    },
  },
  nomount: {
    repo: "https://github.com/maxsteeel/nomount",
    default: "dev",
    channels: {
      dev: {
        ref: "dev",
        note: "The dev branch.",
      },
      stable: {
        ref: "v2.3.1",
        note: "Put the release tag or commit you trust in ref.",
      },
    },
  },
};

export const DEFAULT_TOOLCHAINS: Record<string, ToolchainConfig> = {
  "android-r596125": {
    git: "https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86",
    branch: "main-kernel",
    dir: "clang-r596125",
    notes:
      "Official Google AOSP clang-r596125 from android.googlesource.com (branch main-kernel), fetched with a sparse git checkout of that one directory.",
  },
  "llvm-23.1.7": {
    url: "https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.7/LLVM-23.1.7-Linux-X64.tar.xz",
    max_jobs: 2,
    default: true,
    notes: "Upstream LLVM 23.1.7 release. Make jobs are capped to stay inside runner memory.",
  },
  "llvm-slim-23.1.7": {
    url: "https://mirrors.edge.kernel.org/pub/tools/llvm/files/llvm-23.1.7-x86_64.tar.xz",
    max_jobs: 2,
    notes: "Slim LLVM 23.1.7 from kernel.org (smaller download, built for kernel use). Make jobs are capped like the upstream LLVM entry.",
  },
  "alchemist-llvm-23": {
    url: "https://github.com/nekoshirro/Alchemist-LLVM/releases/download/lto-20261105/Alchemist-LLVM-23-20261105.tar.xz",
    sha256: "b1ee424a42240ca381f8feea16e4d70c7e48d0a06e55f3463a77984901061c52",
    max_jobs: 2,
    notes:
      "Alchemist LLVM 23 (clang 23.0.1), release lto-20261105 from nekoshirro/Alchemist-LLVM. Pinned by SHA-256. Make jobs are capped like the other LLVM entries.",
  },
};

export const DEFAULT_RUNNER_POLICY = {
  disk_threshold_gib: 40,
  cleanup: {
    rm_cmd: "rmz",
    rmz_version: "3.2.0",
    testing: false,
    aggressive: {
      remove_android: true,
      remove_dotnet: true,
      remove_haskell: true,
      remove_tool_cache: true,
      remove_swap: false,
      remove_packages:
        "azure-cli google-cloud-cli microsoft-edge-stable google-chrome-stable firefox postgresql* temurin-* mysql* dotnet-sdk-*",
      remove_packages_one_command: true,
      remove_folders:
        "/usr/share/swift /usr/share/miniconda /usr/share/az* /usr/local/lib/node_modules /usr/local/share/chromium /usr/local/share/powershell /usr/local/julia /usr/local/aws-cli /usr/local/aws-sam-cli /usr/share/gradle",
    },
    light: {
      remove_android: false,
      remove_dotnet: true,
      remove_haskell: true,
      remove_tool_cache: false,
      remove_swap: false,
      rm_cmd: "rmz",
      rmz_version: "3.2.0",
      testing: false,
    },
  },
  swap: {
    size_gb: 20,
    enabled_when_lto_not: "none",
    swappiness: 100,
  },
};

export const DEFAULT_TECHPACK_SM8450: string[] = [
  "mmrm-driver",
  "audio-kernel",
  "camera-kernel",
  "cvp-kernel",
  "dataipa/drivers/platform/msm",
  "datarmnet/core",
  "datarmnet-ext/aps",
  "datarmnet-ext/offload",
  "datarmnet-ext/shs",
  "datarmnet-ext/perf",
  "datarmnet-ext/perf_tether",
  "datarmnet-ext/sch",
  "datarmnet-ext/wlan",
  "display-drivers/msm",
  "eva-kernel",
  "video-driver",
  "wlan/qcacld-3.0/.qca6490",
];

export const DEFAULT_DEVICES: Record<string, DeviceConfig> = {
  marble: {
    ARCH: "arm64",
    DEVICE_NAME_1: "marble",
    DEVICE_NAME_2: "marblein",
    KERNEL_NAME: "",
    DEFCONFIG_SINGLE: "marble_defconfig",
    GKI_FRAGMENTS: "vendor/waipio_GKI.config vendor/xiaomi_GKI.config vendor/marble_GKI.config",
    SUSFS_BRANCH: "gki-android12-5.10",
    ANYKERNEL_REPO: "https://github.com/osm0sis/AnyKernel3.git",
    ANYKERNEL_REF: "master",
    KBUILD_BUILD_USER: "marble",
    KBUILD_BUILD_HOST: "github-actions",
  },
};

export interface BuilderConfigState {
  sources: Record<string, KernelSource>;
  managers: Record<string, ManagerConfig>;
  patches: Record<"susfs" | "nomount", PatchSpec>;
  toolchains: Record<string, ToolchainConfig>;
  devices: Record<string, DeviceConfig>;
  runner: typeof DEFAULT_RUNNER_POLICY;
  techpackSm8450: string[];
}

export function createInitialConfigState(): BuilderConfigState {
  return {
    sources: structuredClone(DEFAULT_SOURCES),
    managers: structuredClone(DEFAULT_MANAGERS),
    patches: structuredClone(DEFAULT_PATCHES),
    toolchains: structuredClone(DEFAULT_TOOLCHAINS),
    devices: structuredClone(DEFAULT_DEVICES),
    runner: structuredClone(DEFAULT_RUNNER_POLICY),
    techpackSm8450: [...DEFAULT_TECHPACK_SM8450],
  };
}
