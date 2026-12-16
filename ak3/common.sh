# Shared AnyKernel3 helpers (inlined into anykernel.sh by scripts/render_ak3.py).
#
# Pure-POSIX sh + gzip DEFLATE ZIP writer (zero external zip/7za binaries required).
_ak3_u16le() {
  printf "\\$(printf '%03o' $(( $1 & 255 )))\\$(printf '%03o' $(( ($1 >> 8) & 255 )))"
}

_ak3_u32le() {
  printf "\\$(printf '%03o' $(( $1 & 255 )))\\$(printf '%03o' $(( ($1 >> 8) & 255 )))\\$(printf '%03o' $(( ($1 >> 16) & 255 )))\\$(printf '%03o' $(( ($1 >> 24) & 255 )))"
}

_ak3_extract_kernel_banner() {
  local target="$1" raw=""
  [ -s "$target" ] || return 0
  if command -v strings >/dev/null 2>&1; then
    raw="$(strings "$target" 2>/dev/null | grep -a -m1 'Linux version [0-9]')"
    if [ -z "$raw" ]; then
      raw="$(gzip -dc "$target" 2>/dev/null | strings 2>/dev/null | grep -a -m1 'Linux version [0-9]')"
    fi
  fi
  if [ -z "$raw" ]; then
    raw="$(tr '\0' '\n' < "$target" 2>/dev/null | grep -a -m1 'Linux version [0-9]')"
  fi
  if [ -z "$raw" ]; then
    raw="$(gzip -dc "$target" 2>/dev/null | tr '\0' '\n' 2>/dev/null | grep -a -m1 'Linux version [0-9]')"
  fi
  if [ -n "$raw" ]; then
    printf '%s\n' "$raw"
  fi
  return 0
}

_ak3_is_volatile_mount() {
  local probe="$1" fs=""
  [ -r /proc/mounts ] || return 1
  fs="$(awk -v p="$probe" '
    {
      mp = $2
      if (mp == "/" || p == mp || substr(p, 1, length(mp) + 1) == mp "/") {
        if (length(mp) > best_len) { best_len = length(mp); best_fs = $3 }
      }
    }
    END { print best_fs }
  ' /proc/mounts 2>/dev/null || true)"
  case "$fs" in
    tmpfs|rootfs|ramfs) return 0 ;;
  esac
  return 1
}

_ak3_backup_base_dir() {
  local d=""
  if [ -n "${BACKUP_BASE_DIR:-}" ]; then
    printf '%s\n' "$BACKUP_BASE_DIR"
    return 0
  fi
  for d in /data/media/0 /sdcard /storage/emulated/0; do
    [ -d "$d" ] || continue
    if _ak3_is_volatile_mount "$d" && [ ! -d "$d/Android" ] && [ ! -d "$d/Download" ]; then
      continue
    fi
    if [ -w "$d" ]; then
      printf '%s\n' "$d"
      return 0
    fi
  done
  return 1
}

_ak3_is_managed_script() {
  local f="$1" kind="$2"
  [ -f "$f" ] || return 1
  grep -q "^# managed-by: kernel-builder-${kind}" "$f" 2>/dev/null && return 0
  if [ "$kind" = "ntsync" ]; then
    grep -q 'chmod 0666 /dev/ntsync' "$f" 2>/dev/null && return 0
  fi
  return 1
}

_ak3_sha1_file() {
  local f="$1" mb="${BIN:-${AKHOME:-.}/tools}/magiskboot" out=""
  [ -s "$f" ] || return 1
  if [ -x "$mb" ]; then
    out="$("$mb" sha1 "$f" 2>/dev/null | awk '{print $1; exit}')"
    case "$out" in
      [0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]*)
        printf '%s\n' "$out"
        return 0
        ;;
    esac
  fi
  if command -v sha1sum >/dev/null 2>&1; then
    sha1sum "$f" 2>/dev/null | awk '{print $1; exit}'
  elif command -v sha1 >/dev/null 2>&1; then
    sha1 "$f" 2>/dev/null | awk '{print $1; exit}'
  else
    return 1
  fi
}

_ak3_slot_key() {
  printf '%s' "${SLOT:-}" | tr -cd 'A-Za-z0-9_'
}

# Returns 0 when the currently installed kernel in split_img is already from this builder.
_ak3_is_our_kernel() {
  local old_kimg="$1" backup_dir="$2" cur_sha="" slot_key="" log_file="" marker_file="" id_file="" identity="" banner=""
  [ -s "$old_kimg" ] || return 1

  cur_sha="$(_ak3_sha1_file "$old_kimg" 2>/dev/null || true)"
  if [ -n "$cur_sha" ]; then
    slot_key="$(_ak3_slot_key)"
    log_file="${backup_dir}/last-flash.log"
    if [ -s "$log_file" ]; then
      if grep -Fxq "flashed_sha1${slot_key}=${cur_sha}" "$log_file" 2>/dev/null || \
         grep -Fxq "flashed_sha1${slot_key}_dec=${cur_sha}" "$log_file" 2>/dev/null; then
        return 0
      fi
    fi
    # Read-only legacy fallback so the first upgrade from older builds still detects our kernel
    # before record_flashed_kernel_marker silently cleans up those legacy marker files.
    for marker_file in \
      "${backup_dir}/.last-flashed${SLOT:-}.sha1" \
      "${KB_ADB_DIR:-/data/adb}/.kb-last-flashed${SLOT:-}.sha1"; do
      if [ -s "$marker_file" ] && grep -Fxq "$cur_sha" "$marker_file" 2>/dev/null; then
        return 0
      fi
    done
  fi

  id_file="${AKHOME:-.}/extras/restore/builder-identity.txt"
  if [ -s "$id_file" ]; then
    identity="$(tr -d '\r\n' < "$id_file" 2>/dev/null || true)"
    if [ -n "$identity" ]; then
      banner="$(_ak3_extract_kernel_banner "$old_kimg")"
      case "$banner" in
        *"(${identity})"*) return 0 ;;
      esac
    fi
  fi
  return 1
}

