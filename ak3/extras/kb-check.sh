#!/system/bin/sh
# managed-by: kernel-builder-check
# On-device kernel health & feature verification script.
# Default mode is 100% read-only; pass --brief for compact /verify summary or --doctor for safe self-healing fixes.

KB_DOCTOR="0"
KB_BRIEF="0"
for _arg in "$@"; do
  case "$_arg" in
    --doctor|--fix) KB_DOCTOR="1" ;;
    --brief|--short) KB_BRIEF="1" ;;
  esac
done

KB_PROC_CONFIG="${KB_PROC_CONFIG:-/proc/config.gz}"
KB_DEV_NTSYNC="${KB_DEV_NTSYNC:-/dev/ntsync}"
KB_PROC_MISC="${KB_PROC_MISC:-/proc/misc}"
KB_PROC_MODULES="${KB_PROC_MODULES:-/proc/modules}"
KB_SYS_LRU_DIR="${KB_SYS_LRU_DIR:-/sys/kernel/mm/lru_gen}"
KB_PROC_TCP_CC="${KB_PROC_TCP_CC:-/proc/sys/net/ipv4/tcp_congestion_control}"
KB_PROC_TCP_AVAIL="${KB_PROC_TCP_AVAIL:-/proc/sys/net/ipv4/tcp_available_congestion_control}"
KB_SYS_ZRAM_DIR="${KB_SYS_ZRAM_DIR:-/sys/block/zram0}"
KB_ADB_DIR="${KB_ADB_DIR:-/data/adb}"
KB_BACKUP_DIR="${KB_BACKUP_DIR:-}"

_cfg_dump=""
_cfg_loaded="0"

_load_config() {
  if [ "$_cfg_loaded" = "1" ]; then
    return 0
  fi
  _cfg_loaded="1"
  if [ -r "$KB_PROC_CONFIG" ]; then
    if command -v zcat >/dev/null 2>&1; then
      _cfg_dump="$(zcat "$KB_PROC_CONFIG" 2>/dev/null || true)"
    fi
    if [ -z "$_cfg_dump" ] && command -v gzip >/dev/null 2>&1; then
      _cfg_dump="$(gzip -dc "$KB_PROC_CONFIG" 2>/dev/null || true)"
    fi
    if [ -z "$_cfg_dump" ]; then
      case "$KB_PROC_CONFIG" in
        *.gz) ;;
        *) _cfg_dump="$(cat "$KB_PROC_CONFIG" 2>/dev/null || true)" ;;
      esac
    fi
  fi
  return 0
}

_cfg_val() {
  local sym="$1" line=""
  _load_config
  if [ -z "$_cfg_dump" ]; then
    printf 'n/a'
    return 0
  fi
  line="$(printf '%s\n' "$_cfg_dump" | grep -E "^CONFIG_${sym}=|^# CONFIG_${sym} is not set$" | head -n1 || true)"
  case "$line" in
    CONFIG_*=*) printf '%s' "${line#*=}" ;;
    "# CONFIG_"*) printf 'n' ;;
    *) printf 'unset' ;;
  esac
}

_resolve_backup_dir() {
  local d="" _self_dir="" _bf=""
  if [ -n "$KB_BACKUP_DIR" ]; then
    printf '%s' "$KB_BACKUP_DIR"
    return 0
  fi
  _self_dir="$(dirname -- "$0" 2>/dev/null || true)"
  if [ -n "$_self_dir" ] && [ -d "$_self_dir" ]; then
    if [ -f "${_self_dir}/last-flash.log" ]; then
      printf '%s' "$_self_dir"
      return 0
    fi
    for _bf in "${_self_dir}/restore-kernel-"*.zip "${_self_dir}/boot-"*.img; do
      if [ -f "$_bf" ]; then
        printf '%s' "$_self_dir"
        return 0
      fi
    done
  fi
  if [ -n "${_dev:-}" ]; then
    for d in "/sdcard/${_dev}-kernel-backup" "/data/media/0/${_dev}-kernel-backup" "/storage/emulated/0/${_dev}-kernel-backup"; do
      if [ -d "$d" ]; then
        printf '%s' "$d"
        return 0
      fi
    done
  fi
  for d in /sdcard/marble-kernel-backup /data/media/0/marble-kernel-backup /storage/emulated/0/marble-kernel-backup; do
    if [ -d "$d" ]; then
      printf '%s' "$d"
      return 0
    fi
  done
  return 0
}

