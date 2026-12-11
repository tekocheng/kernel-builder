# Shared AnyKernel3 helpers (inlined into anykernel.sh by scripts/render_ak3.py).
#
# Keep a copy of the current boot image before replacing it. If a non-empty
# backup for the active slot already exists, skip creating another backup so the
# original clean boot image is preserved and internal storage is not filled up.
backup_current_boot() {
  local dev_name backup_base backup_dir existing candidate stamp backup_img
  local boot_bytes boot_kb need_kb avail_kb check_dir

  dev_name="$(sed -n "s/^device\.name1=['\"]*\([^'\"[:space:]]*\).*/\1/p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)"
  [ -n "$dev_name" ] || dev_name="marble"
  backup_base="${BACKUP_BASE_DIR:-/sdcard}"
  backup_dir="${backup_base}/${dev_name}-kernel-backup"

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
    ui_print "Restore: fastboot flash boot${SLOT:-} $existing";
    return 0;
  fi;

  if [ ! -s "$BOOTIMG" ]; then
    ui_print "Warning: boot backup skipped (boot image unavailable). Continuing.";
    return 0;
  fi;

  boot_bytes="$(wc -c < "$BOOTIMG" 2>/dev/null | tr -d '[:space:]')"
  case "$boot_bytes" in
    ''|*[!0-9]*) boot_kb=65536 ;;
    *) boot_kb=$(( (boot_bytes + 1023) / 1024 )) ;;
  esac
  if [ -n "${BACKUP_MIN_FREE_KB:-}" ]; then
    need_kb="$BACKUP_MIN_FREE_KB"
  else
    need_kb=$(( boot_kb + 16384 ))
  fi

  check_dir="$backup_dir"
  [ -d "$check_dir" ] || check_dir="$backup_base"
  if [ -d "$check_dir" ] && command -v df >/dev/null 2>&1; then
    avail_kb="$(df -k "$check_dir" 2>/dev/null | awk 'NR>1 {for(i=NF;i>=1;i--) if($i ~ /%$/ && (i-1)>=1) {v=$(i-1); break}} END {if (v ~ /^[0-9]+$/) print v}')"
    case "$avail_kb" in
      ''|*[!0-9]*) ;;
      *)
        if [ "$avail_kb" -lt "$need_kb" ]; then
          ui_print "Warning: low free space on ${backup_base} ($((avail_kb / 1024)) MiB free, need ~$((need_kb / 1024)) MiB); skipping boot backup.";
          return 0;
        fi;
        ;;
    esac
  fi

  stamp="$(date +%Y%m%d-%H%M%S 2>/dev/null || date +%s)";
  backup_img="${backup_dir}/boot-${dev_name}${SLOT:-}-${stamp}.img";

  ui_print "Backing up current boot image...";
  if mkdir -p "$backup_dir" 2>/dev/null && cp -f "$BOOTIMG" "${backup_img}.tmp" 2>/dev/null && mv -f "${backup_img}.tmp" "$backup_img" 2>/dev/null; then
    ui_print "Backup saved:";
    ui_print "$backup_img";
    ui_print "Restore: fastboot flash boot${SLOT:-} $backup_img";
  else
    rm -f "${backup_img}.tmp" 2>/dev/null || true
    ui_print "Warning: boot backup was not saved (is ${backup_base} mounted?). Continuing.";
  fi;
}

extract_kernel_ver() {
  local target="$1" raw=""
  [ -s "$target" ] || return 0
  if command -v strings >/dev/null 2>&1; then
    raw="$(strings "$target" 2>/dev/null | sed -n 's/.*Linux version \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*[^ ]*\).*/\1/p' | head -n1)"
    if [ -z "$raw" ]; then
      raw="$(gzip -dc "$target" 2>/dev/null | strings 2>/dev/null | sed -n 's/.*Linux version \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*[^ ]*\).*/\1/p' | head -n1)"
    fi
  fi
  if [ -z "$raw" ]; then
    raw="$(tr '\0' '\n' < "$target" 2>/dev/null | sed -n 's/.*Linux version \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*[^ ]*\).*/\1/p' | head -n1)"
  fi
  if [ -z "$raw" ]; then
    raw="$(gzip -dc "$target" 2>/dev/null | tr '\0' '\n' 2>/dev/null | sed -n 's/.*Linux version \([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*[^ ]*\).*/\1/p' | head -n1)"
  fi
  [ -n "$raw" ] && printf '%s\n' "$raw"
}

