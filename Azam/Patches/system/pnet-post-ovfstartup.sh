#!/bin/sh
# Post-ovfstartup enforcement: keeps KVM halt_poll_ns=0 and re-asserts sysctl
# precedence (zz-pnetlab-qemu.conf) after /opt/ovf/ovfstartup.sh runs `pnetlab-ctl host-tune apply`
# and sets halt_poll_ns=10000 on every boot.
# Note: /etc/udev/rules.d/80-ifupdown.rules stays untouched under pnetlab-host-tune ownership;
# dracut module 99pnetlabclean strips 80-ifupdown.rules from initrd only.
if [ -w /sys/module/kvm/parameters/halt_poll_ns ]; then
    cur=$(cat /sys/module/kvm/parameters/halt_poll_ns 2>/dev/null || echo "")
    if [ "$cur" != "0" ]; then
        echo 0 > /sys/module/kvm/parameters/halt_poll_ns 2>/dev/null || true
    fi
fi
if [ -f /etc/sysctl.d/zz-pnetlab-qemu.conf ]; then
    sysctl --system >/dev/null 2>&1 || true
fi
# Prevent any lab node on pnet0 from spoofing the physical LAN router (192.168.1.1)
# or sending rogue DHCP server replies (UDP sport 67) out the physical uplink.
if command -v ebtables >/dev/null 2>&1; then
    UPLINK=$(ip -o link show master pnet0 2>/dev/null | awk -F': ' '!/vunl|tap|veth|docker/ {print $2; exit}')
    UPLINK=${UPLINK%%@*}
    GW_IP=$(ip -4 route show default 2>/dev/null | awk '/^default/ {for (i=1;i<=NF;i++) if ($i=="via") {print $(i+1); exit}}')
    if [ -n "$UPLINK" ] && ip link show "$UPLINK" >/dev/null 2>&1; then
        ebtables -N PNETLAB-GW-GUARD 2>/dev/null || true
        ebtables -F PNETLAB-GW-GUARD 2>/dev/null || true
        if [ -n "$GW_IP" ]; then
            ebtables -A PNETLAB-GW-GUARD -p ARP -o "$UPLINK" --arp-ip-src "$GW_IP" -j DROP 2>/dev/null || true
            ebtables -A PNETLAB-GW-GUARD -p IPv4 -o "$UPLINK" --ip-src "$GW_IP" -j DROP 2>/dev/null || true
        fi
        ebtables -A PNETLAB-GW-GUARD -p IPv4 -o "$UPLINK" --ip-proto udp --ip-sport 67 -j DROP 2>/dev/null || true
        while ebtables -D FORWARD -j PNETLAB-GW-GUARD 2>/dev/null; do :; done
        ebtables -I FORWARD 1 -j PNETLAB-GW-GUARD 2>/dev/null || true
    fi
fi
exit 0