# Build a self-contained, directly-flashable AnyKernel3 restore ZIP from the original kernel image.
_ak3_build_restore_zip() {
  local old_kimg="$1" dest_zip="$2" restore_dir="${AKHOME:-.}/extras/restore" tools_dir="${BIN:-${AKHOME:-.}/tools}"
  local work_dir="" cd_file="" gz_file="" tr_file="" crc_file="" usz_file=""
  local offset=0 count=0 cd_sz=0 final_sz=0 img_entry="Image" tool_f="" tool_name=""
  local have_bb=0 have_mb=0
  [ -s "$old_kimg" ] || return 1
  [ -s "${restore_dir}/anykernel.sh" ] || return 1
  [ -s "${restore_dir}/META-INF/com/google/android/update-binary" ] || return 1
  [ -s "${restore_dir}/META-INF/com/google/android/updater-script" ] || return 1
  [ -s "${tools_dir}/ak3-core.sh" ] || return 1

  work_dir="${dest_zip}.work"
  rm -rf "$work_dir" "${dest_zip}.tmp" 2>/dev/null || true
  mkdir -p "$work_dir" 2>/dev/null || return 1
  cd_file="${work_dir}/cd.bin"
  gz_file="${work_dir}/cur.gz"
  tr_file="${work_dir}/tr.bin"
  crc_file="${work_dir}/crc.bin"
  usz_file="${work_dir}/usz.bin"
  : > "${dest_zip}.tmp" || { rm -rf "$work_dir"; return 1; }
  : > "$cd_file" || { rm -rf "$work_dir" "${dest_zip}.tmp"; return 1; }

  _ak3_zip_add() {
    local src="$1" name="$2" mode="$3" gz_sz=0 comp_sz=0 name_len=0 expected_sz=0 actual_sz=0
    [ -f "$src" ] || return 1
    (GZIP="" gzip -n -c < "$src" > "$gz_file" 2>/dev/null) || (GZIP="" gzip -c < "$src" > "$gz_file" 2>/dev/null) || return 1
    gz_sz="$(wc -c < "$gz_file" 2>/dev/null | tr -d '[:space:]')"
    case "$gz_sz" in
      ''|*[!0-9]*) rm -f "$gz_file"; return 1 ;;
    esac
    [ "$gz_sz" -ge 18 ] || { rm -f "$gz_file"; return 1; }
    comp_sz=$(( gz_sz - 18 ))
    name_len="${#name}"
    tail -c 8 "$gz_file" > "$tr_file" 2>/dev/null || { rm -f "$gz_file"; return 1; }
    head -c 4 "$tr_file" > "$crc_file" 2>/dev/null || { rm -f "$gz_file"; return 1; }
    tail -c 4 "$tr_file" > "$usz_file" 2>/dev/null || { rm -f "$gz_file"; return 1; }

    {
      printf '\120\113\003\004\024\000\000\000\010\000\000\000\041\134' &&
      cat "$crc_file" &&
      _ak3_u32le "$comp_sz" &&
      cat "$usz_file" &&
      _ak3_u16le "$name_len" &&
      printf '\000\000' &&
      printf '%s' "$name"
    } >> "${dest_zip}.tmp" || { rm -f "$gz_file"; return 1; }
    if [ "$comp_sz" -gt 0 ]; then
      tail -c +11 "$gz_file" | head -c "$comp_sz" >> "${dest_zip}.tmp" || { rm -f "$gz_file"; return 1; }
    fi
    rm -f "$gz_file" 2>/dev/null || true

    expected_sz=$(( offset + 30 + name_len + comp_sz ))
    actual_sz="$(wc -c < "${dest_zip}.tmp" 2>/dev/null | tr -d '[:space:]')"
    if [ "$actual_sz" != "$expected_sz" ]; then
      return 1
    fi

    {
      printf '\120\113\001\002\024\003\024\000\000\000\010\000\000\000\041\134' &&
      cat "$crc_file" &&
      _ak3_u32le "$comp_sz" &&
      cat "$usz_file" &&
      _ak3_u16le "$name_len" &&
      printf '\000\000\000\000\000\000\000\000' &&
      if [ "$mode" = "755" ]; then
        printf '\000\000\355\201'
      else
        printf '\000\000\244\201'
      fi &&
      _ak3_u32le "$offset" &&
      printf '%s' "$name"
    } >> "$cd_file" || return 1

    offset="$expected_sz"
    count=$(( count + 1 ))
    return 0
  }

  if gzip -t "$old_kimg" 2>/dev/null; then
    img_entry="Image.gz"
  fi

  _ak3_zip_add "${restore_dir}/META-INF/com/google/android/update-binary" "META-INF/com/google/android/update-binary" "755" || { rm -rf "$work_dir" "${dest_zip}.tmp"; return 1; }
  _ak3_zip_add "${restore_dir}/META-INF/com/google/android/updater-script" "META-INF/com/google/android/updater-script" "644" || { rm -rf "$work_dir" "${dest_zip}.tmp"; return 1; }
  _ak3_zip_add "${restore_dir}/anykernel.sh" "anykernel.sh" "755" || { rm -rf "$work_dir" "${dest_zip}.tmp"; return 1; }
  _ak3_zip_add "${tools_dir}/ak3-core.sh" "tools/ak3-core.sh" "755" || { rm -rf "$work_dir" "${dest_zip}.tmp"; return 1; }
  for tool_f in "${tools_dir}/busybox"* "${tools_dir}/magiskboot"*; do
    [ -f "$tool_f" ] || continue
    tool_name="${tool_f##*/}"
    case "$tool_name" in
      busybox*) have_bb=1 ;;
      magiskboot*) have_mb=1 ;;
    esac
    _ak3_zip_add "$tool_f" "tools/${tool_name}" "755" || { rm -rf "$work_dir" "${dest_zip}.tmp"; return 1; }
  done
  if [ "$have_bb" = "0" ] || [ "$have_mb" = "0" ]; then
    rm -rf "$work_dir" "${dest_zip}.tmp"
    return 1
  fi
  _ak3_zip_add "$old_kimg" "$img_entry" "644" || { rm -rf "$work_dir" "${dest_zip}.tmp"; return 1; }

  cd_sz="$(wc -c < "$cd_file" 2>/dev/null | tr -d '[:space:]')"
  case "$cd_sz" in
    ''|*[!0-9]*) rm -rf "$work_dir" "${dest_zip}.tmp"; return 1 ;;
  esac
  {
    cat "$cd_file" &&
    printf '\120\113\005\006\000\000\000\000' &&
    _ak3_u16le "$count" &&
    _ak3_u16le "$count" &&
    _ak3_u32le "$cd_sz" &&
    _ak3_u32le "$offset" &&
    printf '\000\000'
  } >> "${dest_zip}.tmp" || { rm -rf "$work_dir" "${dest_zip}.tmp"; return 1; }

  final_sz="$(wc -c < "${dest_zip}.tmp" 2>/dev/null | tr -d '[:space:]')"
  if [ "$final_sz" != "$(( offset + cd_sz + 22 ))" ]; then
    rm -rf "$work_dir" "${dest_zip}.tmp"
    return 1
  fi
  if command -v unzip >/dev/null 2>&1; then
    if ! unzip -tq "${dest_zip}.tmp" >/dev/null 2>&1; then
      rm -rf "$work_dir" "${dest_zip}.tmp"
      return 1
    fi
  fi

  rm -rf "$work_dir" 2>/dev/null || true
  mv -f "${dest_zip}.tmp" "$dest_zip" 2>/dev/null || { rm -f "${dest_zip}.tmp"; return 1; }
  sync 2>/dev/null || true
  return 0
}