_dev="${KB_DEVICE_TEXT:-}"
_slot="${KB_SLOT_TEXT:-}"
_and="${KB_ANDROID_TEXT:-}"
_rom=""
_sel="${KB_SELINUX_MODE:-}"
if command -v getprop >/dev/null 2>&1; then
  [ -z "$_dev" ] && _dev="$(getprop ro.product.device 2>/dev/null | tr -d '\r\n' || true)"
  [ -z "$_slot" ] && _slot="$(getprop ro.boot.slot_suffix 2>/dev/null | tr -d '\r\n' || true)"
  [ -z "$_and" ] && _and="$(getprop ro.build.version.release 2>/dev/null | tr -d '\r\n' || true)"
  _rom="$(getprop ro.build.display.id 2>/dev/null | tr -d '\r\n' | cut -c1-64 || true)"
fi
if [ -z "$_sel" ] && command -v getenforce >/dev/null 2>&1; then
  _sel="$(getenforce 2>/dev/null | tr -d '\r\n' || true)"
fi

_probe_lkm() {
  _lkm_ok="0"
  _lkm_mods=""
  if [ -r "$KB_PROC_MODULES" ]; then
    _lkm_ok="1"
    _lkm_mods="$(awk '$1 ~ /^(kernelsu|nomount|ntsync)/ { out = (out ? out " " : "") $1 } END { printf "%s", out }' "$KB_PROC_MODULES" 2>/dev/null || true)"
  fi
}

_probe_dmesg_kmi() {
  _dmesg_ok="0"
  _dmesg_out=""
  if [ -n "${KB_DMESG_FILE:-}" ]; then
    if [ -r "$KB_DMESG_FILE" ]; then
      _dmesg_ok="1"
      _dmesg_out="$(grep -iE 'disagrees about version|Invalid module format|unknown symbol' "$KB_DMESG_FILE" 2>/dev/null | head -n10 || true)"
    fi
  elif command -v dmesg >/dev/null 2>&1; then
    if dmesg >/dev/null 2>&1; then
      _dmesg_ok="1"
      _dmesg_out="$(dmesg 2>/dev/null | grep -iE 'disagrees about version|Invalid module format|unknown symbol' | head -n10 || true)"
    fi
  fi
}

_run_doctor() {
  printf '\n=== DOCTOR (SAFE AUTO-FIX) ===\n'
  _fixed=0

  # 1. Ensure managed service.d scripts have executable 0755 permissions.
  for _s in ntsync.sh kb-tweaks.sh; do
    _sp="${KB_ADB_DIR}/service.d/${_s}"
    if [ -f "$_sp" ] && [ ! -x "$_sp" ]; then
      if chmod 0755 "$_sp" 2>/dev/null; then
        printf 'FIXED: chmod 0755 %s\n' "$_sp"
        _fixed=$(( _fixed + 1 ))
      else
        printf 'WARN: could not chmod 0755 %s\n' "$_sp"
      fi
    fi
  done

  # 2. Remove orphaned managed ntsync.sh when kernel lacks NTSYNC support.
  _nt_script="${KB_ADB_DIR}/service.d/ntsync.sh"
  _nt_cfg="$(_cfg_val NTSYNC)"
  if [ -f "$_nt_script" ] && [ ! -e "$KB_DEV_NTSYNC" ]; then
    if [ "$_nt_cfg" = "n" ] || [ "$_nt_cfg" = "unset" ]; then
      if grep -qE '^# managed-by: kernel-builder-ntsync|chmod 0666 /dev/ntsync' "$_nt_script" 2>/dev/null; then
        if rm -f "$_nt_script" 2>/dev/null; then
          printf 'FIXED: removed orphaned %s (kernel lacks NTSYNC)\n' "$_nt_script"
          _fixed=$(( _fixed + 1 ))
        fi
      fi
    fi
  fi

  # 3. Clean legacy .kb-last-flashed*.sha1 markers left under /data/adb.
  for _lm in "${KB_ADB_DIR}/.kb-last-flashed"*.sha1; do
    [ -f "$_lm" ] || continue
    if rm -f "$_lm" 2>/dev/null; then
      printf 'FIXED: removed legacy marker %s\n' "$_lm"
      _fixed=$(( _fixed + 1 ))
    fi
  done

  # 4. Fix restrictive /dev/ntsync permissions (e.g. 0600 -> 0666) when device exists.
  if [ -e "$KB_DEV_NTSYNC" ]; then
    _cur_perm="$(ls -l "$KB_DEV_NTSYNC" 2>/dev/null | awk '{print $1; exit}' || true)"
    case "$_cur_perm" in
      *rw-rw-rw-*) ;;
      *)
        if chmod 0666 "$KB_DEV_NTSYNC" 2>/dev/null; then
          printf 'FIXED: chmod 0666 %s\n' "$KB_DEV_NTSYNC"
          _fixed=$(( _fixed + 1 ))
        else
          printf 'WARN: could not chmod 0666 %s\n' "$KB_DEV_NTSYNC"
        fi
        ;;
    esac
  fi

  if [ "$_fixed" = "0" ]; then
    printf 'OK: no issues required fixing\n'
  fi
}

