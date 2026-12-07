export const ANYKERNEL_KERNEL_ONLY_TEMPLATE = `### Minimal AnyKernel3 installer for Poco F5 / Redmi Note 12 Turbo.
# Device names and kernel string are injected automatically during packaging.
# Important: these variables MUST be UPPERCASE—newer AnyKernel3 builds ignore
# lowercase ones (like block= or is_slot_device=) and fail to find the boot partition.
properties() { '
kernel.string=__KERNEL_STRING__
do.devicecheck=1
do.modules=0
do.systemless=1
do.cleanup=1
do.cleanuponabort=0
device.name1=__DEVICE_NAME_1__
device.name2=__DEVICE_NAME_2__
supported.versions=
supported.patchlevels=
supported.vendorpatchlevels=
'; } # end properties

# Boot partition setup. AnyKernel3 auto-detects the active slot (A/B) and boot block.
BLOCK=boot;
IS_SLOT_DEVICE=auto;
RAMDISK_COMPRESSION=auto;
PATCH_VBMETA_FLAG=auto;

# Keep this line: loads AnyKernel3 core helpers
. tools/ak3-core.sh;

# Kernel-only install: unpack boot image without touching the ramdisk.
split_boot;

# Save a quick backup of the old boot image before flashing. If /sdcard isn't
# writable from an app or recovery, just warn and keep going.
backup_current_boot() {
  local backup_dir="/sdcard/marble-kernel-backup"
  local stamp backup_img

  stamp="$(date +%Y%m%d-%H%M%S 2>/dev/null || date +%s)";
  backup_img="\${backup_dir}/boot-marble\${SLOT:-}-\${stamp}.img";

  ui_print " ";
  ui_print "Backing up current boot image...";
  if [ -s "$BOOTIMG" ] && mkdir -p "$backup_dir" 2>/dev/null && cp -f "$BOOTIMG" "$backup_img" 2>/dev/null; then
    ui_print "Backup saved to:";
    ui_print "$backup_img";
  else
    ui_print "Note: skipped backup (/sdcard isn't writable). Continuing flash.";
  fi;
}

backup_current_boot;
flash_boot;
`;

