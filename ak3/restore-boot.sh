### AnyKernel3 Kernel Restore / Uninstall Package.
# Generated automatically on first install from the device's original kernel.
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

split_boot;
flash_boot;

# Clean up builder-managed post-boot scripts and flashed-kernel markers so reinstalling later starts fresh.
_kb_dev="$(sed -n "s/^device\.name1=['\"]*\([^'\"[:space:]]*\).*/\1/p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)";
[ -n "$_kb_dev" ] || _kb_dev="marble";
_kb_svc="${RESTORE_SERVICE_DIR:-/data/adb/service.d}";
_kb_adb="${KB_ADB_DIR:-/data/adb}";
if [ -f "${_kb_svc}/ntsync.sh" ] && { grep -q '^# managed-by: kernel-builder-ntsync' "${_kb_svc}/ntsync.sh" 2>/dev/null || grep -q 'chmod 0666 /dev/ntsync' "${_kb_svc}/ntsync.sh" 2>/dev/null; }; then
  rm -f "${_kb_svc}/ntsync.sh" 2>/dev/null || true;
fi;
if [ -f "${_kb_svc}/kb-tweaks.sh" ] && grep -q '^# managed-by: kernel-builder-tweaks' "${_kb_svc}/kb-tweaks.sh" 2>/dev/null; then
  rm -f "${_kb_svc}/kb-tweaks.sh" 2>/dev/null || true;
fi;
rm -f "${_kb_adb}/.kb-last-flashed${SLOT:-}.sha1" 2>/dev/null || true;
for _kb_base in "${BACKUP_BASE_DIR:-}" /data/media/0 /sdcard /storage/emulated/0; do
  [ -n "$_kb_base" ] || continue
  rm -f "${_kb_base}/${_kb_dev}-kernel-backup/.last-flashed${SLOT:-}.sha1" 2>/dev/null || true;
done;

ui_print " ";
ui_print "Original kernel restored successfully!";
ui_print "Cleaned up builder service.d scripts (if any).";
