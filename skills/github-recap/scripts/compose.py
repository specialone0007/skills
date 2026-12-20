"""Compose an original soundtrack for the recap video: synthesized from scratch, no samples.

Usage: python compose.py <timeline.json> <out.wav> [calm|bright|none]
  timeline.json is written by record.mjs from the page.

calm (the default): calm and warm. A deep held bass, a soft eighth-note pulse and a slow pad in
G minor at 128 BPM, no pounding kick.
bright: the same pulse and sound effects in G major, with a lighter pad.
none: no music, only what the picture plays.

The video plays the rest in every style: every number that locks in rings a chime, every digit
that stops gives a soft tick, every chart bar that rises plays a note (taller bar, higher note),
and every card change gets four soft pulses of air on the last beat, humming the incoming chord,
which rings on as the card lands. All of it comes from the page's timeline.
"""
import os, sys, json, numpy as np
from scipy.signal import butter, sosfilt, oaconvolve
from scipy.io import wavfile

if len(sys.argv) < 3:
    sys.exit(__doc__)
TL = json.load(open(sys.argv[1], encoding='utf-8'))
OUT = sys.argv[2]
STYLE = sys.argv[3] if len(sys.argv) > 3 else 'calm'
if STYLE not in ('calm', 'bright', 'none'):
    sys.exit(f'unknown soundtrack style "{STYLE}": use calm, bright or none')
BARS, BPM, OUTRO = TL['bars'], float(TL['bpm']), TL['outro_bars']
INTRO = TL.get('intro_bars', 2)
SR = 44100
BEAT = 60 / BPM
BAR = 4 * BEAT
N = int((BARS * BAR + 3.0) * SR)
rng = np.random.default_rng(7)

bed = np.zeros((N, 2))      # bass, pulse, pad, hats
fx = np.zeros((N, 2))       # what the picture plays: chimes, ticks, bar notes, card changes


def hz(m):
    return 440 * 2 ** ((m - 69) / 12)


def filt(x, f, kind='low', order=2):
    return sosfilt(butter(order, f, kind, fs=SR, output='sos'), x, axis=0)


def env(n, a, d, hold=0.0):
    t = np.arange(n) / SR
    e = np.minimum(1, t / max(a, 1e-4))
    return e * np.where(t < hold, 1, np.exp(-(t - np.minimum(t, hold)) / d))


def osc(f, n, shape='saw', detune=0.0):
    t = np.arange(n) / SR
    ph = (t * f * (1 + detune)) % 1
    if shape == 'saw':
        return 2 * ph - 1
    if shape == 'tri':
        return 4 * np.abs(ph - .5) - 1
    return np.sin(2 * np.pi * ph)


def put(buf, sig, t, gain=1.0, pan=0.0):
    i = int(round(t * SR))
    if i >= N or i < 0:
        return
    sig = sig[: N - i] * gain
    buf[i:i + len(sig), 0] += sig * np.cos((pan + 1) * np.pi / 4)
    buf[i:i + len(sig), 1] += sig * np.sin((pan + 1) * np.pi / 4)


if STYLE == 'bright':
    # G major: G, D, Em, C, one chord a bar; major pentatonic for chart bars; a lighter, more open pad
    PROG = [(31, [55, 59, 62, 67]), (26, [54, 57, 62, 66]), (28, [55, 59, 64, 67]), (24, [55, 60, 64, 67])]
    SCALE = [67, 69, 71, 74, 76, 79, 81, 83, 86, 88]
    PAD_CUT, PLUCK_CUT = 1800, 1300
else:
    # G minor: Gm, Eb, Bb, F, one chord a bar
    PROG = [(31, [55, 58, 62, 67]), (27, [55, 58, 63, 67]), (34, [53, 58, 62, 65]), (29, [53, 57, 60, 65])]
    SCALE = [67, 70, 72, 74, 77, 79, 82, 84, 86, 89]      # G minor pentatonic, two octaves, for chart bars
    PAD_CUT, PLUCK_CUT = 1100, 900


