#!/bin/bash
# createdosdisk.sh <node dir>: put the node's startup config on the vIOS config disk.
# mtools writes into the FAT16 image directly (no loop mount), so this
# runs as www-data with no root. The image is a partitionless FAT16
# "superfloppy" (filesystem at offset 0).
set -e
cd "$1"
pwd

# Cisco IOSv (vios) omits `no shutdown` on exported active Ethernet ports yet
# cold-boots every Ethernet port `shutdown`. Normalize ios_config.txt strictly
# for vios routers (never viosl2 switches) using YAML or qcow2 backing header.
_NORM_BIN="/usr/local/bin/pnet-vios-config-normalize.py"
if [ -f ios_config.txt ] && [ -x "$_NORM_BIN" ]; then
    _IS_VIOS_ROUTER=0
    shopt -s nullglob
    for _yf in *.y*ml; do
        _ylc="${_yf,,}"
        case "$_ylc" in
            *viosl2*|*iosvl2*) ;;
            vios*|iosv*) _IS_VIOS_ROUTER=1; break ;;
        esac
    done
    shopt -u nullglob
    if [ "$_IS_VIOS_ROUTER" -eq 0 ] && [ -r virtioa.qcow2 ]; then
        _hdr=$(dd if=virtioa.qcow2 bs=1024 count=1 2>/dev/null | LC_ALL=C tr -cd '[:print:]' | LC_ALL=C tr '[:upper:]' '[:lower:]')
        case "$_hdr" in
            *viosl2*|*iosvl2*) ;;
            */vios*|*/iosv*|*[-_]vios*|*[-_]iosv*) _IS_VIOS_ROUTER=1 ;;
        esac
    fi
    if [ "$_IS_VIOS_ROUTER" -eq 1 ]; then
        "$_NORM_BIN" ios_config.txt || true
    fi
fi

cp /opt/unetlab/scripts/minidisk.bz2 .
bzip2 -df minidisk.bz2
MTOOLS_SKIP_CHECK=1 mcopy -o -i minidisk ios_config.txt ::/ios_config.txt