show_flash_info() {
  local old_kimg="" new_kimg="" old_ver="" new_ver="" old_mm="" new_mm="" img_bytes="" img_mib="" c
  local split_dir="${SPLITIMG:-${AKHOME:-.}/split_img}"
  for c in "${split_dir}/kernel" "${split_dir}/"*-kernel; do
    if [ -s "$c" ]; then old_kimg="$c"; break; fi
  done
  for c in "${AKHOME:-.}/Image" "${AKHOME:-.}/Image.gz" "${AKHOME:-.}/Image.gz-dtb"; do
    if [ -s "$c" ]; then new_kimg="$c"; break; fi
  done
  old_ver="$(extract_kernel_ver "$old_kimg")"
  new_ver="$(extract_kernel_ver "$new_kimg")"
  if [ -s "$new_kimg" ]; then
    img_bytes="$(wc -c < "$new_kimg" 2>/dev/null | tr -d '[:space:]')"
    case "$img_bytes" in
      ''|*[!0-9]*) ;;
      *) img_mib="$(awk -v b="$img_bytes" 'BEGIN { printf "%.2f MiB", b / 1048576 }')" ;;
    esac
  fi
  ui_print " ";
  ui_print "Active slot: ${SLOT:-none}";
  [ -n "$old_ver" ] && ui_print "Current kernel: $old_ver";
  [ -n "$new_ver" ] && ui_print "Flashing kernel: $new_ver";
  [ -n "$img_mib" ] && ui_print "Kernel image size: $img_mib";
  if [ -n "$old_ver" ] && [ -n "$new_ver" ]; then
    old_mm="$(printf '%s' "$old_ver" | awk -F. '{print $1"."$2}')"
    new_mm="$(printf '%s' "$new_ver" | awk -F. '{print $1"."$2}')"
    if [ -n "$old_mm" ] && [ -n "$new_mm" ] && [ "$old_mm" != "$new_mm" ]; then
      ui_print " ";
      ui_print "WARNING: Kernel major version changed ($old_mm -> $new_mm)!";
      ui_print "Make sure this kernel ZIP matches your installed ROM.";
      confirm_major_change "$old_mm" "$new_mm" || abort "! Aborted: kernel $new_mm does not match installed kernel $old_mm. Nothing was flashed.";
    fi
  fi
}

# confirm_major_change <old major.minor> <new major.minor>
# Flashing a different kernel series (e.g. 5.10 -> 6.6) on the wrong ROM almost always bootloops, so it needs an
# explicit Vol+ confirmation. Vol-, no key within MAJOR_KEY_TIMEOUT seconds, or a flasher without key input
# (no tools/keycheck) all return 1 and abort the install. A one-shot override file allows key-less flashers:
#   touch /sdcard/ak3-allow-major-change   (deleted again after it is used)
confirm_major_change() {
  local old_mm="$1" new_mm="$2" override timeout_s rc1 rc2 keybin;
  override="${MAJOR_OVERRIDE_FILE:-/sdcard/ak3-allow-major-change}";
  timeout_s="${MAJOR_KEY_TIMEOUT:-15}";
  if [ -f "$override" ]; then
    rm -f "$override" 2>/dev/null || true;
    ui_print "- Override file found: allowing $old_mm -> $new_mm once.";
    return 0;
  fi;
  keybin="${BIN:-${AKHOME:-.}/tools}/keycheck";
  if [ ! -x "$keybin" ]; then
    ui_print "- No volume key support in this flasher.";
    ui_print "- To force it: touch $override and flash again.";
    return 1;
  fi;
  ui_print " ";
  ui_print "# Flash kernel $new_mm over $old_mm anyway?";
  ui_print "# Vol+ = Yes, Vol- = No (no key in ${timeout_s}s = No).";
  while true; do
    timeout "$timeout_s" "$keybin" </dev/null; rc1=$?;
    case $rc1 in
      42|41) ;;
      *)
        ui_print "- No key pressed. Aborting.";
        ui_print "- To force without volume keys: touch $override and flash again.";
        return 1;;
    esac;
    timeout "$timeout_s" "$keybin" </dev/null; rc2=$?;
    case $rc2 in
      42|41) ;;
      *)
        ui_print "- No key release detected. Aborting.";
        ui_print "- To force without volume keys: touch $override and flash again.";
        return 1;;
    esac;
    [ "$rc1" = "$rc2" ] || continue;
    if [ "$rc2" = "42" ]; then
      ui_print "- Confirmed. Continuing with $new_mm.";
      return 0;
    fi;
    ui_print "- You chose No.";
    return 1;
  done;
}