def chord_at(t):
    return PROG[int(t // BAR) % 4]


outro_start = BARS - OUTRO
for b in range(BARS + 1):
    t0 = b * BAR
    root, chord = PROG[b % 4]
    last = b == BARS
    intro, outro = b < INTRO, b >= outro_start

    # deep held bass: sine with a touch of second harmonic, handing over softly at each bar
    n = int((BAR + 0.6) * SR) if not last else int(3.0 * SR)
    t = np.arange(n) / SR
    tail = np.clip(1 - (t - BAR) / 0.6, 0, 1) if not last else 1
    f = hz(root + 12)
    sub = (np.sin(2 * np.pi * f * t) + 0.25 * np.sin(4 * np.pi * f * t)) * env(n, 0.12, 0.9 if last else 6.0) * tail
    put(bed, sub, t0, 0.11 if not intro else 0.08)

    # slow pad: detuned saws, low-passed so it stays warm and dark
    pad = sum(osc(hz(m), n, 'saw', d) for m in chord for d in (-0.004, 0.0, 0.004))
    pad = filt(pad, PAD_CUT if not intro else 800) * env(n, 0.45, 2.5 if last else 5.0) * tail
    put(bed, pad, t0, 0.022, -0.25); put(bed, pad, t0 + 0.011, 0.020, 0.25)
    if last:
        continue

    # soft eighth-note pulse: muted plucks, on-beats a little louder (as in the promo)
    if b >= 1:
        level = 0.5 if (b == 1 or outro) else 1.0
        for e8 in range(8):
            n = int(0.24 * SR)
            m = root + 24 + (12 if e8 % 4 == 3 else 0)
            pl = filt(osc(hz(m), n, 'saw') + 0.5 * osc(hz(m), n, 'sine'), PLUCK_CUT) * env(n, 0.003, 0.09)
            put(bed, pl, t0 + e8 * BEAT / 2, 0.16 * level * (1.0 if e8 % 2 == 0 else 0.55), -0.1 if e8 % 2 else 0.1)

    # very soft hats on the eighths once the stats start, dark rather than bright
    if not intro and not outro:
        for e8 in range(8):
            n = int(0.06 * SR); tt = np.arange(n) / SR
            h = filt(filt(rng.standard_normal(n), 6000, 'high'), 10000) * np.exp(-tt * 70)
            put(bed, h, t0 + e8 * BEAT / 2, 0.035 if e8 % 2 else 0.02, 0.3)


# ---- what the picture plays
def bell(m, dur=1.6, bright=1.0):
    n = int(dur * SR); t = np.arange(n) / SR; f = hz(m)
    s = (np.sin(2 * np.pi * f * t) + 0.4 * bright * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 6)
         + 0.12 * bright * np.sin(2 * np.pi * 3.01 * f * t) * np.exp(-t * 11))
    return s * env(n, 0.002, dur / 3.5)


for tl in TL.get('landings', []):          # a number locks in: a soft two-note chime from the chord
    _, chord = chord_at(tl + 0.01)
    put(fx, bell(chord[3] + 12, 2.0), tl, 0.13, -0.15)
    put(fx, bell(chord[1] + 12, 2.0, 0.6), tl, 0.06, 0.2)

for tk in TL.get('ticks', []):              # a digit passes: a tiny wooden tick, softer when they come fast
    when, speed = (tk[0], tk[1]) if isinstance(tk, list) else (tk, 0)
    n = int(0.04 * SR); t = np.arange(n) / SR
    tick = (filt(rng.standard_normal(n), [1800, 4200], 'band') * 0.6 + np.sin(2 * np.pi * 1500 * t)) * np.exp(-t * 160)
    put(fx, tick, when, 0.05 * min(1.0, (8 / speed) ** 0.5 if speed > 8 else 1.0), 0.2)

for tp, h in TL.get('pops', []):            # a chart bar rises: a plucked note, taller bar = higher note
    m = SCALE[int(round(h * (len(SCALE) - 1)))]
    n = int(0.5 * SR)
    pl = filt(osc(hz(m), n, 'tri') + 0.3 * osc(hz(m), n, 'sine'), 2500) * env(n, 0.002, 0.16)
    put(fx, pl, tp, 0.07, -0.3 + 0.6 * h)

for tg, h in TL.get('grid', []):            # the year grid: a soft mallet note per week, busier week = higher
    m = SCALE[int(round(h * (len(SCALE) - 1)))]
    n = int(0.35 * SR); t = np.arange(n) / SR
    mallet = (np.sin(2 * np.pi * hz(m) * t) + 0.2 * np.sin(2 * np.pi * 4 * hz(m) * t) * np.exp(-t * 30)) * env(n, 0.002, 0.09)
    put(fx, mallet, tg, 0.05, -0.4 + 0.8 * h)

# ---- card changes. The card rises over the two beats before the downbeat. On the last of those
# beats, four soft sixteenth-note pulses of air rise evenly, humming the incoming chord, and as
# the card lands that chord rings on softly. They sit in a small room; the music dips a little
# under the pulses and is back to full on the downbeat.
tr = np.zeros((N, 2))       # the card-change sounds, before the room
duck = np.ones(N)           # the music's level, dipped under the pulses
WARM = [(300, 900), (600, 1800), (1200, 3600), (2400, 6000)]
PULSE_GAIN, PULSE_STEPS, RING_GAIN = 0.07, [0.45, 0.55, 0.68, 0.82], 0.08


def rms_norm(x):
    return x / (np.sqrt((x ** 2).mean()) + 1e-12)


def chord_air(chord, n, colour, hum, width=0.01):
    """air through the warm bands (colour 0 -> 1 climbs from the lowest band to the highest),
    blended with narrow bands on the chord's notes; hum is how much of it is the chord"""
    noise = rng.standard_normal(n)
    k = colour * (len(WARM) - 1)
    air = rms_norm(sum(rms_norm(filt(noise, list(b), 'band')) * np.exp(-((k - j) ** 2) / 0.5) for j, b in enumerate(WARM)))
    notes = [chord[1] + 12, chord[2] + 12, chord[3] + 12, chord[3] + 24]
    tone = rms_norm(sum(rms_norm(filt(noise, [hz(m) * (1 - width), hz(m) * (1 + width)], 'band')) for m in notes))
    return hum * tone + (1 - hum) * air


def duck_at(tc, depth, pre, post):
    a, b = max(0, int((tc - pre) * SR)), min(N, int((tc + 5 * post) * SR))
    t = np.arange(a, b) / SR - tc
    shape = np.where(t < 0, np.clip(1 + t / pre, 0, 1) ** 2, np.exp(-t / post))
    duck[a:b] = np.minimum(duck[a:b], 1 - depth * shape)


def room(x, rt60=1.1, wet=0.28):
    """a small, soft room: decaying stereo noise as the impulse response, 12 ms in front"""
    n = int(rt60 * SR); t = np.arange(n) / SR
    ir = filt(rng.standard_normal((n, 2)), 5000) * np.exp(-t * 6.9 / rt60)[:, None]
    ir = np.vstack([np.zeros((int(0.012 * SR), 2)), ir / np.sqrt((ir ** 2).sum(0))])
    return x + wet * np.stack([oaconvolve(x[:, c], ir[:, c])[:N] for c in (0, 1)], 1)


for cb in TL.get('cut_bars', []):
    tc = cb * BAR
    root, chord = chord_at(tc + 0.01)
    n = int(0.4 * SR); t = np.arange(n) / SR
    pulse = np.minimum(1, t / 0.010) ** 2 * np.exp(-np.maximum(0, t - 0.010) / 0.06)
    for k, lvl in enumerate(PULSE_STEPS):
        put(tr, chord_air(chord, n, 0.2 + 0.2 * k, 0.6) * pulse * lvl, tc - BEAT + k * BEAT / 4, PULSE_GAIN)
    n = int(1.4 * SR)
    put(tr, chord_air(chord, n, 0.6, 1, width=0.004) * env(n, 0.012, 0.28), tc, RING_GAIN)
    duck_at(tc - BEAT / 4, 0.2, 0.25, 0.06)

fx += room(tr)
mix = (0 if STYLE == 'none' else bed * duck[:, None]) + fx
mix = filt(mix, 11000, 'low', 4)            # keep the top end soft
mix = np.tanh(mix * 1.2) / np.tanh(1.2)
fade = int(2.5 * SR)
mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
mix /= np.max(np.abs(mix)) / 0.89
wavfile.write(OUT, SR, (mix * 32767).astype(np.int16))
print(f'soundtrack ({STYLE}): {BARS} bars at {BPM:g} BPM, {len(TL.get("landings", []))} number landings, '
      f'{len(TL.get("pops", []))} bar notes, {len(TL.get("cut_bars", []))} card changes, {len(mix) / SR:.1f} s')