if [ "$KB_BRIEF" = "1" ]; then
  if [ -n "${KB_UNAME_TEXT:-}" ]; then
    case "$KB_UNAME_TEXT" in
      Linux\ *)
        _brief_krel="$(printf '%s' "$KB_UNAME_TEXT" | awk '{print ($3 != "" ? $3 : $0)}')"
        ;;
      *)
        _brief_krel="$KB_UNAME_TEXT"
        ;;
    esac
  else
    _brief_krel="$(uname -r 2>/dev/null || echo unknown)"
  fi
  if [ -e "$KB_DEV_NTSYNC" ]; then
    _nt_perm="$(ls -l "$KB_DEV_NTSYNC" 2>/dev/null | awk '{print $1; exit}' || true)"
    case "$_nt_perm" in
      *rw-rw-rw-*) _brief_ntsync="OK" ;;
      *) _brief_ntsync="WARN" ;;
    esac
  else
    _brief_ntsync="$(_cfg_val NTSYNC)"
  fi
  _probe_lkm
  _probe_dmesg_kmi
  _brief_lkm="n/a"
  [ "$_lkm_ok" = "1" ] && _brief_lkm="${_lkm_mods:-none}"
  _brief_dmesg="n/a"
  if [ "$_dmesg_ok" = "1" ]; then
    if [ -n "$_dmesg_out" ]; then
      _brief_dmesg="ERROR"
    else
      _brief_dmesg="ok"
    fi
  fi
  _brief_dev="${_dev:-unknown}"
  [ -n "$_slot" ] && _brief_dev="${_brief_dev} (${_slot})"
  printf 'kb-check brief\n'
  printf 'device: %s | android: %s | selinux: %s\n' \
    "$_brief_dev" "${_and:-n/a}" "${_sel:-n/a}"
  printf 'kernel: %s\n' "${_brief_krel:-unknown}"
  printf 'features: KSU=%s SUSFS=%s NOMOUNT=%s NTSYNC=%s MGLRU=%s\n' \
    "$(_cfg_val KSU)" "$(_cfg_val KSU_SUSFS)" "$(_cfg_val NOMOUNT)" "$_brief_ntsync" "$(_cfg_val LRU_GEN)"
  printf 'dmesg_kmi: %s | lkm: %s\n' "$_brief_dmesg" "$_brief_lkm"
  [ "$KB_DOCTOR" = "1" ] && _run_doctor
  exit 0
fi

printf '=== KERNEL & DEVICE ===\n'
if [ -n "${KB_UNAME_TEXT:-}" ]; then
  printf 'uname: %s\n' "$KB_UNAME_TEXT"
else
  printf 'uname: %s\n' "$(uname -a 2>/dev/null || echo unknown)"
fi
[ -n "$_dev" ] && printf 'device: %s\n' "$_dev"
[ -n "$_slot" ] && printf 'slot: %s\n' "$_slot"
[ -n "$_and" ] && printf 'android: %s\n' "$_and"
[ -n "$_rom" ] && printf 'rom: %s\n' "$_rom"

printf '\n=== ROOT & MODULES ===\n'
if [ -x "${KB_ADB_DIR}/ksud" ]; then
  _ksu_ver="$("${KB_ADB_DIR}/ksud" -V 2>/dev/null | head -n1 | tr -d '\r\n' || true)"
  printf 'ksud: %s\n' "${_ksu_ver:-installed}"
else
  printf 'ksud: not found\n'
fi
printf 'config: KSU=%s | SUSFS=%s | NOMOUNT=%s\n' \
  "$(_cfg_val KSU)" "$(_cfg_val KSU_SUSFS)" "$(_cfg_val NOMOUNT)"
_probe_lkm
if [ "$_lkm_ok" = "1" ]; then
  printf 'lkm loaded: %s\n' "${_lkm_mods:-none}"
else
  printf 'lkm loaded: n/a (need root)\n'
fi
_svc_list=""
for _s in ntsync.sh kb-tweaks.sh; do
  if [ -f "${KB_ADB_DIR}/service.d/${_s}" ]; then
    _svc_list="${_svc_list:+${_svc_list}, }${_s}"
  fi
done
printf 'service.d scripts: %s\n' "${_svc_list:-none}"