# Record SHA-1 of the kernel image we just flashed (both raw and decompressed if gzipped)
# inside <backup_dir>/last-flash.log (keeping /data/adb clean with zero standalone .sha1 files),
# and silently clean up any legacy .kb-last-flashed*.sha1 / .last-flashed*.sha1 marker files.
record_flashed_kernel_marker() {
  local dev_name backup_base="" backup_dir="" new_kimg="" raw_sha="" dec_sha="" raw_tmp="" c=""
  local slot_key="" log_file="" tmp_log="" old_m=""
  AK3_FLASHED_SHA1_RAW=""
  AK3_FLASHED_SHA1_DEC=""

  # Silently remove any legacy marker files from /data/adb left by older builds.
  for old_m in "${KB_ADB_DIR:-/data/adb}"/.kb-last-flashed*.sha1; do
    [ -e "$old_m" ] && rm -f "$old_m" 2>/dev/null || true
  done

  dev_name="$(sed -n "s/^device\.name1=['\"]*\([^'\"[:space:]]*\).*/\1/p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)"
  [ -n "$dev_name" ] || dev_name="marble"
  for c in "${AKHOME:-.}/Image" "${AKHOME:-.}/Image.gz" "${AKHOME:-.}/Image.gz-dtb"; do
    if [ -s "$c" ]; then new_kimg="$c"; break; fi
  done
  [ -s "$new_kimg" ] || return 0
  raw_sha="$(_ak3_sha1_file "$new_kimg" 2>/dev/null || true)"
  if gzip -t "$new_kimg" 2>/dev/null; then
    raw_tmp="${AKHOME:-.}/.kb-kimg-dec.tmp"
    if gzip -dc "$new_kimg" > "$raw_tmp" 2>/dev/null && [ -s "$raw_tmp" ]; then
      dec_sha="$(_ak3_sha1_file "$raw_tmp" 2>/dev/null || true)"
    fi
    rm -f "$raw_tmp" 2>/dev/null || true
  fi
  [ -n "$raw_sha" ] || [ -n "$dec_sha" ] || return 0
  AK3_FLASHED_SHA1_RAW="$raw_sha"
  [ -n "$dec_sha" ] && [ "$dec_sha" != "$raw_sha" ] && AK3_FLASHED_SHA1_DEC="$dec_sha"

  if type _ak3_backup_base_dir >/dev/null 2>&1; then
    backup_base="$(_ak3_backup_base_dir 2>/dev/null || true)"
  else
    backup_base="${BACKUP_BASE_DIR:-/sdcard}"
  fi
  [ -n "$backup_base" ] || return 0

  backup_dir="${backup_base}/${dev_name}-kernel-backup"
  for old_m in "${backup_dir}"/.last-flashed*.sha1; do
    [ -e "$old_m" ] && rm -f "$old_m" 2>/dev/null || true
  done

  mkdir -p "$backup_dir" 2>/dev/null || return 0
  slot_key="$(_ak3_slot_key)"
  log_file="${backup_dir}/last-flash.log"
  tmp_log="${log_file}.sha.tmp"
  if {
    if [ -s "$log_file" ]; then
      awk -v k1="flashed_sha1${slot_key}" -v k2="flashed_sha1${slot_key}_dec" '
        {
          eq = index($0, "=")
          if (eq > 0) {
            k = substr($0, 1, eq - 1)
            if (k == k1 || k == k2) next
          }
          print
        }
      ' "$log_file" 2>/dev/null || true
    fi
    if [ -n "$AK3_FLASHED_SHA1_RAW" ]; then
      printf 'flashed_sha1%s=%s\n' "$slot_key" "$AK3_FLASHED_SHA1_RAW"
    fi
    if [ -n "$AK3_FLASHED_SHA1_DEC" ]; then
      printf 'flashed_sha1%s_dec=%s\n' "$slot_key" "$AK3_FLASHED_SHA1_DEC"
    fi
  } > "$tmp_log" 2>/dev/null && mv -f "$tmp_log" "$log_file" 2>/dev/null; then
    return 0
  fi
  rm -f "$tmp_log" 2>/dev/null || true
  return 0
}

# Clean up stale temporary files left by interrupted flashes and cap timestamped
# backups per slot while ALWAYS preserving the earliest original stock backup.
_ak3_cleanup_backup_dir() {
  local backup_dir="$1" dev_name="$2" keep_file="${3:-}"
  local max_keep="${AK3_MAX_BACKUPS_PER_SLOT:-2}" f="" stamp="" list="" total=0 idx=0 keep_from=0 _stamp="" path=""
  [ -d "$backup_dir" ] || return 0

  for f in \
    "${backup_dir}/restore-kernel-"*.zip.tmp \
    "${backup_dir}/boot-"*.img.tmp \
    "${backup_dir}/last-flash.log.tmp" \
    "${backup_dir}/last-flash.log.sha.tmp" \
    "${backup_dir}/kb-check.sh.tmp"; do
    if [ -e "$f" ]; then
      rm -f "$f" 2>/dev/null || true
    fi
  done
  for f in "${backup_dir}/restore-kernel-"*.zip.work; do
    if [ -d "$f" ]; then
      rm -rf "$f" 2>/dev/null || true
    fi
  done

  case "$max_keep" in
    ''|0|*[!0-9]*) max_keep=2 ;;
  esac

  list="$(
    for f in \
      "${backup_dir}/restore-kernel-${dev_name}${SLOT:-}-"[0-9]*.zip \
      "${backup_dir}/boot-${dev_name}${SLOT:-}-"[0-9]*.img; do
      [ -f "$f" ] || continue
      stamp="$(printf '%s\n' "${f##*/}" | sed -n 's/.*-\([0-9][0-9]*-[0-9][0-9]*\)\.[^.]*$/\1/p')"
      [ -n "$stamp" ] || stamp="$(printf '%s\n' "${f##*/}" | sed -n 's/.*-\([0-9][0-9]*\)\.[^.]*$/\1/p')"
      [ -n "$stamp" ] || stamp="0"
      printf '%s %s\n' "$stamp" "$f"
    done | sort 2>/dev/null || true
  )"
  [ -n "$list" ] || return 0

  total="$(printf '%s\n' "$list" | awk 'END { print NR }')"
  case "$total" in
    ''|*[!0-9]*) return 0 ;;
  esac
  [ "$total" -gt "$max_keep" ] || return 0

  keep_from=$(( total - max_keep + 2 ))
  idx=0
  printf '%s\n' "$list" | while read -r _stamp path; do
    idx=$(( idx + 1 ))
    [ -n "$path" ] || continue
    if [ "$idx" -eq 1 ] || [ "$idx" -ge "$keep_from" ]; then
      continue
    fi
    if [ -n "$keep_file" ] && [ "$path" = "$keep_file" ]; then
      continue
    fi
    rm -f "$path" 2>/dev/null || true
  done
  return 0
}

# Automatically back up the device's original kernel as a flashable restore .zip on FIRST install.
# Skips automatically when the device is already running our builder's kernel or when a backup
# for the active slot already exists.
backup_current_boot() {
  local dev_name backup_base="" backup_dir existing candidate stamp backup_zip backup_img
  local split_dir old_kimg="" src_bytes src_kb need_kb avail_kb check_dir

  dev_name="$(sed -n "s/^device\.name1=['\"]*\([^'\"[:space:]]*\).*/\1/p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)"
  [ -n "$dev_name" ] || dev_name="marble"
  if type _ak3_backup_base_dir >/dev/null 2>&1; then
    backup_base="$(_ak3_backup_base_dir 2>/dev/null || true)"
  else
    backup_base="${BACKUP_BASE_DIR:-/sdcard}"
  fi
  if [ -z "$backup_base" ]; then
    AK3_BACKUP_STATUS="skipped (storage unmounted)"
    ui_print " ";
    ui_print "Warning: persistent internal storage not mounted (is /data decrypted?); skipping boot backup.";
    return 0;
  fi;
  backup_dir="${backup_base}/${dev_name}-kernel-backup"
  split_dir="${SPLITIMG:-${AKHOME:-.}/split_img}"

  if [ -d "$backup_dir" ] && type _ak3_cleanup_backup_dir >/dev/null 2>&1; then
    _ak3_cleanup_backup_dir "$backup_dir" "$dev_name" || true
  fi

  for candidate in "${split_dir}/kernel" "${split_dir}/"*-kernel; do
    if [ -s "$candidate" ]; then old_kimg="$candidate"; break; fi
  done

  ui_print " ";
  if [ -s "$old_kimg" ] && type _ak3_is_our_kernel >/dev/null 2>&1 && _ak3_is_our_kernel "$old_kimg" "$backup_dir"; then
    AK3_BACKUP_STATUS="skipped (already our kernel)"
    ui_print "Current kernel is already from this builder; skipping backup.";
    return 0;
  fi;

  existing=""
  for candidate in \
    "${backup_dir}/restore-kernel-${dev_name}${SLOT:-}-"*.zip \
    "${backup_dir}/boot-${dev_name}${SLOT:-}-"*.img \
    "${backup_dir}/boot-${dev_name}${SLOT:-}.img"; do
    if [ -s "$candidate" ]; then
      existing="$candidate"
      break
    fi
  done

  if [ -n "$existing" ]; then
    AK3_BACKUP_STATUS="existing (${existing})"
    ui_print "Existing restore backup found, skipping backup:";
    ui_print "$existing";
    case "$existing" in
      *.zip) ui_print "Restore: flash this ZIP in Recovery or a kernel flasher." ;;
      *) ui_print "Restore: fastboot flash boot${SLOT:-} $existing" ;;
    esac
    return 0;
  fi;

  if [ ! -s "$old_kimg" ] && [ ! -s "${BOOTIMG:-}" ]; then
    AK3_BACKUP_STATUS="skipped (boot unavailable)"
    ui_print "Warning: kernel backup skipped (boot image unavailable). Continuing.";
    return 0;
  fi;

  src_bytes="$(wc -c < "${old_kimg:-$BOOTIMG}" 2>/dev/null | tr -d '[:space:]')"
  case "$src_bytes" in
    ''|*[!0-9]*) src_kb=65536 ;;
    *) src_kb=$(( (src_bytes + 1023) / 1024 )) ;;
  esac
  if [ -n "${BACKUP_MIN_FREE_KB:-}" ]; then
    need_kb="$BACKUP_MIN_FREE_KB"
  else
    need_kb=$(( src_kb * 2 + 16384 ))
  fi

  check_dir="$backup_dir"
  [ -d "$check_dir" ] || check_dir="$backup_base"
  if [ -d "$check_dir" ] && command -v df >/dev/null 2>&1; then
    avail_kb="$(df -k "$check_dir" 2>/dev/null | awk 'NR>1 {for(i=NF;i>=1;i--) if($i ~ /%$/ && (i-1)>=1) {v=$(i-1); break}} END {if (v ~ /^[0-9]+$/) print v}')"
    case "$avail_kb" in
      ''|*[!0-9]*) ;;
      *)
        if [ "$avail_kb" -lt "$need_kb" ]; then
          AK3_BACKUP_STATUS="skipped (low free space)"
          ui_print "Warning: low free space on ${backup_base} ($((avail_kb / 1024)) MiB free, need ~$((need_kb / 1024)) MiB); skipping boot backup.";
          return 0;
        fi;
        ;;
    esac
  fi

  stamp="$(date +%Y%m%d-%H%M%S 2>/dev/null || date +%s)";

  # Preferred: build a self-contained flashable restore .zip (like Melt/Bouquet).
  if [ -s "$old_kimg" ] && [ -s "${AKHOME:-.}/extras/restore/anykernel.sh" ] && type _ak3_build_restore_zip >/dev/null 2>&1; then
    backup_zip="${backup_dir}/restore-kernel-${dev_name}${SLOT:-}-${stamp}.zip";
    ui_print "First install detected: creating flashable restore ZIP...";
    if mkdir -p "$backup_dir" 2>/dev/null && _ak3_build_restore_zip "$old_kimg" "$backup_zip"; then
      AK3_BACKUP_STATUS="saved (${backup_zip})"
      if type _ak3_cleanup_backup_dir >/dev/null 2>&1; then
        _ak3_cleanup_backup_dir "$backup_dir" "$dev_name" "$backup_zip" || true
      fi
      ui_print "Restore ZIP saved:";
      ui_print "$backup_zip";
      ui_print "Flash this ZIP in Recovery or a kernel flasher to restore your original kernel.";
      return 0;
    else
      rm -f "${backup_zip}.tmp" 2>/dev/null || true
      rm -rf "${backup_zip}.work" 2>/dev/null || true
      ui_print "Warning: could not build restore ZIP; falling back to raw boot.img backup.";
    fi;
  fi;

  # Fallback: raw boot.img copy when restore template or split kernel is unavailable.
  if [ ! -s "${BOOTIMG:-}" ]; then
    AK3_BACKUP_STATUS="skipped (boot unavailable)"
    ui_print "Warning: boot backup skipped (boot image unavailable). Continuing.";
    return 0;
  fi;
  backup_img="${backup_dir}/boot-${dev_name}${SLOT:-}-${stamp}.img";
  ui_print "Backing up current boot image...";
  if mkdir -p "$backup_dir" 2>/dev/null && cp -f "$BOOTIMG" "${backup_img}.tmp" 2>/dev/null && mv -f "${backup_img}.tmp" "$backup_img" 2>/dev/null; then
    AK3_BACKUP_STATUS="saved (${backup_img})"
    if type _ak3_cleanup_backup_dir >/dev/null 2>&1; then
      _ak3_cleanup_backup_dir "$backup_dir" "$dev_name" "$backup_img" || true
    fi
    ui_print "Backup saved:";
    ui_print "$backup_img";
    ui_print "Restore: fastboot flash boot${SLOT:-} $backup_img";
  else
    rm -f "${backup_img}.tmp" 2>/dev/null || true
    AK3_BACKUP_STATUS="failed (write error)"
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
  if [ -n "$raw" ]; then
    printf '%s\n' "$raw"
  fi
  return 0
}

