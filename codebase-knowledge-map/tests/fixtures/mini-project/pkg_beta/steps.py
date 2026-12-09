"""步骤收集：按配置模式给出步骤清单。"""


def collect_steps(config):
    modes = {"sequential": ["prepare", "execute"], "batch": ["prepare", "split", "execute"]}
    return modes.get(config.mode, ["prepare"])
