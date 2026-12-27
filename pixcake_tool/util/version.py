#!/usr/bin/env python3
"""版本号解析与比较。

像素蛋糕版本格式为 ``major.minor.patch-build``（build 为非负整数），必须按数值元组比较，
字符串比较会得到 ``"10.1.0" < "9.3.1"`` 这类错误结果。
"""

import re
from dataclasses import dataclass

_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:[-.](\d+))?")


@dataclass(frozen=True, order=True)
class AppVersion:
    major: int
    minor: int
    patch: int
    build: int = -1
    raw: str = ""

    def __str__(self) -> str:
        return self.raw or f"{self.major}.{self.minor}.{self.patch}-{self.build}"


def parse_version(text: str | None) -> AppVersion | None:
    """解析版本号字符串，无法解析返回 ``None``。"""
    if not text:
        return None
    match = _VERSION_RE.search(text)
    if not match:
        return None
    major, minor, patch, build = match.groups()
    return AppVersion(int(major), int(minor), int(patch), int(build) if build is not None else -1, text.strip())


def compare_versions(left: str | None, right: str | None) -> int | None:
    """比较两个版本号：``left > right`` 返回 1，``==`` 返回 0，``<`` 返回 -1。

    任一侧无法解析时返回 ``None``（调用方按「未知」处理）。
    """
    lhs, rhs = parse_version(left), parse_version(right)
    if lhs is None or rhs is None:
        return None
    lhs_key = (lhs.major, lhs.minor, lhs.patch, lhs.build)
    rhs_key = (rhs.major, rhs.minor, rhs.patch, rhs.build)
    return (lhs_key > rhs_key) - (lhs_key < rhs_key)
