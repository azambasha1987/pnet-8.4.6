FROM splunk:9.4-orig

USER root

RUN microdnf install -y --setopt=tsflags=nodocs iproute iputils procps-ng \
    && microdnf clean all \
    && rm -rf /var/cache/yum /var/cache/dnf \
    && ([ -e /sbin/ip ] || ln -sf /usr/sbin/ip /sbin/ip) \
    && touch /node_shell.sh \
    && chmod 0755 /node_shell.sh \
    && if [ ! -e /opt/splunk/bin/splunk.real ]; then mv /opt/splunk/bin/splunk /opt/splunk/bin/splunk.real; fi \
    && printf '%s\n' \
        '#!/bin/sh' \
        'if [ "$(id -u)" = "0" ] && [ "$1" = "status" ]; then' \
        '    exec su -s /bin/sh splunk -c '\''exec /opt/splunk/bin/splunk.real "$@"'\'' sh "$@"' \
        'fi' \
        'exec /opt/splunk/bin/splunk.real "$@"' > /opt/splunk/bin/splunk \
    && chown splunk:splunk /opt/splunk/bin/splunk \
    && chmod 0755 /opt/splunk/bin/splunk \
    && printf '%s\n' \
        '#!/bin/sh' \
        'exec sudo -E -H -u ansible /sbin/entrypoint.sh "$@"' > /sbin/pnet-entrypoint.sh \
    && chmod 0755 /sbin/pnet-entrypoint.sh

ENV MALLOC_ARENA_MAX=2
LABEL org.azamlabs.pnet_splunk_patched="2"
ENTRYPOINT ["/sbin/pnet-entrypoint.sh"]
CMD ["start-service"]
