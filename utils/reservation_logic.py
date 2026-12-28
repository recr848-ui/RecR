"""予約録音・番組の日時計算や状態判定など、GUI(Tkinter)にもradikoへの実通信にも
依存しない純粋なロジックをまとめたモジュール。

RecRApp（src/main.py）はこれらの薄いラッパーとして各メソッドを持ち、単体テストは
このモジュールを直接対象にする。
"""

from datetime import datetime, timedelta

# 放送日の切り替わる時刻。radikoの番組表は朝5時から翌朝5時までを1日とする
BROADCAST_DAY_START_HOUR = 5


def broadcast_date(moment):
    """日時が属する放送日（date）を求める（0〜4時台は前の日）

    番組表の date_iso と比べる「今日」にはこれを使う。予約の date_iso は実際の
    カレンダーの日付なので、予約の「今日」には使わない。
    """
    return (moment - timedelta(hours=BROADCAST_DAY_START_HOUR)).date()


def program_actual_date_iso(date_iso, start_hhmm):
    """番組の date_iso（放送日、5:00始まり）と start（HH:MM）から、
    実際のカレンダー上の日付を求める（0-4時台の番組は翌カレンダー日になるため）
    """
    try:
        target_date = datetime.strptime(date_iso, "%Y-%m-%d").date()
        hour = int(start_hhmm.split(":")[0])
    except (ValueError, AttributeError, IndexError):
        return date_iso
    if hour < 5:
        target_date += timedelta(days=1)
    return target_date.strftime("%Y-%m-%d")


def _broadcast_date_iso(actual_date_iso, start_hhmm):
    """program_actual_date_iso の逆変換: 実カレンダー上の日付と start（HH:MM）から、
    番組表の date_iso（放送日、5:00始まり）を求める（0-4時台は前日の放送日に属する）

    予約の date_iso / weekday は実カレンダー上の日付・曜日で保存されているため、
    予約を「番組」風の辞書にする際はこれで放送日に戻す。戻さないと
    program_air_window が0-4時台をもう一度翌日へ繰り上げてしまう。
    """
    try:
        target_date = datetime.strptime(actual_date_iso, "%Y-%m-%d").date()
        hour = int(start_hhmm.split(":")[0])
    except (ValueError, AttributeError, IndexError):
        return actual_date_iso
    if hour < 5:
        target_date -= timedelta(days=1)
    return target_date.strftime("%Y-%m-%d")


def program_air_window(program):
    """番組の実際の放送開始・終了datetimeを求める（不正なデータなら (None, None)）"""
    date_iso = program.get('date_iso') or datetime.now().strftime("%Y-%m-%d")
    start = program.get('start') or ''
    end = program.get('end') or ''
    actual_date_iso = program_actual_date_iso(date_iso, start)
    try:
        base_date = datetime.strptime(actual_date_iso, "%Y-%m-%d").date()
        start_dt = datetime.combine(base_date, datetime.strptime(start, "%H:%M").time())
        end_dt = datetime.combine(base_date, datetime.strptime(end, "%H:%M").time())
    except ValueError:
        return None, None
    if end_dt <= start_dt:
        end_dt += timedelta(days=1)
    return start_dt, end_dt


def program_matches_reservation(station, program, reservation):
    """番組表上のある番組が、指定の予約と同じ回（同じ局・同じ開始時刻・同じ放送日/曜日）
    かどうかを判定する（番組表の枠に予約済みを示す装飾を付けるために使う）
    """
    if not reservation.get('enabled', True):
        return False
    if reservation.get('station') != station:
        return False
    start = program.get('start')
    if not start or reservation.get('start') != start:
        return False

    actual_date_iso = program_actual_date_iso(program.get('date_iso') or '', start)
    if reservation.get('repeat') == 'weekly':
        try:
            weekday = datetime.strptime(actual_date_iso, "%Y-%m-%d").weekday()
        except ValueError:
            return False
        return reservation.get('weekday') == weekday
    return bool(actual_date_iso) and reservation.get('date_iso') == actual_date_iso


