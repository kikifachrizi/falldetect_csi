#!/usr/bin/env python3
"""Analisis & QC file CSV CSI (1 atau 2 RX sekaligus):
  1. Pemeriksaan Quality Gate Fase 0 (laju >= 90 Hz, loss < 5%, max gap < 100 ms, RSSI)
  2. Heatmap Amplitudo 52 Subcarrier LLTF (-26..+26)
  3. Energi Gerak 1-10 Hz (Butterworth bandpass 1-10 Hz, jendela 0.5 dtk, ambang 4x baseline)
  4. Jarak dari REF (L2 distance amplitudo ternormalisasi per paket thd REF B0 atau pre-buffer 5 dtk)
  5. Jeda Paket (ms) + penanda waktu GO / onset / end bila ada.

Contoh pakai:
  python csi_plot.py data/uji1.csv
  python csi_plot.py data/P1_R1_N5_rx1.csv data/P1_R1_N5_rx2.csv --ref data/S1_B0_REF
  python csi_plot.py data/P1_R1_N5 --ref data/S1_B0_REF --cue-log data/cue_log.csv
"""
import argparse, json, os, sys
import numpy as np
import pandas as pd
from scipy.signal import butter, filtfilt
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def load_csi_csv(fn):
    d = pd.read_csv(fn, on_bad_lines='skip')
    d = d[(d['sig_mode'] == 1) & (d['len'] == 128)].reset_index(drop=True)
    if len(d) < 20:
        raise ValueError(f'{fn}: terlalu sedikit paket valid ({len(d)})')
    raw = np.array([json.loads(x) for x in d['data']], dtype=float)
    H = raw[:, 1::2] + 1j * raw[:, 0::2]
    H = np.fft.fftshift(H, axes=1)
    k = np.arange(-32, 32)
    keep = (np.abs(k) >= 1) & (np.abs(k) <= 26)
    amp = np.abs(H[:, keep])
    ks = k[keep]

    tcol = 'host_time' if 'host_time' in d else 'local_timestamp'
    t_epoch = d[tcol].values.astype(float) / (1.0 if tcol == 'host_time' else 1e6)
    t = t_epoch - t_epoch[0]
    ids = d['id'].values.astype(int)
    rssi = d['rssi'].values.astype(float)
    return {'fn': fn, 'amp': amp, 'ks': ks, 't': t, 't_epoch': t_epoch, 'ids': ids, 'rssi': rssi}


def compute_features(item, ref_amp_norm=None, pre_sec=5.0):
    amp = item['amp']
    t = item['t']
    ids = item['ids']
    rssi = item['rssi']

    dur = max(float(t[-1] - t[0]), 1e-6)
    fs = len(t) / dur
    diffs = np.diff(ids)
    pos_diffs = diffs[diffs > 0]
    lost = int(np.sum(pos_diffs - 1)) if len(pos_diffs) else 0
    tot = len(ids) + lost
    loss_pct = (lost / max(tot, 1)) * 100.0
    dt_ms = np.diff(t) * 1000.0
    max_gap_ms = float(np.max(dt_ms)) if len(dt_ms) else 0.0

    # Normalisasi per paket (menghilangkan fluktuasi gain AGC global per paket)
    norm = np.linalg.norm(amp, axis=1, keepdims=True)
    amp_norm = amp / np.maximum(norm, 1e-9)

    # Profil REF: dari file --ref B0 jika ada, atau dari pre-buffer (5 dtk pertama)
    pre_mask = t <= min(pre_sec, dur * 0.35)
    if np.sum(pre_mask) < 10:
        pre_mask = np.arange(len(t)) < min(50, len(t))
    if ref_amp_norm is None:
        ref_vec = np.mean(amp_norm[pre_mask], axis=0, keepdims=True)
    else:
        ref_vec = ref_amp_norm

    # Fitur 1: Jarak dari REF (L2 distance yang diskalakan dengan sqrt(52) agar sebanding dengan Uji 1)
    dist_raw = np.linalg.norm(amp_norm - ref_vec, axis=1) * np.sqrt(amp.shape[1])
    w_half = max(3, int(round(0.25 * fs)))
    dist_ref = pd.Series(dist_raw).rolling(w_half, center=True, min_periods=1).mean().values

    # Fitur 2: Energi 1-10 Hz (Butterworth bandpass 1-10 Hz pada amp_norm, rata-rata energi jendela 0.5 s)
    nyq = max(0.5 * fs, 12.0)
    lo, hi = min(1.0 / nyq, 0.45), min(10.0 / nyq, 0.90)
    if lo < hi and len(t) > 30:
        b, a = butter(4, [lo, hi], btype='band')
        bp = filtfilt(b, a, amp_norm, axis=0)
    else:
        bp = amp_norm - np.mean(amp_norm, axis=0, keepdims=True)
    inst_energy = np.mean(bp ** 2, axis=1) * amp.shape[1]
    w_en = max(5, int(round(0.5 * fs)))
    energy_1_10 = pd.Series(inst_energy).rolling(w_en, center=True, min_periods=1).mean().values

    base_energy = float(np.median(energy_1_10[pre_mask])) if np.any(pre_mask) else float(np.median(energy_1_10))
    thr_energy = max(base_energy * 4.0, 1e-4)

    ok_q = (fs >= 90.0) and (loss_pct < 5.0) and (max_gap_ms < 100.0)
    item.update({
        'dur': dur, 'fs': fs, 'lost': lost, 'loss_pct': loss_pct,
        'max_gap_ms': max_gap_ms, 'dt_ms': dt_ms,
        'rssi_mean': float(np.mean(rssi)), 'rssi_std': float(np.std(rssi)),
        'dist_ref': dist_ref, 'energy_1_10': energy_1_10,
        'base_energy': base_energy, 'thr_energy': thr_energy,
        'amp_norm_mean': np.mean(amp_norm, axis=0, keepdims=True),
        'ok_q': ok_q,
    })
    return item


