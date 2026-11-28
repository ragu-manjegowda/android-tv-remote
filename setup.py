# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

from pathlib import Path

from setuptools import setup

Path("build").mkdir(exist_ok=True)
setup(options={"egg_info": {"egg_base": "build"}})
