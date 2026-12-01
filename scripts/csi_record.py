#!/usr/bin/env python3
"""Rekam CSI dari satu atau beberapa ESP32 (firmware csi_node / esp-csi) ke CSV tanpa GUI.
Mendukung mode durasi tetap (-d), mode klip sinkron ToF (--act, --pre, --post, --cue-log),
dan pemeriksaan otomatis Quality Gate Fase 0 saat selesai.

Contoh:
  # 1. Mode bebas (Ctrl+C untuk berhenti)
  python csi_record.py -p rx1=/dev/csi_rx1 -p rx2=/dev/csi_rx2 -o data/tes

  # 2. Mode Fase 1 / REF / Grid (durasi tetap 60 dtk dengan hitung mundur 5 dtk untuk keluar bilik)
  python csi_record.py -p rx1=/dev/csi_rx1 -p rx2=/dev/csi_rx2 --delay 5 -d 60 -o data/S1_B0_REF

  # 3. Mode Klip Fase 3 sinkron dengan protokol ToF (PRE 5s -> GO -> ACT -> POST 10s + log cue_log.csv)
  python csi_record.py -p rx1=/dev/csi_rx1 -p rx2=/dev/csi_rx2 --act 3 --pre 5 --post 10 \
      --cue-log data/cue_log.csv -o data/P1_R1_N5
"""
import argparse, math, os, socket, sys, threading, time

HEADER = ('host_time,type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,'
          'aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,secondary_channel,'
          'local_timestamp,ant,sig_len,rx_state,len,first_word,data\n')


class Sink:
    """Satu file CSV per node + statistik paket & Quality Gate Fase 0."""
    def __init__(self, label, path):
        self.label, self.path = label, path
        self.f = open(path, 'w', buffering=1)
        self.f.write(HEADER)
        self.ok = self.bad = self.lost = self.rep = 0
        self.last_id = None
        self.t_first = self.t_last = None
        self.max_gap_ms = 0.0
        self.non_monotonic = 0
        self.rssi_sum = 0.0
        self.rssi_sq = 0.0
        self.node = '?'
        self.recording_enabled = True
        self.lock = threading.Lock()

    def line(self, s, now):
        if s.startswith('CSI_NODE'):
            p = s.split(',')
            self.node = f'{p[1]} {p[3]} fw{p[4]}' if len(p) > 4 else s
            return
        if not self.recording_enabled:
            return
        if not s.startswith('CSI_DATA') or not s.endswith(']"'):
            if 'CSI_DATA' in s:
                self.bad += 1
            return
        parts = s.split(',', 5)
        if len(parts) < 5:
            self.bad += 1
            return
        try:
            pid = int(parts[1])
            rssi = float(parts[3])
        except ValueError:
            self.bad += 1
            return
        with self.lock:
            if self.last_id is not None and pid > self.last_id + 1:
                self.lost += pid - self.last_id - 1
            self.last_id = pid          # id turun = board restart, bukan paket hilang
            if self.t_first is None:
                self.t_first = now
            if self.t_last is not None:
                dt_ms = (now - self.t_last) * 1000.0
                if dt_ms < 0:
                    self.non_monotonic += 1
                elif dt_ms > self.max_gap_ms:
                    self.max_gap_ms = dt_ms
            self.t_last = now
            self.rssi_sum += rssi
            self.rssi_sq += rssi * rssi
            self.f.write(f'{now:.6f},{s}\n')
            self.ok += 1
            self.rep += 1

    def status(self, dt):
        with self.lock:
            r, self.rep = self.rep / max(dt, 1e-3), 0
        tot = self.ok + self.lost
        return (f'{self.label}[{self.node}] {r:5.1f}/s ok {self.ok} '
                f'hilang {self.lost} ({self.lost / max(tot, 1):.1%}) '
                f'gap_max {self.max_gap_ms:.0f}ms rusak {self.bad}')

    def quality_report(self):
        dur = (self.t_last - self.t_first) if (self.t_first and self.t_last and self.t_last > self.t_first) else 0.0
        rate = self.ok / dur if dur > 0 else 0.0
        tot = self.ok + self.lost
        loss_pct = (self.lost / tot * 100.0) if tot > 0 else 100.0
        rssi_mean = (self.rssi_sum / self.ok) if self.ok > 0 else float('nan')
        rssi_std = math.sqrt(max(0.0, self.rssi_sq / self.ok - rssi_mean ** 2)) if self.ok > 1 else 0.0

        ok_rate = rate >= 90.0
        ok_loss = loss_pct < 5.0
        ok_gap = self.max_gap_ms < 100.0 and self.ok > 0
        ok_time = self.non_monotonic == 0 and self.ok > 0
        all_ok = ok_rate and ok_loss and ok_gap and ok_time

        verdict = 'PASS' if all_ok else 'WARN/FAIL'
        reasons = []
        if not ok_rate: reasons.append(f'laju {rate:.1f}Hz < 90Hz')
        if not ok_loss: reasons.append(f'hilang {loss_pct:.1f}% >= 5%')
        if not ok_gap:  reasons.append(f'gap_max {self.max_gap_ms:.0f}ms >= 100ms')
        if not ok_time: reasons.append(f'timestamp mundur {self.non_monotonic}x')
        note = f' ({", ".join(reasons)})' if reasons else ' (semua syarat Fase 0 lolos)'

        return (f'  [{verdict}] {self.label} ({self.node}) -> {self.path}\n'
                f'         paket={self.ok} | durasi={dur:.2f}s | laju={rate:.1f}Hz | '
                f'hilang={self.lost} ({loss_pct:.2f}%) | gap_max={self.max_gap_ms:.1f}ms | '
                f'RSSI={rssi_mean:.1f}±{rssi_std:.1f}dBm | rusak={self.bad}{note}')

    def close(self):
        self.f.close()


