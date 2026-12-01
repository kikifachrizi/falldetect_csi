#!/bin/bash
# Activate firewall + sshd hardening with a 3-minute automatic rollback (cancel with: systemctl stop rx-rollback.timer)
set -e
systemd-run --quiet --on-active=180 --unit=rx-rollback /bin/sh -c 'nft flush ruleset; rm -f /etc/ssh/sshd_config.d/10-hardening.conf; systemctl disable nftables; systemctl reload ssh; logger -t rx-harden "ROLLED BACK"'
cp /etc/ssh/sshd_config.d/10-hardening.conf.rx /etc/ssh/sshd_config.d/10-hardening.conf
sshd -t && systemctl reload ssh
cp /etc/nftables.conf.rx /etc/nftables.conf && nft -f /etc/nftables.conf && systemctl enable nftables >/dev/null 2>&1
echo "HARDEN_APPLIED (rollback in 180 s unless confirmed)"
