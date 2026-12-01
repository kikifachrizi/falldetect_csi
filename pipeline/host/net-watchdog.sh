#!/bin/bash
# Leave a Wi-Fi with no real internet after 180 s (except Falldetect); capture TelU-Guest portal.
S=/run/netwd; mkdir -p $S
log(){ logger -t net-watchdog "$*"; }
online(){ [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://connectivitycheck.gstatic.com/generate_204)" = 204 ]; }
while true; do
  now=$(date +%s)
  # re-enable networks disabled more than 15 min ago
  if [ -f $S/disabled ]; then
    while read id t; do [ $((now - t)) -gt 900 ] && { wpa_cli -i wlan0 enable_network $id >/dev/null; log "re-enabled net $id"; } || echo "$id $t"; done < $S/disabled > $S/d.new; mv $S/d.new $S/disabled
  fi
  st=$(wpa_cli -i wlan0 status 2>/dev/null); ssid=$(sed -n 's/^ssid=//p' <<<"$st"); id=$(sed -n 's/^id=//p' <<<"$st")
  if [ -z "$ssid" ] || online; then rm -f $S/since
  else
    [ -f $S/since ] || { echo $now > $S/since; log "no internet on $ssid"; }
    if [ "$ssid" = "TelU-Guest" ] && [ ! -f $S/captured ]; then /usr/local/sbin/telu-capture.py && touch $S/captured && log "portal captured"; fi
    if [ -x /usr/local/sbin/telu-login.py ] && [ "$ssid" = "TelU-Guest" ]; then /usr/local/sbin/telu-login.py && online && { log "portal login OK"; rm -f $S/since; }; fi
    if [ -f $S/since ] && [ $((now - $(cat $S/since))) -gt 180 ] && [ "$ssid" != "Falldetect" ]; then
      log "leaving $ssid (id $id) for 15 min"; wpa_cli -i wlan0 disable_network $id >/dev/null; echo "$id $now" >> $S/disabled; rm -f $S/since $S/captured
    fi
  fi
  sleep 20
done
