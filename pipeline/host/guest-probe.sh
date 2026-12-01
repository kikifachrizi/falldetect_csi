#!/bin/bash
# Hop to TelU-Guest, try portal login, verify internet + cloudflared, return to Falldetect. Hard return after 150 s.
R=/var/log/telu-portal/probe-result.txt; : > $R
( sleep 150; wpa_cli -i wlan0 select_network 1; wpa_cli -i wlan0 enable_network all; systemctl start net-watchdog ) >/dev/null 2>&1 &
G=$!
systemctl stop net-watchdog; rm -f /run/netwd/disabled
wpa_cli -i wlan0 enable_network 0 >/dev/null; wpa_cli -i wlan0 select_network 0 >/dev/null
for i in $(seq 1 30); do ip -4 a show wlan0 | grep -q "inet 10.20." && break; sleep 2; done
ip -4 -br a show wlan0 >> $R; sleep 3
echo "login: $(/usr/local/sbin/telu-login.py 2>&1 | tail -1)" >> $R
sleep 3
echo "generate_204: $(curl -s -m 6 -o /dev/null -w '%{http_code}' http://connectivitycheck.gstatic.com/generate_204)" >> $R
t0=$(date '+%Y-%m-%d %H:%M:%S'); systemctl restart cloudflared
for i in $(seq 1 20); do journalctl -u cloudflared --since "$t0" | grep -q "Registered tunnel" && break; sleep 2; done
echo "tunnel: $(journalctl -u cloudflared --since "$t0" | grep -c 'Registered tunnel') connections registered" >> $R
wpa_cli -i wlan0 select_network 1 >/dev/null; wpa_cli -i wlan0 enable_network all >/dev/null
kill $G 2>/dev/null; systemctl start net-watchdog
