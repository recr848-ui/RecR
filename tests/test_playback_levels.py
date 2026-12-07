import math

import numpy as np
import pytest

from tests.reference_audio import eq_levels


def _stereo_pcm(frames, rate=48000, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(frames) / rate
    left = 9000 * np.sin(2 * math.pi * 440 * t) + 2000 * rng.standard_normal(frames)
    right = 6000 * np.sin(2 * math.pi * 3000 * t) + 500 * rng.standard_normal(frames)
    return np.clip(np.column_stack([left, right]), -32768, 32767).astype("<i2").tobytes()


def _levels(manager, pcm, rate=48000):
    manager._levels_updated_at = 0
    manager._update_levels(pcm, rate)
    return manager.get_levels(), manager.get_lr_levels()


@pytest.mark.parametrize("frames,rate", [(1024, 48000), (2048, 48000), (1500, 44100), (3000, 24000)])
def test_levels_match_previous_pure_python_version(manager, frames, rate):
    pcm = _stereo_pcm(frames, rate)
    levels, lr = _levels(manager, pcm, rate)
    ref_levels, ref_lr = eq_levels(pcm, rate, manager.EQ_NUM_BANDS)
    assert levels == pytest.approx(ref_levels, abs=1e-9)
    assert lr == pytest.approx(ref_lr, abs=1e-12)


def test_levels_full_scale_negative_peak_does_not_overflow(manager):
    pcm = np.array([[-32768, 0], [0, 32767]] * 512, dtype="<i2").tobytes()
    _, lr = _levels(manager, pcm)
    assert lr == pytest.approx([1.0, 1.0], abs=1e-3)


def test_levels_ignore_too_short_or_odd_bytes(manager):
    before = _levels(manager, _stereo_pcm(1024))
    manager._levels_updated_at = 0
    manager._update_levels(b"\x01\x00\x02\x00", 48000)  # 1フレームだけなら更新しない
    assert (manager.get_levels(), manager.get_lr_levels()) == before
    # 端数バイトがあっても切り捨てて計算する
    levels, _ = _levels(manager, _stereo_pcm(1024) + b"\x05")
    assert levels == pytest.approx(before[0], abs=1e-12)