def serial_reader(port, baud, sink, stop):
    import serial
    while not stop.is_set():
        try:
            ser = serial.Serial(port, baud, timeout=0.5)
        except Exception as e:
            print(f'\n[{sink.label}] buka {port} gagal: {e}; coba lagi 2 s')
            time.sleep(2)
            continue
        buf = b''
        try:
            while not stop.is_set():
                buf += ser.read(ser.in_waiting or 1)
                *lines, buf = buf.split(b'\n')
                now = time.time()
                for ln in lines:
                    sink.line(ln.decode('ascii', 'ignore').strip(), now)
        except Exception as e:          # board dicabut / reset -> sambung ulang
            if not stop.is_set():
                print(f'\n[{sink.label}] {port} putus: {e}; sambung ulang')
                time.sleep(1)
        finally:
            ser.close()


def udp_reader(port, prefix, sinks, stop, rec_enabled_fn):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
    s.bind(('0.0.0.0', port))
    s.settimeout(0.5)
    by_ip, names = {}, {}
    while not stop.is_set():
        try:
            data, (ip, _) = s.recvfrom(4096)
        except socket.timeout:
            continue
        now = time.time()
        for ln in data.decode('ascii', 'ignore').splitlines():
            ln = ln.strip()
            if ln.startswith('CSI_NODE'):
                names[ip] = ln.split(',')[1]
            if ip not in by_ip and ln.startswith(('CSI_DATA', 'CSI_NODE')):
                label = names.get(ip, ip.replace('.', '-'))
                sk = Sink(f'udp:{label}', out_path(prefix, label, True))
                sk.recording_enabled = rec_enabled_fn()
                by_ip[ip] = sk
                sinks.append(sk)
            if ip in by_ip:
                by_ip[ip].line(ln, now)


def out_path(prefix, label, multi):
    if not multi:
        return prefix if prefix.endswith('.csv') else prefix + '.csv'
    base = prefix[:-4] if prefix.endswith('.csv') else prefix
    return f'{base}_{label}.csv'


