#!/usr/bin/env python3
"""样例项目的命令行入口：装配配置后运行一次编排。"""
from pkg_alpha import loader
from pkg_beta import runner


def main():
    config = loader.load_config("alpha.default")
    return runner.run(config)


if __name__ == "__main__":
    raise SystemExit(main())
