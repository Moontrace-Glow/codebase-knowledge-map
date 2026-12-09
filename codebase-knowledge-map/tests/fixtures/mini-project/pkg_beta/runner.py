"""执行器：把配置展开为可执行步骤列表。"""
from pkg_beta.steps import collect_steps


def run(config):
    steps = collect_steps(config)
    return {"name": config.name, "executed": len(steps)}
