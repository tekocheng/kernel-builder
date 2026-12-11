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

# _ak3_vol_ask <keybin> <timeout_s> <prompt_line> [note_line]
# Returns 0 on Vol+ (42), 1 on Vol- (41) or timeout.
_ak3_vol_ask() {
  local keybin="$1" timeout_s="$2" prompt="$3" note="${4:-}" rc1 rc2;
  ui_print " ";
  ui_print "# $prompt";
  [ -n "$note" ] && ui_print "# $note";
  while true; do
    timeout "$timeout_s" "$keybin" </dev/null; rc1=$?;
    case $rc1 in
      42|41) ;;
      *) return 1 ;;
    esac;
    timeout "$timeout_s" "$keybin" </dev/null; rc2=$?;
    case $rc2 in
      42|41) ;;
      *) return 1 ;;
    esac;
    [ "$rc1" = "$rc2" ] || continue;
    [ "$rc2" = "42" ] && return 0;
    return 1;
  done;
}

# handle_post_boot_tweaks
# Optional, 100% KMI-safe post-boot sysfs/sysctl tweaks installed to /data/adb/service.d/kb-tweaks.sh.
# Only offers tweaks that the flashing kernel actually compiled in (declared by extras/tweaks.env):
#   - MGLRU (CONFIG_LRU_GEN=y)
#   - TCP BBR default (CONFIG_TCP_CONG_BBR=y)
#   - ZRAM compressor algorithm (zstd / lz4)
# When this ZIP does NOT carry extras/tweaks.env, silently cleans up any leftover kb-tweaks.sh.
handle_post_boot_tweaks() {
  local service_dir target spec timeout_s keybin
  local has_mglru=0 has_bbr=0 has_zstd=0 has_lz4=0 avail=""
  local use_mglru=0 use_bbr=0 zram_algo="" summary="" tmp_out=""
  service_dir="${TWEAKS_SERVICE_DIR:-/data/adb/service.d}";
  target="${service_dir}/kb-tweaks.sh";
  spec="${AKHOME:-.}/extras/tweaks.env";

  if [ ! -f "$spec" ]; then
    if [ -f "$target" ]; then
      rm -f "$target" 2>/dev/null || true;
    fi;
    return 0;
  fi;

  has_mglru="$(sed -n 's/^HAS_MGLRU=\([01]\).*/\1/p' "$spec" 2>/dev/null | head -n1)";
  has_bbr="$(sed -n 's/^HAS_BBR=\([01]\).*/\1/p' "$spec" 2>/dev/null | head -n1)";
  has_zstd="$(sed -n 's/^HAS_ZSTD=\([01]\).*/\1/p' "$spec" 2>/dev/null | head -n1)";
  has_lz4="$(sed -n 's/^HAS_LZ4=\([01]\).*/\1/p' "$spec" 2>/dev/null | head -n1)";
  [ "$has_mglru" = "1" ] || has_mglru=0;
  [ "$has_bbr" = "1" ] || has_bbr=0;
  [ "$has_zstd" = "1" ] || has_zstd=0;
  [ "$has_lz4" = "1" ] || has_lz4=0;

  if [ "$has_mglru" = "0" ] && [ "$has_bbr" = "0" ] && [ "$has_zstd" = "0" ] && [ "$has_lz4" = "0" ]; then
    if [ -f "$target" ]; then
      rm -f "$target" 2>/dev/null || true;
    fi;
    return 0;
  fi;

  [ "$has_mglru" = "1" ] && avail="${avail:+${avail}, }MGLRU";
  [ "$has_bbr" = "1" ] && avail="${avail:+${avail}, }TCP BBR";
  if [ "$has_zstd" = "1" ] && [ "$has_lz4" = "1" ]; then
    avail="${avail:+${avail}, }ZRAM (zstd/lz4)";
  elif [ "$has_zstd" = "1" ]; then
    avail="${avail:+${avail}, }ZRAM (zstd)";
  elif [ "$has_lz4" = "1" ]; then
    avail="${avail:+${avail}, }ZRAM (lz4)";
  fi;

  timeout_s="${TWEAKS_KEY_TIMEOUT:-15}";
  keybin="${BIN:-${AKHOME:-.}/tools}/keycheck";
  if [ ! -x "$keybin" ]; then
    ui_print " ";
    ui_print "- No volume key support; skipping optional post-boot tweaks.";
    return 0;
  fi;

  if [ -f "$target" ]; then
    if ! _ak3_vol_ask "$keybin" "$timeout_s" \
        "Post-boot tweaks already installed ($target). Reconfigure?" \
        "Available: $avail | Vol+ = Reconfigure, Vol- = Keep current (${timeout_s}s = Keep)."; then
      ui_print "- Keeping existing post-boot tweaks ($target).";
      return 0;
    fi;
  else
    if ! _ak3_vol_ask "$keybin" "$timeout_s" \
        "Configure optional post-boot kernel tweaks (KMI-safe)?" \
        "Available: $avail | Vol+ = Configure, Vol- = Skip (${timeout_s}s = Skip)."; then
      ui_print "- Skipping optional post-boot tweaks.";
      return 0;
    fi;
  fi;

  if [ "$has_mglru" = "1" ]; then
    if _ak3_vol_ask "$keybin" "$timeout_s" \
        "Enable MGLRU (min_ttl_ms=1000) on boot?" \
        "Vol+ = Yes, Vol- = No (${timeout_s}s = No)."; then
      use_mglru=1;
      summary="${summary:+${summary}, }MGLRU";
      ui_print "- MGLRU: enabled";
    else
      ui_print "- MGLRU: skipped";
    fi;
  fi;

  if [ "$has_bbr" = "1" ]; then
    if _ak3_vol_ask "$keybin" "$timeout_s" \
        "Set default TCP congestion control to BBR on boot?" \
        "Vol+ = Yes, Vol- = No (${timeout_s}s = No)."; then
      use_bbr=1;
      summary="${summary:+${summary}, }BBR";
      ui_print "- TCP BBR: enabled";
    else
      ui_print "- TCP BBR: skipped";
    fi;
  fi;

  if [ "$has_zstd" = "1" ] && [ "$has_lz4" = "1" ]; then
    if _ak3_vol_ask "$keybin" "$timeout_s" \
        "Override ZRAM compression algorithm on boot?" \
        "Vol+ = Choose zstd/lz4, Vol- = Keep ROM default (${timeout_s}s = Default)."; then
      if _ak3_vol_ask "$keybin" "$timeout_s" \
          "Select ZRAM compressor:" \
          "Vol+ = zstd (higher compression), Vol- = lz4 (lower latency)."; then
        zram_algo="zstd";
      else
        zram_algo="lz4";
      fi;
      summary="${summary:+${summary}, }ZRAM=${zram_algo}";
      ui_print "- ZRAM compressor: $zram_algo";
    else
      ui_print "- ZRAM compressor: ROM default";
    fi;
  elif [ "$has_zstd" = "1" ]; then
    if _ak3_vol_ask "$keybin" "$timeout_s" \
        "Set ZRAM compression algorithm to zstd on boot?" \
        "Vol+ = Yes, Vol- = Keep ROM default (${timeout_s}s = Default)."; then
      zram_algo="zstd";
      summary="${summary:+${summary}, }ZRAM=zstd";
      ui_print "- ZRAM compressor: zstd";
    else
      ui_print "- ZRAM compressor: ROM default";
    fi;
  elif [ "$has_lz4" = "1" ]; then
    if _ak3_vol_ask "$keybin" "$timeout_s" \
        "Set ZRAM compression algorithm to lz4 on boot?" \
        "Vol+ = Yes, Vol- = Keep ROM default (${timeout_s}s = Default)."; then
      zram_algo="lz4";
      summary="${summary:+${summary}, }ZRAM=lz4";
      ui_print "- ZRAM compressor: lz4";
    else
      ui_print "- ZRAM compressor: ROM default";
    fi;
  fi;

  if [ "$use_mglru" = "0" ] && [ "$use_bbr" = "0" ] && [ -z "$zram_algo" ]; then
    rm -f "$target" 2>/dev/null || true;
    ui_print "- No post-boot tweaks selected; skipping $target.";
    return 0;
  fi;

  if [ "$service_dir" = "/data/adb/service.d" ] && [ ! -d "/data/adb" ]; then
    ui_print "- Warning: /data/adb not found (is /data decrypted and KernelSU/Magisk installed?). Skipping.";
    return 0;
  fi;

  tmp_out="${target}.tmp";
  if ! mkdir -p "$service_dir" 2>/dev/null; then
    ui_print "- Warning: could not create $service_dir (is /data decrypted?). Continuing.";
    return 0;
  fi;

  {
    printf '%s\n' '#!/system/bin/sh'
    printf '%s\n' '# managed-by: kernel-builder-tweaks'
    printf '%s\n' '# KMI-safe post-boot kernel tweaks generated by AnyKernel3.'
    printf '%s\n' 'i=0'
    printf '%s\n' 'while [ "$(getprop sys.boot_completed 2>/dev/null)" != "1" ] && [ "$i" -lt 60 ]; do'
    printf '%s\n' '  sleep 1'
    printf '%s\n' '  i=$((i + 1))'
    printf '%s\n' 'done'
    if [ "$use_mglru" = "1" ]; then
      printf '%s\n' 'if [ -w /sys/kernel/mm/lru_gen/enabled ]; then'
      printf '%s\n' '  echo y > /sys/kernel/mm/lru_gen/enabled 2>/dev/null || true'
      printf '%s\n' 'fi'
      printf '%s\n' 'if [ -w /sys/kernel/mm/lru_gen/min_ttl_ms ]; then'
      printf '%s\n' '  echo 1000 > /sys/kernel/mm/lru_gen/min_ttl_ms 2>/dev/null || true'
      printf '%s\n' 'fi'
    fi
    if [ "$use_bbr" = "1" ]; then
      printf '%s\n' 'if [ -r /proc/sys/net/ipv4/tcp_available_congestion_control ] && grep -qw bbr /proc/sys/net/ipv4/tcp_available_congestion_control 2>/dev/null; then'
      printf '%s\n' '  echo bbr > /proc/sys/net/ipv4/tcp_congestion_control 2>/dev/null || true'
      printf '%s\n' 'fi'
    fi
    if [ -n "$zram_algo" ]; then
      printf '%s\n' "TARGET_ZRAM_ALGO=\"${zram_algo}\""
      printf '%s\n' 'if [ -r /sys/block/zram0/comp_algorithm ] && grep -qw "$TARGET_ZRAM_ALGO" /sys/block/zram0/comp_algorithm 2>/dev/null; then'
      printf '%s\n' '  if ! grep -Fq "[${TARGET_ZRAM_ALGO}]" /sys/block/zram0/comp_algorithm 2>/dev/null; then'
      printf '%s\n' '    orig_size="$(cat /sys/block/zram0/disksize 2>/dev/null | tr -cd "0-9")"'
      printf '%s\n' '    if [ -n "$orig_size" ] && [ "$orig_size" -gt 0 ] 2>/dev/null && swapoff /dev/block/zram0 2>/dev/null; then'
      printf '%s\n' '      echo 1 > /sys/block/zram0/reset 2>/dev/null || true'
      printf '%s\n' '      echo "$TARGET_ZRAM_ALGO" > /sys/block/zram0/comp_algorithm 2>/dev/null || true'
      printf '%s\n' '      echo "$orig_size" > /sys/block/zram0/disksize 2>/dev/null || true'
      printf '%s\n' '      mkswap /dev/block/zram0 >/dev/null 2>&1 || true'
      printf '%s\n' '      swapon /dev/block/zram0 >/dev/null 2>&1 || true'
      printf '%s\n' '    fi'
      printf '%s\n' '  fi'
      printf '%s\n' 'fi'
    fi
  } > "$tmp_out" 2>/dev/null && mv -f "$tmp_out" "$target" 2>/dev/null && chmod 0755 "$target" 2>/dev/null && {
    ui_print "- Installed $target ($summary)";
    return 0;
  };
  rm -f "$tmp_out" 2>/dev/null || true;
  ui_print "- Warning: could not write $target (is /data decrypted?). Continuing.";
  return 0;
}