show_flash_info() {
  local old_kimg="" new_kimg="" old_ver="" new_ver="" old_mm="" new_mm="" img_bytes="" img_mib="" c
  local dev_name="" dev_prop="" android_ver="" rom_id="" backup_base="" backup_dir="" install_mode=""
  local split_dir="${SPLITIMG:-${AKHOME:-.}/split_img}"
  for c in "${split_dir}/kernel" "${split_dir}/"*-kernel; do
    if [ -s "$c" ]; then old_kimg="$c"; break; fi
  done
  for c in "${AKHOME:-.}/Image" "${AKHOME:-.}/Image.gz" "${AKHOME:-.}/Image.gz-dtb"; do
    if [ -s "$c" ]; then new_kimg="$c"; break; fi
  done
  old_ver="$(extract_kernel_ver "$old_kimg")"
  if [ -z "$old_ver" ] && command -v getprop >/dev/null 2>&1; then
    if [ "$(getprop sys.boot_completed 2>/dev/null | tr -d '\r\n')" = "1" ]; then
      old_ver="$(uname -r 2>/dev/null | tr -d '\r\n' || true)"
    fi
  fi
  new_ver="$(extract_kernel_ver "$new_kimg")"
  AK3_OLD_VER="$old_ver"
  if [ -s "$new_kimg" ]; then
    img_bytes="$(wc -c < "$new_kimg" 2>/dev/null | tr -d '[:space:]')"
    case "$img_bytes" in
      ''|*[!0-9]*) ;;
      *) img_mib="$(awk -v b="$img_bytes" 'BEGIN { printf "%.2f MiB", b / 1048576 }')" ;;
    esac
  fi

  dev_name="$(sed -n "s/^device\.name1=['\"]*\([^'\"[:space:]]*\).*/\1/p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)"
  if command -v getprop >/dev/null 2>&1; then
    dev_prop="$(getprop ro.product.device 2>/dev/null | tr -d '\r\n' || true)"
    [ -n "$dev_prop" ] || dev_prop="$(getprop ro.product.vendor.device 2>/dev/null | tr -d '\r\n' || true)"
    android_ver="$(getprop ro.build.version.release 2>/dev/null | tr -d '\r\n' || true)"
    rom_id="$(getprop ro.build.display.id 2>/dev/null | tr -d '\r\n' | cut -c1-64 || true)"
  fi
  [ -n "$dev_prop" ] || dev_prop="$dev_name"

  if [ -s "$old_kimg" ] && type _ak3_is_our_kernel >/dev/null 2>&1; then
    if type _ak3_backup_base_dir >/dev/null 2>&1; then
      backup_base="$(_ak3_backup_base_dir 2>/dev/null || true)"
    else
      backup_base="${BACKUP_BASE_DIR:-/sdcard}"
    fi
    backup_dir="${backup_base:-/sdcard}/${dev_name:-marble}-kernel-backup"
    if _ak3_is_our_kernel "$old_kimg" "$backup_dir"; then
      install_mode="upgrade (builder kernel detected)"
    else
      install_mode="first install (stock/other kernel)"
    fi
  fi

  ui_print " ";
  if [ -n "$dev_prop" ] && [ -n "$android_ver" ]; then
    ui_print "Device: ${dev_prop} | Android ${android_ver}";
  elif [ -n "$dev_prop" ]; then
    ui_print "Device: ${dev_prop}";
  elif [ -n "$android_ver" ]; then
    ui_print "Android: ${android_ver}";
  fi
  if [ -n "$rom_id" ]; then
    ui_print "ROM: ${rom_id}";
  fi
  ui_print "Active slot: ${SLOT:-none}";
  if [ -n "$install_mode" ]; then
    ui_print "Install mode: ${install_mode}";
  fi
  if [ -n "$old_ver" ]; then
    ui_print "Current kernel: $old_ver";
  fi
  if [ -n "$new_ver" ]; then
    ui_print "Flashing kernel: $new_ver";
  fi
  if [ -n "$img_mib" ]; then
    ui_print "Kernel image size: $img_mib";
  fi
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
  return 0
}

