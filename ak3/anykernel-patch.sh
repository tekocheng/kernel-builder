### AnyKernel3 installer with a KernelSU / SUSFS menu (Bouquet style).
# The ZIP carries one stock Image plus binary diffs in bs_patches/. Volume keys
# choose which diff is applied, and every result is checked against a SHA-1
# from bs_patches/sha1.env, so a damaged or mismatched image is never flashed.
# Device names and the kernel string are filled in at package time.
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

# boot shell variables. Names must be UPPERCASE for current AnyKernel3.
BLOCK=boot;
IS_SLOT_DEVICE=auto;
RAMDISK_COMPRESSION=auto;
PATCH_VBMETA_FLAG=auto;

# import functions/variables and setup patching - see for reference (DO NOT REMOVE)
. tools/ak3-core.sh;

# Kernel-only install: unpack the boot image but leave its ramdisk untouched.
split_boot;

# SHA1_STOCK is written by the builder. bs_patches/managers.txt lists the menu entries.
[ -f "$AKHOME/bs_patches/sha1.env" ] || abort "! Missing bs_patches/sha1.env";
. "$AKHOME/bs_patches/sha1.env";

KEYCODE_UP=42;
KEYCODE_DOWN=41;
KEY_TIMEOUT=20;

sha1() {
  local sum="";
  [ -x "$BIN/magiskboot" ] || return 1;
  sum="$("$BIN/magiskboot" sha1 "$1" 2>/dev/null | tr -d '\r\n')";
  case "$sum" in
    *[!0-9a-fA-F]*|"") return 1 ;;
  esac;
  [ "${#sum}" -eq 40 ] || return 1;
  printf '%s\n' "$sum";
}

# ask_yes_no "<line>" ["<line>" ...]
# Vol+ returns 0 (yes). Vol- returns 1 (no). No key within KEY_TIMEOUT seconds
# also returns 1, so an install from an app without key input flashes the
# plain kernel instead of hanging.
ask_yes_no() {
  local rc1 rc2;

  if [ ! -x "$BIN/keycheck" ]; then
    ui_print "- No volume key support; using No.";
    return 1;
  fi;
  ui_print " ";
  while [ $# != 0 ]; do
    ui_print "# $1";
    shift;
  done;
  ui_print "#";
  ui_print "# Vol+ = Yes, Vol- = No (no key in ${KEY_TIMEOUT}s = No).";
  while true; do
    # The first call reads the key press, the second one the key release.
    timeout "$KEY_TIMEOUT" "$BIN/keycheck" </dev/null; rc1=$?;
    case $rc1 in
      $KEYCODE_UP|$KEYCODE_DOWN) ;;
      *) ui_print "- No key pressed. Using No."; return 1;;
    esac;
    timeout "$KEY_TIMEOUT" "$BIN/keycheck" </dev/null; rc2=$?;
    case $rc2 in
      $KEYCODE_UP|$KEYCODE_DOWN) ;;
      *) ui_print "- No key release detected. Using No."; return 1;;
    esac;
    [ "$rc1" = "$rc2" ] || continue;
    if [ "$rc2" = "$KEYCODE_UP" ]; then
      ui_print "- You chose Yes.";
      return 0;
    fi;
    ui_print "- You chose No.";
    return 1;
  done;
}

# apply_patch <image> <from sha1> <to sha1> <patch>
apply_patch() {
  local img="$1" from="$2" to="$3" patch="$4" now patched;

  now="$(sha1 "$img")";
  [ -n "$from" ] && [ -n "$to" ] && [ -n "$now" ] || abort "! Invalid SHA-1 checksum parameters for $(basename "$img").";
  [ "$now" = "$to" ] && return 0;
  [ "$now" = "$from" ] || abort "! $(basename "$img") does not match the expected stock image.";
  "$BIN/hpatchz" -f "$img" "$patch" "$img.new" >/dev/null 2>&1 || abort "! hpatchz failed on $(basename "$patch").";
  mv -f "$img.new" "$img" || abort "! Failed to replace $(basename "$img").";
  patched="$(sha1 "$img")";
  [ -n "$patched" ] && [ "$patched" = "$to" ] || abort "! Patched image checksum mismatch.";
}

