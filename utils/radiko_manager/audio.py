"""再生・録音で共用する音声処理（PCM変換・ライブ再生用バッファ）"""

import queue
import threading


# PCMはs16・ステレオ・インターリーブのバイト列で扱う（1フレーム = 2ch x 2バイト）
_PCM_BYTES_PER_FRAME = 4


def _frame_to_pcm(frame):
    """リサンプル済みのPyAVフレーム(s16, stereo)をPCMバイト列に変換する。

    planeのバッファにはアライメント用の余白が付く場合があるため、
    実サンプル数ぶんだけ切り出す。
    """
    return bytes(frame.planes[0])[:frame.samples * _PCM_BYTES_PER_FRAME]


class _LiveAudioBuffer:
    """ライブ再生用の音声チャンク(PCM)を貯めておく簡易バッファ。

    取得・デコードを行うfetchスレッドと、実際に音声を鳴らすoutputスレッドの
    間に挟むことで、ネットワークの遅延・瞬断がそのまま音切れに直結しないよう
    プリバッファ（再生開始前に一定秒数ためておく）を実現する。
    """

    def __init__(self):
        self._queue = queue.Queue()
        self._buffered_samples = 0
        self._lock = threading.Lock()
        self.sample_rate = None
        self._finished = False

    def push(self, pcm):
        """PCMチャンク(s16ステレオのバイト列)をバッファに追加する"""
        with self._lock:
            self._buffered_samples += len(pcm) // _PCM_BYTES_PER_FRAME
        self._queue.put(pcm)

    def mark_finished(self):
        """これ以上データが来ないことを示す（fetch側の終了時に呼ぶ）"""
        with self._lock:
            self._finished = True
        self._queue.put(None)

    def is_finished(self):
        with self._lock:
            return self._finished

    def buffered_seconds(self):
        """現在バッファに貯まっている音声の長さ（秒）"""
        with self._lock:
            if not self.sample_rate:
                return 0.0
            return self._buffered_samples / self.sample_rate

    def pop(self, timeout=1.0):
        """PCMチャンクを1つ取り出す。終了通知の場合は None を返す。

        Raises:
            queue.Empty: timeout秒以内にデータが来なかった場合
        """
        pcm = self._queue.get(timeout=timeout)
        if pcm is not None:
            with self._lock:
                self._buffered_samples -= len(pcm) // _PCM_BYTES_PER_FRAME
        return pcm