# confirm_major_change <old major.minor> <new major.minor>
# Flashing a different kernel series (e.g. 5.10 -> 6.6) on the wrong ROM almost always bootloops, so it needs an
# explicit Vol+ confirmation. Vol-, no key within MAJOR_KEY_TIMEOUT seconds, or a flasher without key input
# (no tools/keycheck) all return 1 and abort the install. A one-shot override file allows key-less flashers:
#   touch /sdcard/ak3-allow-major-change   (deleted again after it is used)
confirm_major_change() {
  local old_mm="$1" new_mm="$2" override timeout_s rc1 rc2 keybin cand base_dir="";
  override="${MAJOR_OVERRIDE_FILE:-}";
  timeout_s="${MAJOR_KEY_TIMEOUT:-15}";
  if [ -n "$override" ]; then
    if [ -f "$override" ]; then
      rm -f "$override" 2>/dev/null || true;
      ui_print "- Override file found: allowing $old_mm -> $new_mm once.";
      return 0;
    fi;
  else
    if type _ak3_backup_base_dir >/dev/null 2>&1; then
      base_dir="$(_ak3_backup_base_dir 2>/dev/null || true)";
    else
      base_dir="${BACKUP_BASE_DIR:-/sdcard}";
    fi;
    for cand in "${base_dir:+${base_dir}/ak3-allow-major-change}" /data/media/0/ak3-allow-major-change /sdcard/ak3-allow-major-change; do
      if [ -n "$cand" ] && [ -f "$cand" ]; then
        rm -f "$cand" 2>/dev/null || true;
        ui_print "- Override file found: allowing $old_mm -> $new_mm once.";
        return 0;
      fi;
    done;
    override="${base_dir:-/sdcard}/ak3-allow-major-change";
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
    if _ak3_is_managed_script "$target" ntsync; then
      rm -f "$target" 2>/dev/null || true;
      AK3_NTSYNC_STATUS="not-bundled (removed stale)"
    else
      AK3_NTSYNC_STATUS="not-bundled"
    fi;
    return 0;
  fi;

  if [ -f "$target" ]; then
    ui_print " ";
    if ! _ak3_is_managed_script "$target" ntsync; then
      AK3_NTSYNC_STATUS="custom-untouched"
      ui_print "- Custom $target detected; leaving untouched.";
      return 0;
    fi;
    if cp -f "$src" "$target" 2>/dev/null && chmod 0755 "$target" 2>/dev/null; then
      AK3_NTSYNC_STATUS="updated"
      ui_print "- NTSYNC boot script already installed; updated $target";
      if [ -e "$dev_node" ]; then
        chmod 0666 "$dev_node" 2>/dev/null || true;
      fi;
    else
      AK3_NTSYNC_STATUS="existing"
      ui_print "- NTSYNC boot script already installed ($target); skipping prompt.";
    fi;
    return 0;
  fi;

  if [ "$service_dir" = "/data/adb/service.d" ] && [ ! -d "/data/adb" ]; then
    AK3_NTSYNC_STATUS="skipped (no /data/adb)"
    ui_print " ";
    ui_print "- Warning: /data/adb not found (is /data decrypted and KernelSU/Magisk installed?). Skipping optional NTSYNC boot script.";
    return 0;
  fi;

  timeout_s="${NTSYNC_KEY_TIMEOUT:-15}";
  keybin="${BIN:-${AKHOME:-.}/tools}/keycheck";
  if [ ! -x "$keybin" ]; then
    AK3_NTSYNC_STATUS="skipped (no keycheck)"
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
        AK3_NTSYNC_STATUS="skipped (timeout)"
        ui_print "- No key pressed. Skipping NTSYNC boot script.";
        return 0;;
    esac;
    timeout "$timeout_s" "$keybin" </dev/null; rc2=$?;
    case $rc2 in
      42|41) ;;
      *)
        AK3_NTSYNC_STATUS="skipped (timeout)"
        ui_print "- No key release detected. Skipping NTSYNC boot script.";
        return 0;;
    esac;
    [ "$rc1" = "$rc2" ] || continue;
    if [ "$rc2" = "42" ]; then
      ui_print "- You chose Yes.";
      if [ "$service_dir" = "/data/adb/service.d" ] && [ ! -d "/data/adb" ]; then
        AK3_NTSYNC_STATUS="skipped (no /data/adb)"
        ui_print "- Warning: /data/adb not found (is /data decrypted and KernelSU/Magisk installed?). Skipping.";
        return 0;
      fi;
      if mkdir -p "$service_dir" 2>/dev/null && cp -f "$src" "$target" 2>/dev/null && chmod 0755 "$target" 2>/dev/null; then
        AK3_NTSYNC_STATUS="installed"
        ui_print "- Installed $target";
        if [ -e "$dev_node" ]; then
          chmod 0666 "$dev_node" 2>/dev/null || true;
        fi;
      else
        AK3_NTSYNC_STATUS="failed (write error)"
        ui_print "- Warning: could not write $target (is /data decrypted?). Continuing.";
      fi;
      return 0;
    fi;
    AK3_NTSYNC_STATUS="skipped (user chose no)"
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
    if _ak3_is_managed_script "$target" tweaks; then
      rm -f "$target" 2>/dev/null || true;
      AK3_TWEAKS_STATUS="not-bundled (removed stale)"
    else
      AK3_TWEAKS_STATUS="not-bundled"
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
    if _ak3_is_managed_script "$target" tweaks; then
      rm -f "$target" 2>/dev/null || true;
      AK3_TWEAKS_STATUS="not-bundled (removed stale)"
    else
      AK3_TWEAKS_STATUS="not-bundled"
    fi;
    return 0;
  fi;

  if [ -f "$target" ] && ! _ak3_is_managed_script "$target" tweaks; then
    AK3_TWEAKS_STATUS="custom-untouched"
    ui_print " ";
    ui_print "- Custom $target detected; leaving untouched.";
    return 0;
  fi;

  if [ "$service_dir" = "/data/adb/service.d" ] && [ ! -d "/data/adb" ]; then
    AK3_TWEAKS_STATUS="skipped (no /data/adb)"
    ui_print " ";
    ui_print "- Warning: /data/adb not found (is /data decrypted and KernelSU/Magisk installed?). Skipping optional post-boot tweaks.";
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
    AK3_TWEAKS_STATUS="skipped (no keycheck)"
    ui_print " ";
    ui_print "- No volume key support; skipping optional post-boot tweaks.";
    return 0;
  fi;

  if [ -f "$target" ]; then
    if ! _ak3_vol_ask "$keybin" "$timeout_s" \
        "Post-boot tweaks already installed ($target). Reconfigure?" \
        "Available: $avail | Vol+ = Reconfigure, Vol- = Keep current (${timeout_s}s = Keep)."; then
      AK3_TWEAKS_STATUS="kept"
      ui_print "- Keeping existing post-boot tweaks ($target).";
      return 0;
    fi;
  else
    if ! _ak3_vol_ask "$keybin" "$timeout_s" \
        "Configure optional post-boot kernel tweaks (KMI-safe)?" \
        "Available: $avail | Vol+ = Configure, Vol- = Skip (${timeout_s}s = Skip)."; then
      AK3_TWEAKS_STATUS="skipped"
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
    AK3_TWEAKS_STATUS="skipped (none selected)"
    ui_print "- No post-boot tweaks selected; skipping $target.";
    return 0;
  fi;

  if [ "$service_dir" = "/data/adb/service.d" ] && [ ! -d "/data/adb" ]; then
    AK3_TWEAKS_STATUS="skipped (no /data/adb)"
    ui_print "- Warning: /data/adb not found (is /data decrypted and KernelSU/Magisk installed?). Skipping.";
    return 0;
  fi;

  tmp_out="${target}.tmp";
  if ! mkdir -p "$service_dir" 2>/dev/null; then
    AK3_TWEAKS_STATUS="failed (write error)"
    ui_print "- Warning: could not create $service_dir (is /data decrypted?). Continuing.";
    return 0;
  fi;

  {
    printf '%s\n' '#!/system/bin/sh'
    printf '%s\n' '# managed-by: kernel-builder-tweaks'
    printf '%s\n' '# KMI-safe post-boot kernel tweaks generated by AnyKernel3.'
    printf '%s\n' '('
    printf '%s\n' '  i=0'
    printf '%s\n' '  while [ "$(getprop sys.boot_completed 2>/dev/null)" != "1" ] && [ "$i" -lt 60 ]; do'
    printf '%s\n' '    sleep 1'
    printf '%s\n' '    i=$((i + 1))'
    printf '%s\n' '  done'
    if [ "$use_mglru" = "1" ]; then
      printf '%s\n' '  if [ -w /sys/kernel/mm/lru_gen/enabled ]; then'
      printf '%s\n' '    echo y > /sys/kernel/mm/lru_gen/enabled 2>/dev/null || true'
      printf '%s\n' '  fi'
      printf '%s\n' '  if [ -w /sys/kernel/mm/lru_gen/min_ttl_ms ]; then'
      printf '%s\n' '    echo 1000 > /sys/kernel/mm/lru_gen/min_ttl_ms 2>/dev/null || true'
      printf '%s\n' '  fi'
    fi
    if [ "$use_bbr" = "1" ]; then
      printf '%s\n' '  if [ -r /proc/sys/net/ipv4/tcp_available_congestion_control ] && grep -qw bbr /proc/sys/net/ipv4/tcp_available_congestion_control 2>/dev/null; then'
      printf '%s\n' '    echo bbr > /proc/sys/net/ipv4/tcp_congestion_control 2>/dev/null || true'
      printf '%s\n' '  fi'
    fi
    if [ -n "$zram_algo" ]; then
      printf '%s\n' "  TARGET_ZRAM_ALGO=\"${zram_algo}\""
      printf '%s\n' '  if [ -r /sys/block/zram0/comp_algorithm ] && grep -qw "$TARGET_ZRAM_ALGO" /sys/block/zram0/comp_algorithm 2>/dev/null; then'
      printf '%s\n' '    if ! grep -Fq "[${TARGET_ZRAM_ALGO}]" /sys/block/zram0/comp_algorithm 2>/dev/null; then'
      printf '%s\n' '      orig_size="$(cat /sys/block/zram0/disksize 2>/dev/null | tr -cd "0-9")"'
      printf '%s\n' '      case "$orig_size" in ""|0|*[!0-9]*) orig_size="" ;; esac'
      printf '%s\n' '      orig_bdev="$(cat /sys/block/zram0/backing_dev 2>/dev/null | tr -d "\r\n")"'
      printf '%s\n' '      orig_mem="$(cat /sys/block/zram0/mem_limit 2>/dev/null | tr -cd "0-9")"'
      printf '%s\n' '      orig_streams="$(cat /sys/block/zram0/max_comp_streams 2>/dev/null | tr -cd "0-9")"'
      printf '%s\n' '      if [ -n "$orig_size" ] && swapoff /dev/block/zram0 2>/dev/null; then'
      printf '%s\n' '        echo 1 > /sys/block/zram0/reset 2>/dev/null || true'
      printf '%s\n' '        if [ -n "$orig_bdev" ] && [ "$orig_bdev" != "none" ] && [ -w /sys/block/zram0/backing_dev ]; then'
      printf '%s\n' '          echo "$orig_bdev" > /sys/block/zram0/backing_dev 2>/dev/null || true'
      printf '%s\n' '        fi'
      printf '%s\n' '        case "$orig_streams" in ""|0|*[!0-9]*) ;; *) [ -w /sys/block/zram0/max_comp_streams ] && echo "$orig_streams" > /sys/block/zram0/max_comp_streams 2>/dev/null || true ;; esac'
      printf '%s\n' '        echo "$TARGET_ZRAM_ALGO" > /sys/block/zram0/comp_algorithm 2>/dev/null || true'
      printf '%s\n' '        echo "$orig_size" > /sys/block/zram0/disksize 2>/dev/null || true'
      printf '%s\n' '        case "$orig_mem" in ""|0|*[!0-9]*) ;; *) [ -w /sys/block/zram0/mem_limit ] && echo "$orig_mem" > /sys/block/zram0/mem_limit 2>/dev/null || true ;; esac'
      printf '%s\n' '        mkswap /dev/block/zram0 >/dev/null 2>&1 || true'
      printf '%s\n' '        swapon /dev/block/zram0 >/dev/null 2>&1 || true'
      printf '%s\n' '      fi'
      printf '%s\n' '    fi'
      printf '%s\n' '  fi'
    fi
    printf '%s\n' ') >/dev/null 2>&1 &'
  } > "$tmp_out" 2>/dev/null && mv -f "$tmp_out" "$target" 2>/dev/null && chmod 0755 "$target" 2>/dev/null && {
    AK3_TWEAKS_STATUS="installed (${summary})"
    ui_print "- Installed $target ($summary)";
    return 0;
  };
  rm -f "$tmp_out" 2>/dev/null || true;
  AK3_TWEAKS_STATUS="failed (write error)"
  ui_print "- Warning: could not write $target (is /data decrypted?). Continuing.";
  return 0;
}