export const ANYKERNEL_PATCH_MENU_TEMPLATE = `### AnyKernel3 installer with a Volume-key KernelSU / SUSFS picker (Bouquet-style).
# The ZIP packs one stock Image + binary diffs in bs_patches/. Pick a variant with
# Volume keys, and every patched output is SHA-1 verified before flashing.
properties() { '
kernel.string=__KERNEL_STRING__
do.devicecheck=1
do.modules=0
do.systemless=1
do.cleanup=1
do.cleanuponabort=0
device.name1=__DEVICE_NAME_1__
device.name2=__DEVICE_NAME_2__
supported.versions=
supported.patchlevels=
supported.vendorpatchlevels=
'; } # end properties

# Boot variables MUST be UPPERCASE for modern AnyKernel3.
BLOCK=boot;
IS_SLOT_DEVICE=auto;
RAMDISK_COMPRESSION=auto;
PATCH_VBMETA_FLAG=auto;

# Keep this line: loads AnyKernel3 core helpers
. tools/ak3-core.sh;

# Kernel-only install without touching the ramdisk.
split_boot;

# SHA1_STOCK & menu entries are generated automatically during build.
[ -f $AKHOME/bs_patches/sha1.env ] || abort "! Missing bs_patches/sha1.env";
. $AKHOME/bs_patches/sha1.env;

KEYCODE_UP=42;
KEYCODE_DOWN=41;
KEY_TIMEOUT=20;

sha1() { $BIN/magiskboot sha1 "$1"; }

# Ask a Yes/No prompt via Volume keys.
# Vol+ = Yes (0), Vol- = No (1). If nothing is pressed for 20s (e.g. app flash),
# default to No so it doesn't hang and safely flashes the stock kernel.
ask_yes_no() {
  local rc1 rc2;

  ui_print " ";
  while [ $# != 0 ]; do
    ui_print "# $1";
    shift;
  done;
  ui_print "#";
  ui_print "# Vol+ = Yes, Vol- = No (auto-No after \${KEY_TIMEOUT}s).";
  while true; do
    # Wait for a key press and release event
    timeout $KEY_TIMEOUT $BIN/keycheck </dev/null; rc1=$?;
    case $rc1 in
      $KEYCODE_UP|$KEYCODE_DOWN) ;;
      *) ui_print "- Timed out. Picking No."; return 1;;
    esac;
    timeout $KEY_TIMEOUT $BIN/keycheck </dev/null; rc2=$?;
    [ "$rc1" = "$rc2" ] || continue;
    if [ "$rc2" = "$KEYCODE_UP" ]; then
      ui_print "- Selected Yes.";
      return 0;
    fi;
    ui_print "- Selected No.";
    return 1;
  done;
}

# Apply binary diff and verify SHA-1 before & after
apply_patch() {
  local img=$1 from=$2 to=$3 patch=$4 now;

  now=$(sha1 $img);
  [ "$now" = "$to" ] && return 0;
  [ "$now" = "$from" ] || abort "! $(basename $img) doesn't match the bundled stock Image.";
  $BIN/hpatchz -f $img $patch $img.new >/dev/null 2>&1 || abort "! hpatchz failed on $(basename $patch).";
  mv -f $img.new $img;
  [ "$(sha1 $img)" = "$to" ] || abort "! Patched Image checksum mismatch.";
}

# Walk through every manager bundled in bs_patches/managers.txt
pick_manager() {
  local key display sha_m sha_s;

  [ -f $AKHOME/bs_patches/managers.txt ] || return 1;

  ui_print " ";
  ui_print "Managers bundled in this ZIP:";
  while IFS=';' read -r key display sha_m sha_s; do
    [ -n "$key" ] || continue;
    if [ "$sha_s" != "-" ]; then
      ui_print " - $display (SUSFS option available)";
    else
      ui_print " - $display";
    fi;
  done < $AKHOME/bs_patches/managers.txt;
  ui_print " - Stock (plain) if all managers are skipped.";
  ui_print "Vol- to skip to the next option; Vol+ to select.";

  while IFS=';' read -r key display sha_m sha_s; do
    [ -n "$key" ] || continue;
    [ -f $AKHOME/bs_patches/$key.p ] || continue;
    if ask_yes_no \\
        "Install kernel with $display?" \\
        "Vol- to skip. Choosing No for all installs the stock kernel."; then
      use_patch=$AKHOME/bs_patches/$key.p;
      target_sha1=$sha_m;
      if [ "$sha_s" != "-" ] && [ -f $AKHOME/bs_patches/$key-susfs.p ] && ask_yes_no \\
          "Include SUSFS with $display?" \\
          "Vol- for $display without SUSFS."; then
        use_patch=$AKHOME/bs_patches/$key-susfs.p;
        target_sha1=$sha_s;
      fi;
      return 0;
    fi;
  done < $AKHOME/bs_patches/managers.txt;
  return 1;
}

# Back up the old boot image before overwriting (best-effort)
backup_current_boot() {
  local backup_dir="/sdcard/marble-kernel-backup"
  local stamp backup_img

  stamp="$(date +%Y%m%d-%H%M%S 2>/dev/null || date +%s)";
  backup_img="\${backup_dir}/boot-marble\${SLOT:-}-\${stamp}.img";

  ui_print " ";
  ui_print "Backing up current boot image...";
  if [ -s "$BOOTIMG" ] && mkdir -p "$backup_dir" 2>/dev/null && cp -f "$BOOTIMG" "$backup_img" 2>/dev/null; then
    ui_print "Backup saved to:";
    ui_print "$backup_img";
  else
    ui_print "Note: skipped backup (/sdcard isn't writable). Continuing flash.";
  fi;
}

[ -s $AKHOME/Image ] || abort "! Kernel Image not found.";
[ "$(sha1 $AKHOME/Image)" = "$SHA1_STOCK" ] || abort "! Stock kernel Image is corrupt!";

use_patch=;
target_sha1=;
pick_manager || true;

if [ "$use_patch" ]; then
  ui_print " ";
  ui_print "- Patching kernel image...";
  apply_patch $AKHOME/Image $SHA1_STOCK $target_sha1 $use_patch;
fi;
rm -rf $AKHOME/bs_patches;

backup_current_boot;
flash_boot;
`;

export function shellSingleQuotedValue(value: string): string {
  return value.replace(/'/g, "'\\''");
}

export function renderAnyKernelScript(params: {
  style: "kernel-only" | "patch-menu";
  kernelString: string;
  deviceName1: string;
  deviceName2: string;
}): string {
  const template =
    params.style === "patch-menu" ? ANYKERNEL_PATCH_MENU_TEMPLATE : ANYKERNEL_KERNEL_ONLY_TEMPLATE;

  const values: Record<string, string> = {
    __KERNEL_STRING__: shellSingleQuotedValue(params.kernelString),
    __DEVICE_NAME_1__: shellSingleQuotedValue(params.deviceName1),
    __DEVICE_NAME_2__: shellSingleQuotedValue(params.deviceName2),
  };

  const rendered = template.replace(
    /__KERNEL_STRING__|__DEVICE_NAME_1__|__DEVICE_NAME_2__/g,
    (match) => values[match]
  );

  if (/__[A-Z_0-9]+__/.test(rendered)) {
    throw new Error("Unexpanded AnyKernel template placeholder remains");
  }
  return rendered;
}
