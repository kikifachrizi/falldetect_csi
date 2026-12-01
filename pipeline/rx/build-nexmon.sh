#!/bin/bash
# Build nexmon toolchain + nexutil + nexmon_csi firmware (Makefile.rpi path, discussion #395).
# BUILD ONLY: does NOT install firmware, unmanage wlan0 or reload the driver (Wi-Fi/SSH/tunnel stay up).
set -euo pipefail
exec > >(tee -a "$HOME/nexmon-build.log") 2>&1
echo "=== START $(date) on $(hostname) kernel $(uname -r)"
export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -qq
sudo apt-get install -y -qq git libgmp3-dev gawk qpdf bison flex make autoconf libtool texinfo xxd libnl-3-dev libnl-genl-3-dev bc libssl-dev tcpdump
echo "=== armhf multiarch"
sudo dpkg --add-architecture armhf
sudo apt-get update -qq
sudo apt-get install -y -qq libc6:armhf libisl23:armhf libmpfr6:armhf libmpc3:armhf libstdc++6:armhf
sudo ln -sf /usr/lib/arm-linux-gnueabihf/libisl.so.23 /usr/lib/arm-linux-gnueabihf/libisl.so.10
sudo ln -sf /usr/lib/arm-linux-gnueabihf/libmpfr.so.6 /usr/lib/arm-linux-gnueabihf/libmpfr.so.4
echo "=== python2.7 from Debian stretch archive (temporary source, removed afterwards)"
if ! command -v python2.7 >/dev/null; then
  echo 'deb [signed-by=/usr/share/keyrings/debian-archive-removed-keys.gpg check-valid-until=no] http://archive.debian.org/debian/ stretch main' | sudo tee /etc/apt/sources.list.d/stretch-py27.list >/dev/null
  sudo apt-get update -qq || true
  sudo apt-get install -y -qq python2.7 || { sudo rm -f /etc/apt/sources.list.d/stretch-py27.list; echo "python2.7 FAILED"; exit 1; }
  sudo rm -f /etc/apt/sources.list.d/stretch-py27.list; sudo apt-get update -qq
fi
python2.7 --version
echo "=== nexmon toolchain"
cd "$HOME"; [ -d nexmon ] || git clone --depth=1 https://github.com/seemoo-lab/nexmon.git
cd nexmon; set +u; source setup_env.sh; set -u
grep -q 'python2.7' buildtools/b43-v3/debug/b43-beautifier || sed -i '1 s/$/2.7/' buildtools/b43-v3/debug/b43-beautifier
make
echo "=== nexutil (USE_VENDOR_CMD=1)"
cd "$NEXMON_ROOT/utilities/nexutil"; sudo -E make install USE_VENDOR_CMD=1; sudo setcap cap_net_admin+ep /usr/bin/nexutil
echo "=== nexmon_csi firmware (build only)"
cd "$NEXMON_ROOT/patches/bcm43455c0/7_45_189"; [ -d nexmon_csi ] || git clone --depth=1 https://github.com/seemoo-lab/nexmon_csi.git
cd nexmon_csi; make -f Makefile.rpi
ls -la *.bin 2>/dev/null || true
df -h / | tail -1
echo "=== BUILD_DONE $(date)"
