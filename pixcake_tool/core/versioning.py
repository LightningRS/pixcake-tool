#!/usr/bin/env python3
"""导入版本判定。

规则（见调研文档 §4）：
- 包内应用版本 > 本机版本 ⇒ 拒绝导入；
- 包内应用版本 < 本机版本（含 build 不同）⇒ 警告，用户确认后可继续；
- 相等 ⇒ 正常继续；
- 任一侧版本无法解析 ⇒ 警告但允许继续。
"""

from dataclasses import dataclass
from enum import StrEnum

from pixcake_tool import PACKAGE_FORMAT, PACKAGE_FORMAT_VERSION
from pixcake_tool.core.models import Manifest
from pixcake_tool.util.version import compare_versions


class Verdict(StrEnum):
    OK = "ok"
    WARN = "warn"
    REJECT = "reject"


@dataclass
class VersionCheckResult:
    verdict: Verdict
    message: str

    @property
    def rejected(self) -> bool:
        return self.verdict is Verdict.REJECT

    @property
    def needs_confirm(self) -> bool:
        return self.verdict is Verdict.WARN


def check_package_header(manifest: Manifest) -> VersionCheckResult:
    """校验包格式标识与格式版本。"""
    if manifest.format != PACKAGE_FORMAT:
        return VersionCheckResult(Verdict.REJECT, f"包格式标识不正确: {manifest.format!r}（应为 {PACKAGE_FORMAT!r}）")
    if manifest.format_version > PACKAGE_FORMAT_VERSION:
        return VersionCheckResult(
            Verdict.REJECT,
            f"包格式版本 {manifest.format_version} 高于本工具支持的 {PACKAGE_FORMAT_VERSION}，请升级 pixcake-tool",
        )
    return VersionCheckResult(Verdict.OK, "包格式校验通过")


def check_app_version(package_version: str | None, local_version: str | None) -> VersionCheckResult:
    """比较导出端与本机应用版本。"""
    if not local_version:
        return VersionCheckResult(Verdict.WARN, "无法确定本机像素蛋糕版本，跳过版本校验（可能导入失败，请自行确认）")
    if not package_version:
        return VersionCheckResult(Verdict.WARN, "包内未记录导出端应用版本，跳过版本校验")
    relation = compare_versions(package_version, local_version)
    if relation is None:
        return VersionCheckResult(
            Verdict.WARN,
            f"版本号无法比较（导出端 {package_version} / 本机 {local_version}），请自行确认",
        )
    if relation > 0:
        return VersionCheckResult(
            Verdict.REJECT,
            f"导出端版本 {package_version} 高于本机版本 {local_version}，请先升级像素蛋糕后再导入",
        )
    if relation < 0:
        return VersionCheckResult(
            Verdict.WARN,
            f"导出端版本 {package_version} 低于本机版本 {local_version}，"
            "导入后项目将按本机版本继续使用，可能触发升级迁移，建议先备份",
        )
    return VersionCheckResult(Verdict.OK, f"版本一致（{local_version}）")


def link_version_hint(link_version: int | None, local_version: str | None) -> str | None:
    """``linkVersion`` 仅作参考提示。"""
    if link_version is None:
        return None
    if link_version < 0:
        return f"项目链路版本为 {link_version}（很旧的项目），首次打开时应用会做迁移"
    return f"项目链路版本 {link_version}，本机版本 {local_version or '未知'}，如打开异常请尝试升级应用"