# Extract the first vermagic release token (e.g. 5.10.276-android12-calcite-...) from kernelsu.ko.
_ak3_extract_lkm_vermagic() {
  local ko="$1" raw=""
  [ -s "$ko" ] || return 0
  if command -v strings >/dev/null 2>&1; then
    raw="$(strings "$ko" 2>/dev/null | sed -n 's/^vermagic=\([^[:space:]]*\).*/\1/p' | head -n1)"
  fi
  if [ -z "$raw" ]; then
    raw="$(tr '\0' '\n' < "$ko" 2>/dev/null | sed -n 's/^vermagic=\([^[:space:]]*\).*/\1/p' | head -n1)"
  fi
  if [ -n "$raw" ]; then
    printf '%s\n' "$raw"
  fi
  return 0
}

_ak3_find_new_kernel_image() {
  local c=""
  for c in "${AKHOME:-.}/Image" "${AKHOME:-.}/Image.gz-dtb" "${AKHOME:-.}/Image.gz"; do
    if [ -s "$c" ]; then
      printf '%s\n' "$c"
      return 0
    fi
  done
  return 1
}

# Returns 0 when the single-variant ZIP already bundles built-in KernelSU (GKI mode).
_ak3_image_has_builtin_ksu() {
  local img="$1" meta="${AKHOME:-.}/extras/build-meta.env" val=""
  if [ -s "$meta" ]; then
    val="$(sed -n 's/^HAS_BUILTIN_KSU=//p' "$meta" 2>/dev/null | tr -d '\r\n' | head -n1)"
    case "$val" in
      1|true|yes) return 0 ;;
      0|false|no) return 1 ;;
    esac
  fi
  [ -s "$img" ] || return 1
  if command -v strings >/dev/null 2>&1; then
    strings "$img" 2>/dev/null | grep -Fq '/data/adb/ksud' && return 0
    gzip -dc "$img" 2>/dev/null | strings 2>/dev/null | grep -Fq '/data/adb/ksud' && return 0
  fi
  tr '\0' '\n' < "$img" 2>/dev/null | grep -Fq '/data/adb/ksud' && return 0
  gzip -dc "$img" 2>/dev/null | tr '\0' '\n' 2>/dev/null | grep -Fq '/data/adb/ksud' && return 0
  return 1
}

# Decompress ramdisk.cpio to an editable raw cpio work copy without mutating the source file.
# Prints the detected compression format on stdout (empty when already raw cpio).
_ak3_ramdisk_open() {
  local src="$1" dst="$2" mb="$3" tmp_in="${2}.in" comp=""
  cp -f "$src" "$tmp_in" 2>/dev/null || return 1
  rm -f "$dst"
  comp="$("$mb" decompress "$tmp_in" "$dst" 2>&1 | grep -v 'raw' | sed -n 's;.*\[\(.*\)\];\1;p' | head -n1)"
  if [ -n "$comp" ]; then
    if [ ! -s "$dst" ]; then
      if command -v "$comp" >/dev/null 2>&1; then
        "$comp" -dc "$tmp_in" > "$dst" 2>/dev/null || { rm -f "$tmp_in" "$dst"; return 1; }
      else
        rm -f "$tmp_in" "$dst"
        return 1
      fi
    fi
    rm -f "$tmp_in"
    [ -s "$dst" ] || return 1
    printf '%s\n' "$comp"
    return 0
  fi
  mv -f "$tmp_in" "$dst" 2>/dev/null || { rm -f "$tmp_in"; return 1; }
  return 0
}

# Save a modified raw cpio work file back to ramdisk.cpio using its original compression format.
_ak3_ramdisk_save() {
  local work_cpio="$1" target_rd="$2" comp="$3" mb="$4" out_file="${1}.out"
  if [ -n "$comp" ]; then
    rm -f "$out_file"
    if ! "$mb" "compress=${comp}" "$work_cpio" "$out_file" >/dev/null 2>&1; then
      if command -v "$comp" >/dev/null 2>&1; then
        "$comp" -9c "$work_cpio" > "$out_file" 2>/dev/null || { rm -f "$out_file"; return 1; }
      else
        rm -f "$out_file"
        return 1
      fi
    fi
    [ -s "$out_file" ] || { rm -f "$out_file"; return 1; }
    mv -f "$out_file" "$target_rd" 2>/dev/null || { rm -f "$out_file"; return 1; }
    return 0
  fi
  mv -f "$work_cpio" "$target_rd" 2>/dev/null || return 1
  return 0
}