def reservation_occurrence_program_dict(reservation, now=None):
    """予約の直近の回（1回のみならその日、毎週なら直近のその曜日の日）を、
    program_air_window 等が扱える「番組」風の辞書にして返す（計算できなければNone）

    now を指定するとテストで基準日時を固定できる（省略時は datetime.now()）。
    """
    now = now or datetime.now()
    if reservation.get('repeat') == 'weekly':
        weekday = reservation.get('weekday')
        if weekday is None:
            return None
        today = now.date()
        days_back = (today.weekday() - weekday) % 7
        date_iso = (today - timedelta(days=days_back)).strftime("%Y-%m-%d")
    else:
        date_iso = reservation.get('date_iso')
        if not date_iso:
            return None
    start = reservation.get('start') or '00:00'
    return {
        'date_iso': _broadcast_date_iso(date_iso, start),
        'start': start,
        'end': reservation.get('end') or '00:00',
        'title': reservation.get('title') or '',
    }


def reservation_sort_datetime(reservation, now=None):
    """予約一覧を日時順に並べるための放送開始datetimeを返す

    1回のみの予約はその放送日時、毎週の予約は次の回（放送中ならその回）の日時。
    日時が分からない予約は最後に並ぶよう datetime.max を返す。
    """
    now = now or datetime.now()
    occurrence = reservation_occurrence_program_dict(reservation, now=now)
    if occurrence is None:
        return datetime.max
    start_dt, end_dt = program_air_window(occurrence)
    if start_dt is None:
        return datetime.max
    if reservation.get('repeat') == 'weekly' and end_dt <= now:
        start_dt += timedelta(days=7)
    return start_dt


def upcoming_reservations(reservations, now=None, within=None):
    """これから始まる有効な予約を、開始の早い順に [(開始, 終了, 予約)] で返す

    放送中・終わった回は含めない（毎週の予約は、今の回が始まっていれば次の週の回）。
    within（timedelta）を指定すると、その時間内に始まるものだけにする。
    """
    now = now or datetime.now()
    upcoming = []
    for reservation in reservations:
        if not reservation.get('enabled', True):
            continue
        occurrence = reservation_occurrence_program_dict(reservation, now=now)
        if occurrence is None:
            continue
        start_dt, end_dt = program_air_window(occurrence)
        if start_dt is None:
            continue
        if reservation.get('repeat') == 'weekly' and start_dt <= now:
            start_dt += timedelta(days=7)
            end_dt += timedelta(days=7)
        if start_dt <= now or (within is not None and start_dt > now + within):
            continue
        upcoming.append((start_dt, end_dt, reservation))
    upcoming.sort(key=lambda item: item[0])
    return upcoming


def reservation_is_overdue_pending(reservation, is_recording_active_fn, now=None):
    """予約が「待機中」のまま、録音終了予定時刻を過ぎてしまっているか
    （＝実行されるはずだったのに実行されなかった予約）を判定する

    is_recording_active_fn(station, reservation_id=...) は、その予約が現在録音中かを返す
    呼び出し可能オブジェクト（RecRAppからは manager.is_recording_active を渡す）。
    """
    now = now or datetime.now()
    if reservation.get('last_run_date'):
        return False
    if is_recording_active_fn(reservation.get('station'), reservation_id=reservation.get('id')):
        return False
    occurrence = reservation_occurrence_program_dict(reservation, now=now)
    if occurrence is None:
        return False
    _, end_dt = program_air_window(occurrence)
    if end_dt is None:
        return False
    return now > end_dt


def reservation_needs_timefree_recovery(reservation, is_recording_active_fn, now=None):
    """この予約をタイムフリーで取り直す価値があるか（失敗・中断・実行し損ねて
    終了時刻を過ぎた待機中、のいずれか。既にタイムフリーで取得済みなら対象外）"""
    if reservation.get('timefree_downloaded'):
        return False
    if reservation.get('last_result') in ('failed', 'partial'):
        return True
    return reservation_is_overdue_pending(reservation, is_recording_active_fn, now=now)


def format_duration(seconds):
    """秒数を「1時間2分」「5分」「30秒」のような大まかな日本語表記にする"""
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}時間{minutes}分"
    if minutes:
        return f"{minutes}分"
    return f"{secs}秒"
