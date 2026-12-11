### AnyKernel3 Boot Backup Restore & Uninstall Script for Poco F5 / Redmi Note 12 Turbo.
# Flashes back the original boot image saved under /sdcard/<device>-kernel-backup/
# for the active slot, and removes builder-managed /data/adb/service.d/ scripts.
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

BLOCK=boot;
IS_SLOT_DEVICE=auto;
RAMDISK_COMPRESSION=auto;
PATCH_VBMETA_FLAG=auto;

. tools/ak3-core.sh;

restore_boot_backup() {
  local dev_name backup_base backup_dir candidate backup_img backup_bytes min_bytes
  local magic target_blk service_dir
  dev_name="$(sed -n "s/^device\.name1=['\"]*\([^'\"[:space:]]*\).*/\1/p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)"
  [ -n "$dev_name" ] || dev_name="marble"
  backup_base="${BACKUP_BASE_DIR:-/sdcard}"
  backup_dir="${backup_base}/${dev_name}-kernel-backup"
  min_bytes="${RESTORE_MIN_BYTES:-1048576}"

  backup_img=""
  for candidate in "${backup_dir}/boot-${dev_name}${SLOT:-}-"*.img "${backup_dir}/boot-${dev_name}${SLOT:-}.img"; do
    if [ -s "$candidate" ]; then
      backup_img="$candidate"
      break
    fi
  done

  ui_print " ";
  ui_print "Active slot: ${SLOT:-none}";
  if [ -z "$backup_img" ]; then
    abort "! No boot backup found for slot '${SLOT:-none}' in ${backup_dir}. Nothing was changed.";
  fi;

  backup_bytes="$(wc -c < "$backup_img" 2>/dev/null | tr -d '[:space:]')"
  case "$backup_bytes" in
    ''|*[!0-9]*) abort "! Could not determine size of ${backup_img}. Aborting." ;;
  esac
  if [ "$backup_bytes" -lt "$min_bytes" ]; then
    abort "! Backup image is too small (${backup_bytes} bytes < ${min_bytes}): ${backup_img}. Aborting.";
  fi;

  magic="$(dd if="$backup_img" bs=8 count=1 2>/dev/null | tr -cd 'A-Za-z!')"
  if [ "$magic" != "ANDROID!" ]; then
    abort "! Invalid Android boot image header in ${backup_img}. Aborting.";
  fi;

  target_blk="${BLOCK:-}"
  if [ -z "$target_blk" ] || [ "$target_blk" = "boot" ]; then
    for candidate in \
      "/dev/block/bootdevice/by-name/boot${SLOT:-}" \
      "/dev/block/by-name/boot${SLOT:-}"; do
      if [ -e "$candidate" ]; then
        target_blk="$candidate"
        break
      fi
    done
  fi;

  if [ -z "$target_blk" ] || { [ ! -b "$target_blk" ] && [ ! -c "$target_blk" ] && [ -z "${RESTORE_ALLOW_FILE_TARGET:-}" ]; }; then
    abort "! Boot block device not found (${target_blk:-unset}). Aborting.";
  fi;

  ui_print "Restoring boot backup:";
  ui_print "$backup_img";
  ui_print "Target partition: $target_blk";
  if ! dd if="$backup_img" of="$target_blk" bs=1048576 2>/dev/null; then
    if ! cat "$backup_img" > "$target_blk" 2>/dev/null; then
      abort "! Failed writing backup image to ${target_blk}.";
    fi;
  fi;
  sync 2>/dev/null || true;

  service_dir="${RESTORE_SERVICE_DIR:-/data/adb/service.d}"
  rm -f "${service_dir}/ntsync.sh" "${service_dir}/kb-tweaks.sh" 2>/dev/null || true;

  ui_print " ";
  ui_print "Boot image restored successfully!";
  ui_print "Cleaned up builder service.d scripts (if any).";
  ui_print "Reboot to return to your backed-up kernel.";
}

restore_boot_backup;
