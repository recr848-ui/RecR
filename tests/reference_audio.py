"""numpy版に切り替える前の、純Pythonの音声計算（テストで結果を比べるための基準）

utils/radiko_manager/audio.py の _spectrum_magnitudes と、
utils/radiko_manager/playback.py の _update_levels にあったコード。
"""
import math
from array import array

_fft_cache = {}


def _fft_tables(n):
    """長さn(2のべき乗)のFFT用にビット反転順とひねり係数をキャッシュして返す"""
    tables = _fft_cache.get(n)
    if tables is None:
        bits = n.bit_length() - 1
        rev = [int(format(i, f"0{bits}b")[::-1], 2) for i in range(n)]
        twiddles = [complex(math.cos(-2 * math.pi * k / n), math.sin(-2 * math.pi * k / n))
                    for k in range(n // 2)]
        window = [0.5 - 0.5 * math.cos(2 * math.pi * k / (n - 1)) for k in range(n)]
        tables = (rev, twiddles, window)
        _fft_cache[n] = tables
    return tables


def spectrum_magnitudes(samples):
    """実数列(長さは2のべき乗)にハン窓をかけた振幅スペクトル(n//2+1点)を返す（反復型の基数2 FFT）"""
    n = len(samples)
    rev, twiddles, window = _fft_tables(n)
    data = [complex(samples[r] * window[r]) for r in rev]
    size = 2
    while size <= n:
        half = size // 2
        step = n // size
        for start in range(0, n, size):
            for k in range(half):
                i = start + k
                j = i + half
                t = twiddles[k * step] * data[j]
                u = data[i]
                data[i] = u + t
                data[j] = u - t
        size *= 2
    return [abs(c) for c in data[:n // 2 + 1]]


def eq_levels(pcm, sample_rate, num_bands):
    """s16ステレオのPCMから (バンド別レベル, [L, R]のピークレベル) を返す。短すぎればNone"""
    samples = array("h")
    samples.frombytes(pcm[:len(pcm) - len(pcm) % 4])
    left = samples[0::2]
    right = samples[1::2]
    frames = len(left)
    if frames < 2:
        return None

    lr_levels = []
    for channel in (left, right):
        peak = max(max(channel), -min(channel)) / 32768.0
        db = 20 * math.log10(peak + 1e-6)
        lr_levels.append(min(max((db + 24) / 24, 0.0), 1.0))

    n = 1 << (frames.bit_length() - 1)
    mono = [(left[i] + right[i]) / 65536.0 for i in range(n)]
    spectrum = spectrum_magnitudes(mono)
    bin_width = sample_rate / n

    max_freq = min(16000, sample_rate / 2 - 1)
    log_lo = math.log10(60)
    log_step = (math.log10(max_freq) - log_lo) / num_bands
    band_edges = [10 ** (log_lo + log_step * i) for i in range(num_bands + 1)]

    levels = []
    for i in range(num_bands):
        lo = math.ceil(band_edges[i] / bin_width)
        hi = math.ceil(band_edges[i + 1] / bin_width)
        band = spectrum[lo:hi]
        magnitude = sum(band) / len(band) if band else 0.0
        db = 20 * math.log10(magnitude + 1e-6)
        level = (db + 20) / 55
        levels.append(min(max(level, 0.0), 1.0))
    return levels, lr_levels