def main():
    ap = argparse.ArgumentParser(description='Perekam CSI multi-RX dengan Quality Gate & mode klip ToF.')
    ap.add_argument('-p', '--port', action='append',
                    help='/dev/ttyACM0 atau label=/dev/... (boleh berulang)')
    ap.add_argument('-b', '--baud', type=int, default=921600)
    ap.add_argument('--udp', type=int, help='port UDP untuk node yang kirim lewat WiFi')
    ap.add_argument('-o', '--out', default=time.strftime('csi_%Y%m%d_%H%M%S'))
    ap.add_argument('--delay', type=float, default=0.0,
                    help='hitung mundur (detik) sebelum mulai menyimpan paket (untuk keluar bilik)')
    ap.add_argument('-d', '--duration', type=float, default=0.0,
                    help='durasi rekam otomatis (detik), misal 60 untuk B0/REF atau 15 untuk Fase 2')
    ap.add_argument('--act', type=float, default=0.0,
                    help='mode klip sinkron ToF: durasi aksi (detik); otomatis pakai --pre dan --post')
    ap.add_argument('--pre', type=float, default=5.0,
                    help='durasi diam sebelum aba-aba GO pada mode --act (default: 5.0 dtk)')
    ap.add_argument('--post', type=float, default=10.0,
                    help='durasi diam setelah aksi pada mode --act (default: 10.0 dtk untuk cek tubuh tergeletak)')
    ap.add_argument('--cue-log', default='',
                    help='path file cue_log.csv untuk mencatat go_epoch/ready_epoch pada mode --act')
    ap.add_argument('--clip-id', default='',
                    help='nama clip_id di cue_log.csv (default: basename dari --out)')
    a = ap.parse_args()

    ports = a.port or ([] if a.udp else ['/dev/ttyACM0'])
    multi = len(ports) > 1 or bool(a.udp)
    os.makedirs(os.path.dirname(a.out) or '.', exist_ok=True)

    t_launch = time.time()
    rec_active = [a.delay <= 0]
    stop, sinks, threads = threading.Event(), [], []
    for i, spec in enumerate(ports):
        label, _, dev = spec.rpartition('=')
        label = label or (f'rx{i + 1}' if multi else 'rx')
        sk = Sink(label, out_path(a.out, label, multi))
        sk.recording_enabled = rec_active[0]
        sinks.append(sk)
        threads.append(threading.Thread(target=serial_reader, args=(dev, a.baud, sk, stop), daemon=True))
        print(f'{label}: {dev} -> {sk.path}')
    if a.udp:
        threads.append(threading.Thread(target=udp_reader, args=(a.udp, a.out, sinks, stop, lambda: rec_active[0]), daemon=True))
        print(f'UDP :{a.udp} -> {a.out}_<nama>.csv')
    for t in threads:
        t.start()

    try:
        if a.delay > 0:
            for rem in range(int(math.ceil(a.delay)), 0, -1):
                print(f'\r[PERSIAPAN] Mulai merekam dalam {rem} dtk...   ', end='', flush=True)
                time.sleep(min(1.0, a.delay))
            print('\r[MULAI] Rekaman aktif!                           ')
            for s in sinks:
                s.recording_enabled = True
            rec_active[0] = True

        t_ready = time.time()
        total_dur = (a.pre + a.act + a.post) if a.act > 0 else a.duration
        go_fired = False
        t_go = None

        if a.act > 0:
            print(f'[MODE KLIP] PRE {a.pre:.0f}s (Partisipan DIAM) -> GO -> AKSI {a.act:.0f}s -> POST {a.post:.0f}s (total {total_dur:.0f}s)\a')
        elif total_dur > 0:
            print(f'merekam selama {total_dur:.1f} dtk... (Ctrl+C untuk berhenti lebih awal)')
        else:
            print('merekam... Ctrl+C untuk berhenti')

        t_rep = time.time()
        while True:
            time.sleep(0.2)
            now = time.time()
            elapsed = now - t_ready

            if a.act > 0 and not go_fired and elapsed >= a.pre:
                go_fired = True
                t_go = now
                sys.stdout.write('\n>>> GO <<< (Mulai aksi sekarang!)\a\n')
                sys.stdout.flush()
                if a.cue_log:
                    os.makedirs(os.path.dirname(a.cue_log) or '.', exist_ok=True)
                    need_hdr = not os.path.exists(a.cue_log)
                    cid = a.clip_id or os.path.basename(a.out[:-4] if a.out.endswith('.csv') else a.out)
                    with open(a.cue_log, 'a') as cf:
                        if need_hdr:
                            cf.write('clip_id,go_epoch,ready_epoch,launch_epoch,act_s\n')
                        cf.write(f'{cid},{t_go:.6f},{t_ready:.6f},{t_launch:.6f},{a.act}\n')

            if now - t_rep >= 1.0:
                rem_str = f' [{elapsed:.0f}/{total_dur:.0f}s]' if total_dur > 0 else ''
                print('\r' + ' | '.join(s.status(now - t_rep) for s in list(sinks)) + rem_str + '   ',
                      end='', flush=True)
                t_rep = now

            if total_dur > 0 and elapsed >= total_dur:
                sys.stdout.write('\a')
                break
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=2)
        print('\n--- Ringkasan Quality Gate Fase 0 ---')
        for s in sinks:
            s.close()
            print(s.quality_report())


if __name__ == '__main__':
    main()
