#!/bin/bash
# createdosdisk_vios.sh <node dir>: put the node's startup config on the vIOS config disk.
# mtools writes into the FAT16 image directly (no loop mount), so this
# runs as www-data with no root. The image is a partitionless FAT16
# "superfloppy" (filesystem at offset 0).
set -e
cd "$1"
pwd
_NORM_BIN="/usr/local/bin/pnet-vios-config-normalize.py"
if [ -f vios_final_startup-config.txt ] && [ -x "$_NORM_BIN" ]; then
    "$_NORM_BIN" vios_final_startup-config.txt || true
fi
cp /opt/unetlab/scripts/minidisk_initial .
MTOOLS_SKIP_CHECK=1 mcopy -o -i minidisk_initial vios_final_startup-config.txt ::/ios_config.txt
