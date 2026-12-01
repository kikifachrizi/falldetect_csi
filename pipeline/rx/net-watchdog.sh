#!/bin/bash
# NetworkManager version (RPi OS Bookworm) of net-watchdog for RX1/RX2.
# - On TelU-Guest without internet: run portal login.
# - TelU-Guest without internet > 180 s: reconnect (never blocked). Other SSIDs (not Falldetect): block 15 min.
# - wlan0 disconnected ~60 s: actively nmcli con up preconfigured, then TelU-Guest.
S=/run/netwd; mkdir -p $S
log(){ logger -t net-watchdog "$*"; }
online(){ [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://connectivitycheck.gstatic.com/generate_204)" = 204 ]; }
while true; do
  now=$(date +%s)
  # unblock profiles blocked > 15 min
  if [ -f $S/blocked ]; then
    while IFS='|' read -r con t; do
      if [ $((now - t)) -gt 900 ]; then nmcli con mod "$con" connection.autoconnect yes; log "unblocked $con"; else echo "$con|$t"; fi
    done < $S/blocked > $S/b.new; mv $S/b.new $S/blocked
  fi
  con=$(nmcli -t -f NAME,DEVICE con show --active | awk -F: '$2=="wlan0"{print $1}')
  # wlan0 not connected for 3 rounds (~60 s) -> actively bring up Falldetect, then TelU-Guest
  if [ -z "$con" ]; then
    d=$(( $(cat $S/disc 2>/dev/null || echo 0) + 1 )); echo $d > $S/disc
    if [ $d -ge 3 ]; then
      log "wlan0 disconnected ~60 s, reconnecting"
      nmcli dev set wlan0 autoconnect yes >/dev/null 2>&1; nmcli dev wifi rescan ifname wlan0 >/dev/null 2>&1; sleep 3
      for c in preconfigured TelU-Guest; do nmcli -w 25 con up "$c" ifname wlan0 >/dev/null 2>&1 && { log "connected $c"; systemctl restart cloudflared; break; }; done
      echo 0 > $S/disc
    fi
  else echo 0 > $S/disc; fi
  # silent link loss: associated but gateway unreachable for 3 rounds (~60 s) -> reconnect
  gw=$(ip -4 route show default dev wlan0 2>/dev/null | awk '{print $3; exit}')
  if [ -n "$con" ] && [ -n "$gw" ] && ! ping -c2 -W2 "$gw" >/dev/null 2>&1 && ! online; then
    n=$(( $(cat $S/gwfail 2>/dev/null || echo 0) + 1 )); echo $n > $S/gwfail
    if [ $n -ge 3 ]; then log "gateway $gw unreachable on $con, reconnecting"; nmcli con up "$con" >/dev/null 2>&1; echo 0 > $S/gwfail; fi
  else echo 0 > $S/gwfail; fi
  ssid=$(nmcli -g 802-11-wireless.ssid con show "$con" 2>/dev/null)
  if [ -z "$con" ] || online; then rm -f $S/since
  else
    [ -f $S/since ] || { echo $now > $S/since; log "no internet on $ssid ($con)"; }
    if [ "$ssid" = "TelU-Guest" ] && [ ! -f $S/captured ] && [ -x /usr/local/sbin/telu-capture.py ]; then /usr/local/sbin/telu-capture.py && touch $S/captured && log "portal captured"; fi
    if [ "$ssid" = "TelU-Guest" ] && [ -x /usr/local/sbin/telu-login.py ]; then /usr/local/sbin/telu-login.py && online && { log "portal login OK"; rm -f $S/since; }; fi
    # TelU-Guest is the field fallback: never block it, just reconnect it
    if [ -f $S/since ] && [ $((now - $(cat $S/since))) -gt 180 ] && [ "$ssid" = "TelU-Guest" ]; then
      log "no internet on TelU-Guest > 180 s, reconnecting"; nmcli con up "$con" >/dev/null 2>&1; rm -f $S/since $S/captured
    elif [ -f $S/since ] && [ $((now - $(cat $S/since))) -gt 180 ] && [ "$ssid" != "Falldetect" ]; then
      log "leaving $ssid ($con) for 15 min"; nmcli con mod "$con" connection.autoconnect no; nmcli con down "$con" >/dev/null
      echo "$con|$now" >> $S/blocked; rm -f $S/since $S/captured
    fi
  fi
  sleep 20
done
