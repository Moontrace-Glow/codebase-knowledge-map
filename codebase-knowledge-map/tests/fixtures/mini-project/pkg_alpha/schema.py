"""配置结构定义与归一化。"""


class Config:
    def __init__(self, name, retries, mode):
        self.name = name
        self.retries = retries
        self.mode = mode


def normalize(raw):
    return Config(raw.get("name", ""), int(raw.get("retries", 1)), raw.get("mode", "sequential"))
