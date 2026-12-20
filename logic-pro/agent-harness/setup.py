#!/usr/bin/env python3
"""Packaging for cli-anything-logic-pro (PEP 420 namespace package)."""
from pathlib import Path

from setuptools import find_namespace_packages, setup

ROOT = Path(__file__).parent
README = ROOT / "cli_anything" / "logic_pro" / "README.md"


def read_readme() -> str:
    try:
        return README.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


setup(
    name="cli-anything-logic-pro",
    version="1.0.0",
    author="conman688",
    description="CLI harness for Apple Logic Pro via AppleScript and macOS Accessibility",
    long_description=read_readme(),
    long_description_content_type="text/markdown",
    url="https://github.com/conman688/logic-pro-agent-harness",
    license="MIT",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    python_requires=">=3.10",
    install_requires=[
        "click>=8.1.0",
        "prompt-toolkit>=3.0.0",
        "mido>=1.3.0",
        "numpy>=1.24",  # FFT-based stem verification (core/analysis.py)
        "PyYAML>=6.0",  # genre profiles (core/genres.py, genres/*.yaml)
    ],
    extras_require={"dev": ["pytest>=7"]},
    entry_points={
        "console_scripts": [
            "cli-anything-logic-pro=cli_anything.logic_pro.logic_pro_cli:main",
        ],
    },
    package_data={
        "cli_anything.logic_pro": ["skills/*.md", "README.md", "tests/TEST.md", "genres/*.yaml",
                                   "tests/fixtures/d4/*"],
    },
    include_package_data=True,
    zip_safe=False,
    keywords="cli logic-pro daw midi audio macos applescript ai-agent",
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Topic :: Multimedia :: Sound/Audio",
        "Operating System :: MacOS :: MacOS X",
        "Programming Language :: Python :: 3",
    ],
)
