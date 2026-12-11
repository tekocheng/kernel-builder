#!/system/bin/sh
# managed-by: kernel-builder-ntsync
# Grant non-root access to /dev/ntsync on boot for Winlator / Wine / Proton.
if [ -e /dev/ntsync ]; then
  chmod 0666 /dev/ntsync
fi
