#!/system/bin/sh
# managed-by: kernel-builder-check
# Read-only on-device kernel health & feature verification script.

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
  local d=""
  if [ -n "$KB_BACKUP_DIR" ]; then
    printf '%s' "$KB_BACKUP_DIR"
    return 0
  fi
  for d in /sdcard/marble-kernel-backup /data/media/0/marble-kernel-backup /storage/emulated/0/marble-kernel-backup; do
    if [ -d "$d" ]; then
      printf '%s' "$d"
      return 0
    fi
  done
  return 0
}

printf '=== KERNEL & DEVICE ===\n'
if [ -n "${KB_UNAME_TEXT:-}" ]; then
  printf 'uname: %s\n' "$KB_UNAME_TEXT"
else
  printf 'uname: %s\n' "$(uname -a 2>/dev/null || echo unknown)"
fi
if command -v getprop >/dev/null 2>&1; then
  _dev="$(getprop ro.product.device 2>/dev/null | tr -d '\r\n' || true)"
  _slot="$(getprop ro.boot.slot_suffix 2>/dev/null | tr -d '\r\n' || true)"
  _and="$(getprop ro.build.version.release 2>/dev/null | tr -d '\r\n' || true)"
  _rom="$(getprop ro.build.display.id 2>/dev/null | tr -d '\r\n' | cut -c1-64 || true)"
  [ -n "$_dev" ] && printf 'device: %s\n' "$_dev"
  [ -n "$_slot" ] && printf 'slot: %s\n' "$_slot"
  [ -n "$_and" ] && printf 'android: %s\n' "$_and"
  [ -n "$_rom" ] && printf 'rom: %s\n' "$_rom"
fi

printf '\n=== ROOT & MODULES ===\n'
if [ -x "${KB_ADB_DIR}/ksud" ]; then
  _ksu_ver="$("${KB_ADB_DIR}/ksud" -V 2>/dev/null | head -n1 | tr -d '\r\n' || true)"
  printf 'ksud: %s\n' "${_ksu_ver:-installed}"
else
  printf 'ksud: not found\n'
fi
printf 'config: KSU=%s | SUSFS=%s | NOMOUNT=%s\n' \
  "$(_cfg_val KSU)" "$(_cfg_val KSU_SUSFS)" "$(_cfg_val NOMOUNT)"
if [ -r "$KB_PROC_MODULES" ]; then
  _mods="$(awk '$1 ~ /^(kernelsu|nomount|ntsync)/ { printf "%s ", $1 }' "$KB_PROC_MODULES" 2>/dev/null || true)"
  printf 'lkm loaded: %s\n' "${_mods:-none}"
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
_dmesg_out=""
_dmesg_ok="0"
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
exit 0
