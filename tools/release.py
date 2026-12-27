"""校验发布输入，生成中文说明与校验清单。只使用标准库和 GitHub CLI。"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tomllib
import zipfile
from pathlib import Path

from build import ROOT, git
from pixcake_tool import __version__

TARGETS = ("windows-x86_64", "windows-arm64", "macos-x86_64", "macos-arm64")
COMMIT_QUERY = """
query($owner:String!, $repo:String!, $oid:GitObjectID!) {
  repository(owner:$owner,name:$repo) {
    object(oid:$oid) { ... on Commit {
      authors(first:100) { nodes { user { login } } pageInfo { hasNextPage } }
      associatedPullRequests(first:100) {
        nodes { number merged author { login } body repository { nameWithOwner }
                closingIssuesReferences(first:100) {
                   nodes { number author { login } repository { nameWithOwner } }
                   pageInfo { hasNextPage }
                }
        }
        pageInfo { hasNextPage }
      }
    } }
  }
}
"""


def changes(tag: str) -> str:
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]
    if (
        not re.fullmatch(r"v\d+\.\d+\.\d+", tag)
        or tag != "v" + metadata["version"]
        or tag != "v" + __version__
    ):
        raise ValueError("标签、项目版本和工具版本必须一致")
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf8")
    for section in re.split(r"(?m)^## ", text):
        first, _, body = section.partition("\n")
        if re.fullmatch(re.escape(tag[1:]) + r"（\d{4}-\d\d-\d\d）", first.strip()) and body.strip():
            return body.strip()
    raise ValueError(f"CHANGELOG.md 缺少 {tag} 的更新内容")


def reference_numbers(text: str, repo: str) -> set[int]:
    short = re.findall(r"(?<![\w./-])#([1-9]\d{0,8})\b", text)
    urls = re.findall(r"https://github\.com/" + re.escape(repo) + r"/(?:issues|pull)/(\d+)", text, re.I)
    return {int(n) for n in short + urls}


def api(*args: str) -> dict:
    return json.loads(subprocess.check_output(["gh", "api", *args], cwd=ROOT))


def nodes(connection: dict) -> list[dict]:
    if connection["pageInfo"]["hasNextPage"]:
        raise ValueError("贡献记录超过单页上限，发布前需补全分页查询")
    return connection["nodes"]


def credits(repo: str, commits: list[tuple[str, str]], body: str) -> str:
    owner, name = repo.split("/")
    refs: dict[int, tuple[str, str]] = {}
    people = set()
    mentioned = reference_numbers(body, repo)
    for sha, subject in commits:
        data = api(
            "graphql",
            "-f",
            f"query={COMMIT_QUERY}",
            "-f",
            f"owner={owner}",
            "-f",
            f"repo={name}",
            "-f",
            f"oid={sha}",
        )
        obj = data["data"]["repository"]["object"]
        mentioned.update(reference_numbers(subject, repo))
        for author in nodes(obj["authors"]):
            if author["user"]:
                people.add(author["user"]["login"])
        for pr in nodes(obj["associatedPullRequests"]):
            if not pr["merged"] or pr["repository"]["nameWithOwner"].casefold() != repo.casefold():
                continue
            refs[pr["number"]] = ("PR", pr["author"]["login"])
            mentioned.update(reference_numbers(pr["body"], repo))
            for issue in nodes(pr["closingIssuesReferences"]):
                if issue["repository"]["nameWithOwner"].casefold() == repo.casefold():
                    refs[issue["number"]] = ("Issue", issue["author"]["login"])
    # 补足未被自动关闭的 Issue，以及更新日志中特别注明的贡献。
    for number in sorted(mentioned - refs.keys()):
        info = api(f"repos/{repo}/issues/{number}")
        refs[number] = ("PR" if "pull_request" in info else "Issue", info["user"]["login"])
    lines = []
    for number, (kind, login) in sorted(refs.items()):
        people.discard(login)
        lines.append(f"- {kind} #{number} · @{login}")
    others = sorted(p for p in people if p.casefold() != owner.casefold() and not p.endswith("[bot]"))
    if others:
        lines.append("- 代码贡献　" + "、".join("@" + p for p in others))
    return "\n\n## 相关问题与贡献者\n\n" + "\n".join(lines) if lines else ""


def history() -> tuple[str, list[tuple[str, str]]]:
    tags = git("tag", "--merged", "HEAD^", "--list", "v*", "--sort=-version:refname").decode().splitlines()
    previous = next((tag for tag in tags if re.fullmatch(r"v\d+\.\d+\.\d+", tag)), "")
    span = f"{previous}..HEAD" if previous else "HEAD"
    commits = git("rev-list", "--reverse", span).decode().splitlines()
    return previous, [(sha, git("show", "-s", "--format=%B", sha).decode()) for sha in commits]


def checksums(folder: Path, version: str) -> list[str]:
    expected = {f"pixcake-tool-gui-{version}-{target}.zip" for target in TARGETS}
    if {p.name for p in folder.glob("*.zip")} != expected:
        raise ValueError("发布文件缺失或包含不属于本版本的压缩包")
    sizes = []
    sums = []
    for name in sorted(expected):
        path = folder / name
        prefix = path.stem + "/"
        binary = "PixCakeTool.exe" if "-windows-" in name else "PixCakeTool.app/Contents/MacOS/PixCakeTool"
        with zipfile.ZipFile(path) as archive:
            if prefix + binary not in archive.namelist() or archive.testzip() is not None:
                raise ValueError(f"无效的发布包 {name}")
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        sums.append(f"{digest}  {name}\n")
        sizes.append(f"- {name}（{path.stat().st_size / 2**20:.1f} MiB）")
    (folder / "SHA256SUMS.txt").write_text("".join(sums), encoding="utf8", newline="\n")
    return sizes


def prepare(tag: str, folder: Path) -> None:
    body = changes(tag)
    if git("rev-parse", f"{tag}^{{commit}}") != git("rev-parse", "HEAD"):
        raise ValueError("发布标签与构建提交不一致")
    repo = os.environ["GITHUB_REPOSITORY"]
    previous, commits = history()
    notes = "## 本次更新\n\n" + body + credits(repo, commits, body)
    if previous:
        notes += f"\n\n[查看完整变更](https://github.com/{repo}/compare/{previous}...{tag})"
    notes += "\n\n## 下载与使用\n\n" + "\n".join(checksums(folder, tag[1:]))
    notes += "\n\n请完整解压。Windows 运行 PixCakeTool.exe，macOS 运行 PixCakeTool.app。无需安装 Python。"
    notes += "\n\n构建未使用开发者证书签名或 Apple 公证。请核对 SHA256SUMS.txt。导入前请退出像素蛋糕并备份外部原图。\n"
    (folder / "notes.md").write_text(notes, encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("--assets", type=Path)
    args = parser.parse_args()
    if args.assets:
        prepare(args.tag, args.assets)
    else:
        print(changes(args.tag))