# Safely remove KernelSU LKM artifacts from an unpacked raw cpio archive.
# Restores init.real -> init when present, or removes ksuinit only when init has no init.real.
_ak3_uninstall_ksu_lkm() {
  local mb="$1" cpio="$2" tmp_init="${2}.init" rc=0
  rm -f "$tmp_init"
  if "$mb" cpio "$cpio" "exists init.real" >/dev/null 2>&1; then
    "$mb" cpio "$cpio" "rm kernelsu.ko" "rm init" "mv init.real init" >/dev/null 2>&1 || rc=1
  elif "$mb" cpio "$cpio" "exists init" >/dev/null 2>&1; then
    if "$mb" cpio "$cpio" "extract init ${tmp_init}" >/dev/null 2>&1 && \
       (tr '\0' '\n' < "$tmp_init" 2>/dev/null | grep -Eq 'kernelsu\.ko|ksuinit'); then
      "$mb" cpio "$cpio" "rm kernelsu.ko" "rm init" >/dev/null 2>&1 || rc=1
    else
      "$mb" cpio "$cpio" "rm kernelsu.ko" >/dev/null 2>&1 || rc=1
    fi
  else
    "$mb" cpio "$cpio" "rm kernelsu.ko" >/dev/null 2>&1 || rc=1
  fi
  rm -f "$tmp_init"
  if [ "$rc" -eq 0 ]; then
    if "$mb" cpio "$cpio" "exists .backup/.ksud" >/dev/null 2>&1; then
      "$mb" cpio "$cpio" "rm .backup/.ksud" >/dev/null 2>&1 || true
    fi
  fi
  return "$rc"
}

_ak3_extract_major_minor() {
  printf '%s\n' "$1" | sed -n 's/^\([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' | head -n1
}

_ak3_extract_android_gen() {
  printf '%s\n' "$1" | sed -n 's/.*-\(android[0-9][0-9]*\).*/\1/p' | head -n1
}

_ak3_ko_has_pattern() {
  local ko="$1" pat="$2"
  [ -s "$ko" ] || return 1
  if command -v strings >/dev/null 2>&1; then
    strings "$ko" 2>/dev/null | grep -Fq "$pat" && return 0
  fi
  tr '\0' '\n' < "$ko" 2>/dev/null | grep -Fq "$pat" && return 0
  return 1
}

# Returns 0 when an existing kernelsu.ko is compatible with the target kernel Image
# (matching Bouquet/Melt behavior: exact vermagic, same GKI generation when paired
# with the kernel/module.c symbol-version bypass, or android12-5.10 clang 12.0.5 LKM).
# Prints the match reason on stdout.
_ak3_lkm_is_compatible() {
  local ko="$1" lkm_ver="$2" new_ver="$3"
  local lkm_mm="" new_mm="" lkm_ag="" new_ag="" expected_ag=""
  [ -n "$new_ver" ] || return 1

  if [ -n "$lkm_ver" ] && [ "$lkm_ver" = "$new_ver" ]; then
    printf 'exact vermagic: %s\n' "$lkm_ver"
    return 0
  fi

  new_mm="$(_ak3_extract_major_minor "$new_ver")"
  new_ag="$(_ak3_extract_android_gen "$new_ver")"
  [ -n "$new_mm" ] || return 1

  if [ -n "$lkm_ver" ]; then
    lkm_mm="$(_ak3_extract_major_minor "$lkm_ver")"
    lkm_ag="$(_ak3_extract_android_gen "$lkm_ver")"
    if [ -n "$lkm_mm" ] && [ "$lkm_mm" != "$new_mm" ]; then
      return 1
    fi
    if [ -n "$lkm_ag" ] && [ -n "$new_ag" ] && [ "$lkm_ag" != "$new_ag" ]; then
      return 1
    fi
    if [ -n "$lkm_mm" ] && [ "$lkm_mm" = "$new_mm" ] && [ -n "$lkm_ag" ]; then
      if [ -n "$new_ag" ]; then
        printf 'same GKI generation: %s-%s\n' "$lkm_mm" "$lkm_ag"
        return 0
      fi
      case "$new_mm" in
        5.10) expected_ag="android12" ;;
        5.15) expected_ag="android13" ;;
        6.1) expected_ag="android14" ;;
        6.6) expected_ag="android15" ;;
        6.12) expected_ag="android16" ;;
      esac
      if [ -n "$expected_ag" ] && [ "$lkm_ag" = "$expected_ag" ]; then
        printf 'same GKI generation: %s-%s\n' "$lkm_mm" "$lkm_ag"
        return 0
      fi
    fi
  fi

  if [ "$new_mm" = "5.10" ]; then
    if [ -z "$new_ag" ] || [ "$new_ag" = "android12" ]; then
      if [ -z "$lkm_mm" ] || [ "$lkm_mm" = "5.10" ]; then
        if [ -z "$lkm_ag" ] || [ "$lkm_ag" = "android12" ]; then
          if _ak3_ko_has_pattern "$ko" "clang version 12.0.5"; then
            printf 'standard android12-5.10 GKI LKM (clang 12.0.5)\n'
            return 0
          fi
        fi
      fi
    fi
  fi

  return 1
}

# Bouquet/Melt-style KernelSU LKM protection with GKI-generation + vermagic verification and safe ramdisk handling.
# Usage: check_ksu_lkm_compat [single|menu]
# Exports: AK3_KSU_LKM_COMPAT (0|1), AK3_KSU_LKM_STATUS, AK3_MAGISK_DETECTED (0|1)
check_ksu_lkm_compat() {
  local mode="${1:-single}"
  local split_dir="${SPLITIMG:-${AKHOME:-.}/split_img}"
  local rd="${split_dir}/ramdisk.cpio"
  local mb="${BIN:-${AKHOME:-.}/tools}/magiskboot"
  local work_cpio="${AKHOME:-.}/.ak3_ramdisk_work.cpio"
  local tmp_ko="${AKHOME:-.}/.ak3_kernelsu.ko"
  local comp="" magisk_rc=0 new_img="" new_ver="" lkm_ver="" lkm_match="" builtin_ksu=0

  AK3_KSU_LKM_COMPAT=0
  AK3_KSU_LKM_STATUS="none"
  AK3_MAGISK_DETECTED=0

  [ -s "$rd" ] || return 0
  [ -x "$mb" ] || return 0

  rm -f "$work_cpio" "${work_cpio}.in" "${work_cpio}.out" "${work_cpio}.init" "$tmp_ko"
  comp="$(_ak3_ramdisk_open "$rd" "$work_cpio" "$mb" 2>/dev/null)" || {
    rm -f "$work_cpio" "${work_cpio}.in" "${work_cpio}.out"
    return 0
  }

  "$mb" cpio "$work_cpio" test >/dev/null 2>&1
  magisk_rc=$?
  if [ $(( magisk_rc & 1 )) -ne 0 ]; then
    AK3_MAGISK_DETECTED=1
  fi

  new_img="$(_ak3_find_new_kernel_image 2>/dev/null || true)"
  if [ -n "$new_img" ]; then
    new_ver="$(extract_kernel_ver "$new_img" 2>/dev/null || true)"
    if [ "$mode" = "single" ] && _ak3_image_has_builtin_ksu "$new_img"; then
      builtin_ksu=1
    fi
  fi

  if "$mb" cpio "$work_cpio" "exists kernelsu.ko" >/dev/null 2>&1; then
    "$mb" cpio "$work_cpio" "extract kernelsu.ko ${tmp_ko}" >/dev/null 2>&1 || {
      rm -f "$work_cpio" "${work_cpio}.out" "$tmp_ko"
      abort "! Failed to extract kernelsu.ko from ramdisk!"
    }
    lkm_ver="$(_ak3_extract_lkm_vermagic "$tmp_ko" 2>/dev/null || true)"
    lkm_match="$(_ak3_lkm_is_compatible "$tmp_ko" "$lkm_ver" "$new_ver" 2>/dev/null || true)"
    rm -f "$tmp_ko"

    ui_print " "
    if [ "$mode" = "single" ] && [ "$builtin_ksu" -eq 1 ]; then
      ui_print "- KernelSU LKM detected in ramdisk, but this ZIP includes built-in KernelSU (GKI mode)."
      ui_print "- Uninstalling KernelSU LKM from ramdisk to prevent conflict..."
      if _ak3_uninstall_ksu_lkm "$mb" "$work_cpio" && _ak3_ramdisk_save "$work_cpio" "$rd" "$comp" "$mb"; then
        AK3_KSU_LKM_STATUS="uninstalled_builtin_conflict"
        ui_print "- Successfully uninstalled KernelSU LKM!"
      else
        rm -f "$work_cpio" "${work_cpio}.out" "$tmp_ko"
        abort "! Failed to uninstall KernelSU LKM!"
      fi
    elif [ -n "$lkm_match" ]; then
      AK3_KSU_LKM_COMPAT=1
      AK3_KSU_LKM_STATUS="kept_compatible"
      ui_print "- KernelSU LKM detected (compatible: ${lkm_match})!"
      if [ "$mode" = "menu" ]; then
        ui_print "- Skipping built-in KernelSU / SUSFS options to avoid conflict..."
      else
        ui_print "- Keeping existing compatible KernelSU LKM in ramdisk."
      fi
      if [ "$AK3_MAGISK_DETECTED" -eq 1 ]; then
        ui_print "- Warning: Magisk detected alongside KernelSU LKM! Running both together is not recommended."
      fi
    else
      ui_print "- Incompatible KernelSU LKM detected (LKM: ${lkm_ver:-unknown} vs Kernel: ${new_ver:-unknown})."
      ui_print "- Uninstalling incompatible KernelSU LKM from ramdisk..."
      if _ak3_uninstall_ksu_lkm "$mb" "$work_cpio" && _ak3_ramdisk_save "$work_cpio" "$rd" "$comp" "$mb"; then
        AK3_KSU_LKM_STATUS="uninstalled_incompatible"
        ui_print "- Successfully uninstalled KernelSU LKM!"
      else
        rm -f "$work_cpio" "${work_cpio}.out" "$tmp_ko"
        abort "! Failed to uninstall KernelSU LKM!"
      fi
    fi
  fi

  if [ "$mode" = "single" ] && [ "$builtin_ksu" -eq 1 ] && [ "$AK3_MAGISK_DETECTED" -eq 1 ]; then
    ui_print " "
    ui_print "- Warning: Magisk detected in ramdisk!"
    ui_print "- Using Magisk and KernelSU at the same time is not recommended."
  fi

  rm -f "$work_cpio" "${work_cpio}.in" "${work_cpio}.out" "${work_cpio}.init" "$tmp_ko"
  return 0
}

