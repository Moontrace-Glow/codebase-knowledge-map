"""配置加载：把字符串配置名解析为字典。"""
from pkg_alpha.schema import normalize


def load_config(name):
    raw = {"name": name, "retries": 3, "mode": "sequential"}
    return normalize(raw)