def resolve_files(targets):
    out = []
    for tg in targets:
        if os.path.isfile(tg):
            out.append(tg)
        else:
            base = tg[:-4] if tg.endswith('.csv') else tg
            cands = [f'{base}_rx1.csv', f'{base}_rx2.csv', f'{base}.csv']
            found = [c for c in cands if os.path.isfile(c)]
            if not found:
                raise FileNotFoundError(f'File tidak ditemukan untuk: {tg}')
            out.extend(found)
    return out


def find_go_offset(cue_log, clip_hint, t0_epoch):
    if not cue_log or not os.path.isfile(cue_log):
        return None
    try:
        cdf = pd.read_csv(cue_log)
        sub = cdf[cdf['clip_id'].astype(str).str.contains(clip_hint, na=False)]
        if len(sub) == 0:
            return None
        go_ep = float(sub.iloc[-1]['go_epoch'])
        rel = go_ep - t0_epoch
        return rel if -5.0 <= rel <= 120.0 else None
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser(description='Plot & QC CSI (Heatmap, Energi 1-10 Hz, Jarak REF, Jeda Paket).')
    ap.add_argument('files', nargs='+', help='File CSV atau prefix sesi (otomatis cari _rx1.csv & _rx2.csv)')
    ap.add_argument('--ref', default='', help='File/prefix B0 REF kosong untuk acuan Jarak dari REF')
    ap.add_argument('--cue-log', default='', help='File cue_log.csv untuk menggambar garis waktu GO')
    ap.add_argument('--pre', type=float, default=5.0, help='Durasi pre-buffer diam (default 5.0 s)')
    ap.add_argument('-o', '--out', default='', help='Nama file PNG output')
    args = ap.parse_args()

    csv_files = resolve_files(args.files)
    ref_files = resolve_files([args.ref]) if args.ref else []

    ref_vecs = {}
    for rf in ref_files:
        ritem = load_csi_csv(rf)
        compute_features(ritem, pre_sec=ritem['t'][-1])
        tag = 'rx2' if '_rx2' in rf else ('rx1' if '_rx1' in rf else 'default')
        ref_vecs[tag] = ritem['amp_norm_mean']

    items = []
    for cf in csv_files:
        it = load_csi_csv(cf)
        tag = 'rx2' if '_rx2' in cf else ('rx1' if '_rx1' in cf else 'default')
        rvec = ref_vecs.get(tag, ref_vecs.get('default', None))
        compute_features(it, ref_amp_norm=rvec, pre_sec=args.pre)
        items.append(it)

        verdict = 'PASS' if it['ok_q'] else 'WARN/FAIL'
        print(f"[{verdict}] {it['fn']}: {len(it['t'])} pkt | {it['dur']:.1f}s | {it['fs']:.1f}Hz | "
              f"loss {it['loss_pct']:.2f}% | max_gap {it['max_gap_ms']:.1f}ms | "
              f"RSSI {it['rssi_mean']:.1f}±{it['rssi_std']:.1f}dBm | "
              f"E_max={np.max(it['energy_1_10']):.4f} (thr={it['thr_energy']:.4f}) | "
              f"DistREF_max={np.max(it['dist_ref']):.2f} (akhir={np.mean(it['dist_ref'][-min(50, len(it['dist_ref'])):]):.2f})")

    ncols = len(items)
    fig, axes = plt.subplots(4, ncols, figsize=(11 * ncols, 10.5), sharex='col',
                             gridspec_kw={'height_ratios': [2.6, 1.4, 1.4, 1.0]}, squeeze=False)

    for col, it in enumerate(items):
        t = it['t']
        ks = it['ks']
        ax0, ax1, ax2, ax3 = axes[0, col], axes[1, col], axes[2, col], axes[3, col]
        verdict = 'PASS' if it['ok_q'] else 'WARN'

        im = ax0.imshow(it['amp'].T, aspect='auto', origin='lower', cmap='turbo',
                        extent=[t[0], t[-1], ks[0], ks[-1]])
        ax0.set_ylabel('Subcarrier LLTF')
        ax0.set_title(f"{os.path.basename(it['fn'])}  [{verdict}: {it['fs']:.1f} Hz | loss {it['loss_pct']:.1f}% | "
                      f"gap {it['max_gap_ms']:.0f} ms | RSSI {it['rssi_mean']:.0f} dBm]", fontsize=10, fontweight='bold')
        fig.colorbar(im, ax=ax0, pad=0.01)

        # Panel 2: Energi 1-10 Hz
        ax1.plot(t, it['energy_1_10'], color='#d97706', lw=1.3, label='Energi 1-10 Hz (0.5s)')
        ax1.axhline(it['thr_energy'], color='#dc2626', ls='--', lw=1.0, label=f"Ambang 4x ({it['thr_energy']:.4f})")
        ax1.fill_between(t, it['thr_energy'], it['energy_1_10'],
                         where=(it['energy_1_10'] >= it['thr_energy']), color='#f59e0b', alpha=0.25)
        ax1.set_ylabel('Energi 1–10 Hz\n(Gerak / Transient)')
        ax1.legend(loc='upper right', fontsize=8)
        ax1.grid(True, alpha=0.25)

        # Panel 3: Jarak dari REF
        ref_lbl = 'Jarak thd B0 REF' if args.ref else f'Jarak thd Pre-Buffer ({args.pre:.0f}s)'
        ax2.plot(t, it['dist_ref'], color='#2563eb', lw=1.3, label=ref_lbl)
        base_dist = float(np.median(it['dist_ref'][t <= min(args.pre, it['dur'] * 0.35)]))
        ax2.axhline(base_dist * 1.5, color='#1d4ed8', ls=':', lw=1.0, label=f'1.5x kosong ({base_dist * 1.5:.2f})')
        ax2.set_ylabel('Jarak dari REF\n(Keberadaan Tubuh)')
        ax2.legend(loc='upper right', fontsize=8)
        ax2.grid(True, alpha=0.25)

        # Panel 4: Jeda Paket (ms)
        ax3.plot(t[1:], it['dt_ms'], color='#4b5563', lw=0.8, label='Jeda antar paket (ms)')
        ax3.axhline(100.0, color='#dc2626', ls='--', lw=0.9, label='Batas Fase 0 (100 ms)')
        ax3.set_ylabel('Jeda Paket (ms)')
        ax3.set_xlabel('Waktu (detik)')
        ax3.set_yscale('log')
        ax3.legend(loc='upper right', fontsize=8)
        ax3.grid(True, alpha=0.25)

        clip_base = os.path.basename(it['fn']).replace('_rx1.csv', '').replace('_rx2.csv', '').replace('.csv', '')
        go_rel = find_go_offset(args.cue_log, clip_base, it['t_epoch'][0])
        if go_rel is not None:
            for ax in (ax0, ax1, ax2, ax3):
                ax.axvline(go_rel, color='#16a34a', ls='--', lw=1.2)
            ax1.text(go_rel + 0.15, ax1.get_ylim()[1] * 0.85, 'GO', color='#16a34a', fontweight='bold', fontsize=9)

    out = args.out
    if not out:
        base0 = csv_files[0].rsplit('.', 1)[0]
        if ncols > 1 and base0.endswith('_rx1'):
            base0 = base0[:-4] + '_dual'
        out = base0 + '_plot.png'
    fig.tight_layout()
    fig.savefig(out, dpi=120)
    print('-> Plot tersimpan:', out)


if __name__ == '__main__':
    main()
