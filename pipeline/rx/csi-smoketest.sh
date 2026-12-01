#!/bin/bash
# csi-on, capture N packets for up to 30 s, then ALWAYS csi-off.
CH=${1:-36/20}; MAC=${2:-}; LOG=/var/log/csi-smoketest.log
{ echo "=== $(date)"; P=/var/tmp/csi-smoke-$$.pcap; /usr/local/sbin/csi-on "$CH" $MAC && timeout 30 tcpdump -Z root -i wlan0 -nn -c 200 -w $P dst port 5500; echo "tcpdump rc=$?"; ls -la $P; tcpdump -r $P -nn 2>/dev/null | head -3; echo "count=$(tcpdump -r $P 2>/dev/null | wc -l)"; rm -f $P; /usr/local/sbin/csi-off; echo "=== DONE $(date)"; } >>"$LOG" 2>&1