printf '\n=== NTSYNC ===\n'
if [ -e "$KB_DEV_NTSYNC" ]; then
  _nt_ls="$(ls -l "$KB_DEV_NTSYNC" 2>/dev/null | head -n1 || true)"
  _nt_perm="$(ls -l "$KB_DEV_NTSYNC" 2>/dev/null | awk '{print $1; exit}' || true)"
  case "$_nt_perm" in
    *rw-rw-rw-*) printf 'device: OK (%s)\n' "$_nt_ls" ;;
    *) printf 'device: WARN (restricted perms: %s)\n' "${_nt_ls:-$KB_DEV_NTSYNC}" ;;
  esac
else
  printf 'device: not present\n'
fi
if [ -r "$KB_PROC_MISC" ]; then
  _misc="$(grep -i 'ntsync' "$KB_PROC_MISC" 2>/dev/null | head -n1 || true)"
  printf 'misc: %s\n' "${_misc:-not registered}"
fi
printf 'CONFIG_NTSYNC: %s\n' "$(_cfg_val NTSYNC)"

printf '\n=== MEMORY & NETWORK ===\n'
if [ -r "${KB_SYS_LRU_DIR}/enabled" ]; then
  _lru_en="$(cat "${KB_SYS_LRU_DIR}/enabled" 2>/dev/null | tr -d '\r\n' || true)"
  _lru_ttl="$(cat "${KB_SYS_LRU_DIR}/min_ttl_ms" 2>/dev/null | tr -d '\r\n' || true)"
  printf 'mglru: enabled=%s | min_ttl_ms=%s | CONFIG_LRU_GEN=%s\n' \
    "${_lru_en:-unknown}" "${_lru_ttl:-n/a}" "$(_cfg_val LRU_GEN)"
else
  printf 'mglru: not present (CONFIG_LRU_GEN=%s)\n' "$(_cfg_val LRU_GEN)"
fi
if [ -r "$KB_PROC_TCP_CC" ]; then
  _cc="$(cat "$KB_PROC_TCP_CC" 2>/dev/null | tr -d '\r\n' || true)"
  _cc_avail=""
  [ -r "$KB_PROC_TCP_AVAIL" ] && _cc_avail="$(cat "$KB_PROC_TCP_AVAIL" 2>/dev/null | tr -d '\r\n' || true)"
  if [ -n "$_cc_avail" ]; then
    printf 'tcp_cong: %s (available: %s)\n' "${_cc:-unknown}" "$_cc_avail"
  else
    printf 'tcp_cong: %s\n' "${_cc:-unknown}"
  fi
fi
if [ -r "${KB_SYS_ZRAM_DIR}/comp_algorithm" ]; then
  _zcomp="$(cat "${KB_SYS_ZRAM_DIR}/comp_algorithm" 2>/dev/null | tr -d '\r\n' || true)"
  _zbytes="$(cat "${KB_SYS_ZRAM_DIR}/disksize" 2>/dev/null | tr -cd '0-9' || true)"
  _zmib="n/a"
  case "$_zbytes" in
    ''|*[!0-9]*) ;;
    *) _zmib="$(awk -v b="$_zbytes" 'BEGIN { printf "%.0f MiB", b / 1048576 }')" ;;
  esac
  printf 'zram: %s | disksize=%s\n' "${_zcomp:-unknown}" "$_zmib"
fi

printf '\n=== KMI / MODULE ERRORS (dmesg) ===\n'
_probe_dmesg_kmi
if [ "$_dmesg_ok" = "0" ]; then
  printf 'n/a (need root)\n'
elif [ -n "$_dmesg_out" ]; then
  printf '%s\n' "$_dmesg_out"
else
  printf 'none detected\n'
fi

printf '\n=== BACKUP & LAST FLASH ===\n'
_bdir="$(_resolve_backup_dir)"
if [ -n "$_bdir" ] && [ -d "$_bdir" ]; then
  _bcount=0
  for _bf in "${_bdir}/restore-kernel-"*.zip "${_bdir}/boot-"*.img; do
    [ -f "$_bf" ] && _bcount=$(( _bcount + 1 ))
  done
  printf 'backup_dir: %s (%s restore file(s))\n' "$_bdir" "$_bcount"
  if [ -r "${_bdir}/last-flash.log" ]; then
    grep -vE '^flashed_sha1' "${_bdir}/last-flash.log" 2>/dev/null | head -n14 || true
  else
    printf 'last-flash.log: not found\n'
  fi
else
  printf 'backup_dir: not found\n'
fi

if [ "$KB_DOCTOR" = "1" ]; then
  _run_doctor
fi
exit 0
