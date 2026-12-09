# Shared AnyKernel3 helpers (inlined into anykernel.sh by scripts/render_ak3.py).
#
# Keep a copy of the current boot image before replacing it. If a non-empty
# backup for the active slot already exists, skip creating another backup so the
# original clean boot image is preserved and internal storage is not filled up.
backup_current_boot() {
  local dev_name backup_dir existing candidate stamp backup_img

  dev_name="$(sed -n "s/^device\.name1=['\"]*\([^'\"[:space:]]*\).*/\1/p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)"
  [ -n "$dev_name" ] || dev_name="marble"
  backup_dir="${BACKUP_BASE_DIR:-/sdcard}/${dev_name}-kernel-backup"

  existing=""
  for candidate in "${backup_dir}/boot-${dev_name}${SLOT:-}-"*.img "${backup_dir}/boot-${dev_name}${SLOT:-}.img"; do
    if [ -s "$candidate" ]; then
      existing="$candidate"
      break
    fi
  done

  ui_print " ";
  if [ -n "$existing" ]; then
    ui_print "Existing boot backup found, skipping backup:";
    ui_print "$existing";
    return 0;
  fi;

  stamp="$(date +%Y%m%d-%H%M%S 2>/dev/null || date +%s)";
  backup_img="${backup_dir}/boot-${dev_name}${SLOT:-}-${stamp}.img";

  ui_print "Backing up current boot image...";
  if [ -s "$BOOTIMG" ] && mkdir -p "$backup_dir" 2>/dev/null && cp -f "$BOOTIMG" "$backup_img" 2>/dev/null; then
    ui_print "Backup saved:";
    ui_print "$backup_img";
  else
    ui_print "Warning: boot backup was not saved (is /sdcard mounted?). Continuing.";
  fi;
}

extract_kernel_ver() {
  local target="$1" raw=""
  [ -s "$target" ] || return 0
  raw="$(strings "$target" 2>/dev/null | sed -n 's/.*Linux version \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*[^ ]*\).*/\1/p' | head -n1)"
  if [ -z "$raw" ]; then
    raw="$(gzip -dc "$target" 2>/dev/null | strings 2>/dev/null | sed -n 's/.*Linux version \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*[^ ]*\).*/\1/p' | head -n1)"
  fi
  if [ -z "$raw" ]; then
    raw="$(grep -a 'Linux version [0-9]' "$target" 2>/dev/null | sed -n 's/.*Linux version \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*[^ ]*\).*/\1/p' | head -n1)"
  fi
  [ -n "$raw" ] && printf '%s\n' "$raw"
}

show_flash_info() {
  local old_kimg="" new_kimg="" old_ver="" new_ver="" old_mm="" new_mm="" c
  local split_dir="${SPLITIMG:-${AKHOME:-.}/split_img}"
  for c in "${split_dir}/kernel" "${split_dir}/"*-kernel; do
    if [ -s "$c" ]; then old_kimg="$c"; break; fi
  done
  for c in "${AKHOME:-.}/Image" "${AKHOME:-.}/Image.gz" "${AKHOME:-.}/Image.gz-dtb"; do
    if [ -s "$c" ]; then new_kimg="$c"; break; fi
  done
  old_ver="$(extract_kernel_ver "$old_kimg")"
  new_ver="$(extract_kernel_ver "$new_kimg")"
  ui_print " ";
  ui_print "Active slot: ${SLOT:-none}";
  [ -n "$old_ver" ] && ui_print "Current kernel: $old_ver";
  [ -n "$new_ver" ] && ui_print "Flashing kernel: $new_ver";
  if [ -n "$old_ver" ] && [ -n "$new_ver" ]; then
    old_mm="$(printf '%s' "$old_ver" | awk -F. '{print $1"."$2}')"
    new_mm="$(printf '%s' "$new_ver" | awk -F. '{print $1"."$2}')"
    if [ -n "$old_mm" ] && [ -n "$new_mm" ] && [ "$old_mm" != "$new_mm" ]; then
      ui_print " ";
      ui_print "WARNING: Kernel major version changed ($old_mm -> $new_mm)!";
      ui_print "Make sure this kernel ZIP matches your installed ROM.";
    fi
  fi
}
