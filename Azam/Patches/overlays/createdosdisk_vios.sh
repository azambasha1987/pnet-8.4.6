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
    _IS_VIOSL2=0
    shopt -s nullglob
    for _yf in *.y*ml; do
        case "${_yf,,}" in *viosl2*|*iosvl2*) _IS_VIOSL2=1; break ;; esac
    done
    shopt -u nullglob
    if [ "$_IS_VIOSL2" -eq 0 ] && [ -r virtioa.qcow2 ]; then
        _hdr=$(dd if=virtioa.qcow2 bs=1024 count=1 2>/dev/null | LC_ALL=C tr -cd '[:print:]' | LC_ALL=C tr '[:upper:]' '[:lower:]')
        case "$_hdr" in *viosl2*|*iosvl2*) _IS_VIOSL2=1 ;; esac
    fi
    if [ "$_IS_VIOSL2" -eq 0 ]; then
        "$_NORM_BIN" vios_final_startup-config.txt || true
    fi
fi
cp /opt/unetlab/scripts/minidisk_initial .
MTOOLS_SKIP_CHECK=1 mcopy -o -i minidisk_initial vios_final_startup-config.txt ::/ios_config.txt