# handle_ntsync_boot_script
# When this ZIP carries extras/ntsync.sh (kernel built with CONFIG_NTSYNC=y):
# - If /data/adb/service.d/ntsync.sh is already installed, refresh it quietly without prompting.
# - Otherwise ask via Vol+/Vol- whether to install /data/adb/service.d/ntsync.sh (chmod 0666 /dev/ntsync
#   on boot for Winlator/Wine).
# When this ZIP does NOT carry extras/ntsync.sh (kernel built without NTSYNC), silently remove any
# leftover /data/adb/service.d/ntsync.sh so switching to a non-NTSYNC kernel leaves /data/adb clean.
handle_ntsync_boot_script() {
  local service_dir target src dev_node timeout_s keybin rc1 rc2;
  service_dir="${NTSYNC_SERVICE_DIR:-/data/adb/service.d}";
  target="${service_dir}/ntsync.sh";
  src="${AKHOME:-.}/extras/ntsync.sh";
  dev_node="${NTSYNC_DEV_NODE:-/dev/ntsync}";

  if [ ! -f "$src" ]; then
    if [ -f "$target" ]; then
      rm -f "$target" 2>/dev/null || true;
    fi;
    return 0;
  fi;

  if [ -f "$target" ]; then
    ui_print " ";
    if cp -f "$src" "$target" 2>/dev/null && chmod 0755 "$target" 2>/dev/null; then
      ui_print "- NTSYNC boot script already installed; updated $target";
      if [ -e "$dev_node" ]; then
        chmod 0666 "$dev_node" 2>/dev/null || true;
      fi;
    else
      ui_print "- NTSYNC boot script already installed ($target); skipping prompt.";
    fi;
    return 0;
  fi;

  timeout_s="${NTSYNC_KEY_TIMEOUT:-15}";
  keybin="${BIN:-${AKHOME:-.}/tools}/keycheck";
  if [ ! -x "$keybin" ]; then
    ui_print " ";
    ui_print "- No volume key support; skipping optional NTSYNC boot script.";
    return 0;
  fi;

  ui_print " ";
  ui_print "# Install NTSYNC auto-permission boot script?";
  ui_print "# Notes:";
  ui_print "# Installs $target (chmod 0666 /dev/ntsync on boot)";
  ui_print "# so Winlator / Wine apps can access /dev/ntsync without root.";
  ui_print "#";
  ui_print "# Vol+ = Yes, Vol- = No (no key in ${timeout_s}s = No).";
  while true; do
    timeout "$timeout_s" "$keybin" </dev/null; rc1=$?;
    case $rc1 in
      42|41) ;;
      *)
        ui_print "- No key pressed. Skipping NTSYNC boot script.";
        return 0;;
    esac;
    timeout "$timeout_s" "$keybin" </dev/null; rc2=$?;
    case $rc2 in
      42|41) ;;
      *)
        ui_print "- No key release detected. Skipping NTSYNC boot script.";
        return 0;;
    esac;
    [ "$rc1" = "$rc2" ] || continue;
    if [ "$rc2" = "42" ]; then
      ui_print "- You chose Yes.";
      if [ "$service_dir" = "/data/adb/service.d" ] && [ ! -d "/data/adb" ]; then
        ui_print "- Warning: /data/adb not found (is /data decrypted and KernelSU/Magisk installed?). Skipping.";
        return 0;
      fi;
      if mkdir -p "$service_dir" 2>/dev/null && cp -f "$src" "$target" 2>/dev/null && chmod 0755 "$target" 2>/dev/null; then
        ui_print "- Installed $target";
        if [ -e "$dev_node" ]; then
          chmod 0666 "$dev_node" 2>/dev/null || true;
        fi;
      else
        ui_print "- Warning: could not write $target (is /data decrypted?). Continuing.";
      fi;
      return 0;
    fi;
    ui_print "- You chose No. Skipping NTSYNC boot script.";
    return 0;
  done;
}