# write_flash_log
# Non-fatal diagnostic summary saved beside the restore backup on persistent internal storage.
# Helps troubleshoot ROM/slot/manager mismatches without needing any extra prompts during install.
write_flash_log() {
  local dev_name backup_base="" backup_dir log_file tmp_log kstr="" new_kimg="" new_ver="" c=""
  local stamp="" rom_fp="" android_ver="" slot_key="" preserved_sha=""
  if type _ak3_backup_base_dir >/dev/null 2>&1; then
    backup_base="$(_ak3_backup_base_dir 2>/dev/null || true)"
  else
    backup_base="${BACKUP_BASE_DIR:-/sdcard}"
  fi
  [ -n "$backup_base" ] || return 0

  dev_name="$(sed -n "s/^device\.name1=['\"]*\([^'\"[:space:]]*\).*/\1/p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)"
  [ -n "$dev_name" ] || dev_name="marble"
  kstr="$(sed -n "s/^kernel\.string=//p" "${AKHOME:-.}/anykernel.sh" 2>/dev/null | tr -d '\r' | head -n1)"
  for c in "${AKHOME:-.}/Image" "${AKHOME:-.}/Image.gz" "${AKHOME:-.}/Image.gz-dtb"; do
    if [ -s "$c" ]; then new_kimg="$c"; break; fi
  done
  if [ -s "$new_kimg" ] && type extract_kernel_ver >/dev/null 2>&1; then
    new_ver="$(extract_kernel_ver "$new_kimg" 2>/dev/null || true)"
  fi
  stamp="$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date +%s 2>/dev/null || echo unknown)"
  if command -v getprop >/dev/null 2>&1; then
    rom_fp="$(getprop ro.build.fingerprint 2>/dev/null | tr -d '\r\n' || true)"
    [ -n "$rom_fp" ] || rom_fp="$(getprop ro.system.build.fingerprint 2>/dev/null | tr -d '\r\n' || true)"
    android_ver="$(getprop ro.build.version.release 2>/dev/null | tr -d '\r\n' || true)"
  fi

  backup_dir="${backup_base}/${dev_name}-kernel-backup"
  mkdir -p "$backup_dir" 2>/dev/null || return 0
  log_file="${backup_dir}/last-flash.log"
  tmp_log="${log_file}.tmp"
  if type _ak3_slot_key >/dev/null 2>&1; then
    slot_key="$(_ak3_slot_key)"
  else
    slot_key="$(printf '%s' "${SLOT:-}" | tr -cd 'A-Za-z0-9_')"
  fi

  if [ -s "$log_file" ]; then
    if [ -n "${AK3_FLASHED_SHA1_RAW:-}" ] || [ -n "${AK3_FLASHED_SHA1_DEC:-}" ]; then
      preserved_sha="$(awk -v k1="flashed_sha1${slot_key}" -v k2="flashed_sha1${slot_key}_dec" '
        /^flashed_sha1[A-Za-z0-9_]*=/ {
          eq = index($0, "=")
          k = substr($0, 1, eq - 1)
          if (k != k1 && k != k2) print
        }
      ' "$log_file" 2>/dev/null || true)"
    else
      preserved_sha="$(awk '/^flashed_sha1[A-Za-z0-9_]*=/ { print }' "$log_file" 2>/dev/null || true)"
    fi
  fi

  if {
    printf 'timestamp=%s\n' "$stamp"
    printf 'device=%s\n' "$dev_name"
    printf 'slot=%s\n' "${SLOT:-none}"
    printf 'kernel_string=%s\n' "${kstr:-unknown}"
    printf 'selected_variant=%s\n' "${AK3_SELECTED_VARIANT:-single}"
    printf 'previous_kernel=%s\n' "${AK3_OLD_VER:-unknown}"
    printf 'flashed_kernel=%s\n' "${new_ver:-unknown}"
    printf 'android_version=%s\n' "${android_ver:-unknown}"
    printf 'rom_fingerprint=%s\n' "${rom_fp:-unknown}"
    printf 'restore_backup=%s\n' "${AK3_BACKUP_STATUS:-unknown}"
    printf 'ksu_lkm_status=%s\n' "${AK3_KSU_LKM_STATUS:-none}"
    printf 'magisk_detected=%s\n' "${AK3_MAGISK_DETECTED:-0}"
    printf 'ntsync_script=%s\n' "${AK3_NTSYNC_STATUS:-unknown}"
    printf 'post_boot_tweaks=%s\n' "${AK3_TWEAKS_STATUS:-unknown}"
    if [ -n "$preserved_sha" ]; then
      printf '%s\n' "$preserved_sha"
    fi
    if [ -n "${AK3_FLASHED_SHA1_RAW:-}" ]; then
      printf 'flashed_sha1%s=%s\n' "$slot_key" "$AK3_FLASHED_SHA1_RAW"
    fi
    if [ -n "${AK3_FLASHED_SHA1_DEC:-}" ]; then
      printf 'flashed_sha1%s_dec=%s\n' "$slot_key" "$AK3_FLASHED_SHA1_DEC"
    fi
  } > "$tmp_log" 2>/dev/null && mv -f "$tmp_log" "$log_file" 2>/dev/null; then
    ui_print " ";
    ui_print "Flash log saved: $log_file";
  else
    rm -f "$tmp_log" 2>/dev/null || true
  fi
  if [ -s "${AKHOME:-.}/extras/kb-check.sh" ]; then
    if cp -f "${AKHOME:-.}/extras/kb-check.sh" "${backup_dir}/kb-check.sh.tmp" 2>/dev/null && \
       mv -f "${backup_dir}/kb-check.sh.tmp" "${backup_dir}/kb-check.sh" 2>/dev/null; then
      chmod 0755 "${backup_dir}/kb-check.sh" 2>/dev/null || true
      ui_print "Health check: su -c 'sh ${backup_dir}/kb-check.sh'";
    else
      rm -f "${backup_dir}/kb-check.sh.tmp" 2>/dev/null || true
    fi
  fi
  return 0
}