# pick_manager: ask about each manager in bs_patches/managers.txt, in order.
# Line format: key;display name;sha1 of the manager image;sha1 of the SUSFS image or -
# The first Yes wins, then SUSFS is offered when a SUSFS patch exists for it.
# Sets use_patch and target_sha1. Returns 1 when every answer was No.
pick_manager() {
  local key display sha_m sha_s;

  [ -f "$AKHOME/bs_patches/managers.txt" ] || return 1;

  # Show the exact manager variants that were packaged into this ZIP. The list
  # is generated from successfully built variants, not from the global config.
  ui_print " ";
  ui_print "Manager variants included in this ZIP:";
  while IFS=';' read -r key display sha_m sha_s; do
    [ -n "$key" ] || continue;
    if [ "$sha_s" != "-" ]; then
      ui_print " - $display (SUSFS available)";
    else
      ui_print " - $display";
    fi;
  done < "$AKHOME/bs_patches/managers.txt";
  ui_print " - Stock (no root manager) is used if all are skipped.";
  ui_print "Vol- skips to the next manager; Vol+ selects the current manager.";

  while IFS=';' read -r key display sha_m sha_s; do
    [ -n "$key" ] || continue;
    [ -f "$AKHOME/bs_patches/$key.p" ] || continue;
    if ask_yes_no \
        "Install the kernel with $display built in?" \
        "Vol- moves on. No to every choice installs the plain kernel."; then
      use_patch="$AKHOME/bs_patches/$key.p";
      target_sha1="$sha_m";
      AK3_SELECTED_VARIANT="$display";
      if [ "$sha_s" != "-" ] && [ -f "$AKHOME/bs_patches/$key-susfs.p" ] && ask_yes_no \
          "Add SUSFS on top of $display?" \
          "Vol- keeps $display without SUSFS."; then
        use_patch="$AKHOME/bs_patches/$key-susfs.p";
        target_sha1="$sha_s";
        AK3_SELECTED_VARIANT="${display} + SUSFS";
      fi;
      return 0;
    fi;
  done < "$AKHOME/bs_patches/managers.txt";
  return 1;
}

# @include common.sh

[ -s "$AKHOME/Image" ] || abort "! Missing Image.";
[ -n "${SHA1_STOCK:-}" ] || abort "! Missing SHA1_STOCK in bs_patches/sha1.env.";
[ "$(sha1 "$AKHOME/Image")" = "$SHA1_STOCK" ] || abort "! Kernel image is corrupted!";

show_flash_info;
check_ksu_lkm_compat "menu";

use_patch=;
target_sha1=;
AK3_SELECTED_VARIANT="Stock (no root manager)";
if [ "${AK3_KSU_LKM_COMPAT:-0}" = "1" ]; then
  AK3_SELECTED_VARIANT="Stock (existing KernelSU LKM)";
  if [ -x "$BIN/keycheck" ]; then
    ui_print " ";
    ui_print "# Existing compatible KernelSU LKM detected.";
    ui_print "# Vol+ = Keep KernelSU LKM (Stock), Vol- = Uninstall LKM & pick built-in manager.";
    _ak3_vol_read "$BIN/keycheck" "$KEY_TIMEOUT";
    if [ $? -eq 1 ]; then
      ui_print "- Uninstalling existing KernelSU LKM to switch to built-in manager...";
      _rd="${SPLITIMG:-${AKHOME:-.}/split_img}/ramdisk.cpio";
      _wc="${AKHOME:-.}/.ak3_ramdisk_work.cpio";
      _comp="$(_ak3_ramdisk_open "$_rd" "$_wc" "$BIN/magiskboot" 2>/dev/null || true)";
      if [ -s "$_wc" ] && _ak3_uninstall_ksu_lkm "$BIN/magiskboot" "$_wc" && _ak3_ramdisk_save "$_wc" "$_rd" "$_comp" "$BIN/magiskboot"; then
        rm -f "$_wc" "${_wc}.in" "${_wc}.out" "${_wc}.init";
        AK3_KSU_LKM_COMPAT=0;
        AK3_KSU_LKM_STATUS="uninstalled_user_choice";
        AK3_SELECTED_VARIANT="Stock (no root manager)";
        pick_manager || true;
      else
        rm -f "$_wc" "${_wc}.in" "${_wc}.out" "${_wc}.init";
        abort "! Failed to uninstall KernelSU LKM!";
      fi;
    fi;
  fi;
else
  pick_manager || true;
fi;

if [ -n "$use_patch" ]; then
  if [ "${AK3_MAGISK_DETECTED:-0}" = "1" ]; then
    ui_print " ";
    ui_print "- Warning: Magisk detected in ramdisk!";
    ui_print "- Using Magisk and KernelSU at the same time is not recommended.";
  fi;
  ui_print " ";
  ui_print "- Patching kernel image...";
  apply_patch "$AKHOME/Image" "$SHA1_STOCK" "$target_sha1" "$use_patch";
fi;
rm -rf "$AKHOME/bs_patches";

backup_current_boot;
flash_boot;
record_flashed_kernel_marker;
handle_ntsync_boot_script;
handle_post_boot_tweaks;
write_flash_log;
