#!/bin/bash
check() {
    [[ -e /etc/udev/rules.d/80-ifupdown.rules \
       || -e /usr/lib/udev/rules.d/80-ifupdown.rules \
       || -e /lib/udev/rules.d/80-ifupdown.rules \
       || -e /etc/udev/rules.d/70-eve-nicorder-net.rules \
       || -e /etc/udev/rules.d/70-eve-primary-net.rules ]] && return 0
    return 255
}
depends() {
    echo udev-rules
    return 0
}
install() {
    [ -n "${initdir:-}" ] || return 1
    rm -f "${initdir}/etc/udev/rules.d/80-ifupdown.rules" \
          "${initdir}/usr/lib/udev/rules.d/80-ifupdown.rules" \
          "${initdir}/lib/udev/rules.d/80-ifupdown.rules" \
          "${initdir}/etc/udev/rules.d/70-eve-nicorder-net.rules" \
          "${initdir}/etc/udev/rules.d/70-eve-primary-net.rules" \
          "${initdir}/usr/lib/udev/rules.d/70-eve-nicorder-net.rules" \
          "${initdir}/usr/lib/udev/rules.d/70-eve-primary-net.rules" \
          "${initdir}/lib/udev/rules.d/70-eve-nicorder-net.rules" \
          "${initdir}/lib/udev/rules.d/70-eve-primary-net.rules"
    return 0
}
