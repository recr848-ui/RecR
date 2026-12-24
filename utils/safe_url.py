"""外部のデータ（番組表・聴き逃しの一覧）に書かれたURLを開いてよいかの判定"""

from urllib.parse import urlsplit


def is_https_url(url):
    """https のURLか（http・file・ローカルのパスなどは False）"""
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname)
