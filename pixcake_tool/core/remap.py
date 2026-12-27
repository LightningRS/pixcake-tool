#!/usr/bin/env python3
"""路径引用收集、分类、存在性校验与重映射。

路径分类（调研文档 §3.4）：
- ``workspace_rel``：工作区相对路径，形如 ``project/user_<uid>/<pid>/...``，随包携带；
- ``workspace_abs``：工作区绝对路径，形如 ``<AppDataPath>/project/user_<uid>/<pid>/...``，随包携带；
- ``external_image``：外部原图路径（``project.path`` / ``thumbnail.originalImagePath`` 等），不随包；
- ``external_other``：外部导出/中间产物（``craftFilePath`` / ``temporaryStoragePath`` 等），不随包；
- ``url``：http(s) 地址，不改；
- ``none``：空值。

重映射只做「前缀/段替换」与「JSON 文本内路径改写」，不重算任何业务哈希。
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from pixcake_tool.core.models import PathKind, PathRef
from pixcake_tool.util.log import log

WORKSPACE_REL_PREFIX = "project/user_"
_URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
_DRIVE_RE = re.compile(r"^[a-zA-Z]:[/\\]")
#: 形如 ``user_123`` / ``project/user_123/456`` 的片段（用于路径字符串内替换）
_SEGMENT_RE = re.compile(r"(?<![\w/-])user_(\d+)(?![\w])")


def native_path(value: str) -> str:
    """将外部文件系统路径转换为本机格式，兼容来自另一平台的项目包。"""
    return str(Path(value.replace("\\", "/"))) if value else value


def norm(path: str) -> str:
    """归一化用于比较的路径：统一 ``/``、去掉引号与首尾空白、``casefold``。"""
    text = path.strip().strip('"').strip("'")
    text = text.replace("\\", "/")
    while text.endswith("/") and len(text) > 3:
        text = text[:-1]
    return text.casefold()


def split_list(value: str | None, sep: str = ",") -> list[str]:
    """拆分 ``a,b,c`` 形式的路径清单（跳过空项与字面量 ``NULL``）。"""
    if not value:
        return []
    items = [item.strip() for item in value.split(sep)]
    return [item for item in items if item and item.upper() != "NULL"]


def is_workspace_rel(value: str) -> bool:
    return norm(value).startswith(WORKSPACE_REL_PREFIX)


def workspace_prefix(user_id: int, project_id: int) -> str:
    return f"project/user_{user_id}/{project_id}"


def guess_external_kind(value: str) -> PathKind:
    """外部路径的粗略分类（用于导出时归类提示）。"""
    lowered = value.replace("\\", "/").lower()
    if "/pixcake" in lowered or "/creative/" in lowered or "/cloud/" in lowered:
        return "external_other"
    return "external_image"


# ---------------------------------------------------------------- 路径清单型列


@dataclass
class PathColumnSpec:
    """数据库中「存路径」的列定义。

    - ``mode``：``path``（单个路径）/ ``list``（逗号分隔的路径清单）/ ``json``（JSON 文本，递归查找路径字符串）；
    - ``kind``：非工作区路径时的分类。
      ``workspace`` 自动判定相对/绝对；``external_image`` 外部原图（C 类，按文件校验）；
      ``external_dir`` 外部目录（D 类，按目录校验，不进包、不阻断导入）；
      ``external_other`` 外部导出/中间产物（D 类）；
    - ``optional``：``True`` 表示外部路径缺失不阻断导入（D 类）。
    """

    table: str
    column: str
    mode: str = "path"
    kind: str = "workspace"
    optional: bool = False
    row_id_column: str = "id"


#: ``project.db`` 中需要扫描的列
PROJECT_DB_PATH_COLUMNS: tuple[PathColumnSpec, ...] = (
    # 工作区文件引用（随包携带）
    PathColumnSpec("thumb_opt_record", "presetJsonPath"),
    PathColumnSpec("thumb_opt_record", "paletteJsonPath"),
    PathColumnSpec("thumb_opt_record", "optExtInfo", mode="json"),
    PathColumnSpec("thumb_opt_record_bak", "presetJsonPath"),
    PathColumnSpec("thumb_opt_record_bak", "paletteJsonPath"),
    PathColumnSpec("thumb_opt_record_bak", "optExtInfo", mode="json"),
    PathColumnSpec("presets_config_detail", "paletteCfg", mode="json"),
    PathColumnSpec("fr_cluster2thumb", "icon"),
    PathColumnSpec("presets_suit", "iconPath"),
    PathColumnSpec("presets_suit", "cfgPath"),
    PathColumnSpec("presets_suit", "palettePath"),
    PathColumnSpec("presets_suit", "beautifyCfgPath"),
    PathColumnSpec("cloud_preset_record_v2", "presetJsonPath"),
    PathColumnSpec("cloud_preset_record_v2", "paletteJsonPath"),
    PathColumnSpec("cloud_preset_record_v2", "optExtInfo", mode="json"),
    # 外部原图（C 类）：必须存在，缺失时导入需用户确认
    PathColumnSpec("thumbnail", "originalImagePath", kind="external_image"),
    # 外部目录引用（D 类）：``importParentPath`` 存的是导入时的**父目录**而非文件
    PathColumnSpec("thumbnail", "importParentPath", kind="external_dir", optional=True),
    PathColumnSpec("thumbnail", "smallOriginPath", kind="external_other", optional=True),
    PathColumnSpec("thumbnail", "thumbnailImagePath", kind="auto_other", optional=True),
    PathColumnSpec("sub_thumbnail", "originalImagePath", kind="external_other", optional=True),
    PathColumnSpec("scene_enhance_cache", "cachePath", kind="external_dir", optional=True),
)

#: ``craft.db`` 中需要扫描的列
CRAFT_DB_PATH_COLUMNS: tuple[PathColumnSpec, ...] = (
    PathColumnSpec("craft_thumbnail", "originalFilePath", kind="external_image"),
    PathColumnSpec("craft_thumbnail", "craftFilePath", kind="external_other", optional=True),
    PathColumnSpec("craft_thumbnail", "psdFilePath", kind="external_other", optional=True),
    PathColumnSpec("craft_thumbnail", "craftThumbFile", kind="workspace"),
)

#: ``user-base.db`` 的 ``project`` 表中需要扫描的列
USERBASE_PROJECT_COLUMNS: tuple[PathColumnSpec, ...] = (
    PathColumnSpec("project", "projectIcon", mode="list"),
    PathColumnSpec("project", "path", mode="list", kind="external_image"),
    PathColumnSpec("project", "lastSelectImagePath", kind="external_image"),
    PathColumnSpec("project", "cloudSavePath", kind="external_other", optional=True),
    PathColumnSpec("project", "nasLocalCachePath", kind="external_other", optional=True),
    PathColumnSpec("project", "temporaryStoragePath", kind="external_other", optional=True),
    PathColumnSpec("project", "nasAbsolutePath", kind="external_other", optional=True),
    PathColumnSpec("project", "nasOriginImagePath", kind="external_other", optional=True),
    PathColumnSpec("project", "nasExportPath", kind="external_other", optional=True),
)


def _fallback_kind(spec: PathColumnSpec) -> PathKind:
    """外部路径的具体分类：只有 ``external_image`` 才算「必须存在的原图」。"""
    if spec.kind == "external_image":
        return "external_image"
    if spec.kind == "external_dir":
        return "external_dir"
    return "external_other"


def _iter_json_paths(node, path: tuple = ()) -> Iterator[tuple[tuple, str]]:
    """递归遍历 JSON，产出 ``(索引路径, 字符串值)``。"""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _iter_json_paths(value, (*path, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _iter_json_paths(value, (*path, index))
    elif isinstance(node, str):
        yield path, node


def _looks_like_path(value: str) -> bool:
    if not value or len(value) < 3:
        return False
    if _URL_RE.match(value):
        return True
    return bool(_DRIVE_RE.match(value)) or value.startswith(("/", "\\")) or is_workspace_rel(value)


# ---------------------------------------------------------------- 引用收集


def classify(value: str, workspace_root: Path | None) -> PathKind:
    """判定单条路径的类别。"""
    text = value.strip()
    if not text or text.upper() == "NULL":
        return "none"
    if _URL_RE.match(text):
        return "url"
    if is_workspace_rel(text):
        return "workspace_rel"
    if workspace_root is not None:
        root = norm(str(workspace_root))
        candidate = norm(text)
        if candidate == root or candidate.startswith(root + "/"):
            return "workspace_abs"
    return "other"


@dataclass
class RefCollector:
    """收集某个项目引用的全部路径。"""

    workspace_root: Path | None
    refs: list[PathRef] = field(default_factory=list)

    def add(self, db: str, spec: PathColumnSpec, row_id, value: str, kind: PathKind, list_index: int | None = None):
        if kind in ("none", "url"):
            return
        self.refs.append(
            PathRef(
                db=db,  # type: ignore[arg-type]
                table=spec.table,
                column=spec.column,
                row_id=row_id,
                value=value,
                kind=kind,
                list_index=list_index,
                key=norm(value),
            )
        )

    def collect_value(self, db: str, spec: PathColumnSpec, row_id, raw: str | None) -> None:
        if raw is None or raw == "":
            return
        workspace_root = self.workspace_root
        if spec.mode == "list":
            for index, item in enumerate(split_list(raw)):
                kind = classify(item, workspace_root)
                if kind == "other":
                    kind = _fallback_kind(spec)
                self.add(db, spec, row_id, item, kind, index)
        elif spec.mode == "json":
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                log.debug(f"{spec.table}.{spec.column} 不是合法 JSON，退化为字符串扫描")
                for match in re.finditer(r"[A-Za-z]:[/\\][^\"',；;]*", raw):
                    kind = classify(match.group(0), workspace_root)
                    if kind != "other":
                        self.add(db, spec, row_id, match.group(0), kind)
                return
            for _index_path, text in _iter_json_paths(data):
                if not _looks_like_path(text):
                    continue
                kind = classify(text, workspace_root)
                if kind in ("none", "url", "other"):
                    continue
                self.add(db, spec, row_id, text, kind)
        else:
            kind = classify(raw, workspace_root)
            if kind == "other":
                kind = _fallback_kind(spec)
            self.add(db, spec, row_id, raw, kind)


def collect_refs_from_conn(
    conn,
    db_name: str,
    specs: tuple[PathColumnSpec, ...],
    workspace_root: Path | None,
    where: str | None = None,
    params: tuple = (),
) -> list[PathRef]:
    """从已打开的数据库连接收集路径引用。表/列不存在时自动跳过。"""
    collector = RefCollector(workspace_root=workspace_root)
    for spec in specs:
        try:
            columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{spec.table}")')]
        except Exception:
            continue
        if not columns or spec.column not in columns:
            continue
        row_id_expr = spec.row_id_column if spec.row_id_column in columns else "NULL"
        query = f'SELECT {row_id_expr}, "{spec.column}" FROM "{spec.table}"'
        if where:
            query += f" WHERE {where}"
        try:
            rows = conn.execute(query, params).fetchall()
        except Exception as exc:
            log.debug(f"读取 {spec.table}.{spec.column} 失败: {exc}")
            continue
        for row_id, value in rows:
            if value is None:
                continue
            if isinstance(value, bytes):
                try:
                    value = value.decode("utf-8")
                except UnicodeDecodeError:
                    continue
            collector.collect_value(db_name, spec, row_id, str(value))
    return collector.refs


def dedupe_refs(refs: list[PathRef]) -> list[PathRef]:
    """按归一化路径去重（保留首个）。"""
    seen: set[str] = set()
    result: list[PathRef] = []
    for ref in refs:
        if ref.key in seen:
            continue
        seen.add(ref.key)
        result.append(ref)
    return result


def normalize_extend_id(extend_id: str | None, original_path: str | None, project_id: int) -> str | None:
    """``extendId`` = ``<原图路径>_<projectId>``；兼容老格式 ``<路径>_<路径>``。

    只有后缀等于当前 ``projectId`` 时才能安全地改写后缀，否则整体用「原图路径 + 新 pid」重建
    （原图路径重映射后也必须同步前缀）。
    """
    if not extend_id:
        return extend_id
    suffix = f"_{project_id}"
    if extend_id.endswith(suffix):
        return extend_id
    if original_path:
        return f"{original_path}{suffix}"
    return extend_id


# ---------------------------------------------------------------- 前缀 / 段替换


@dataclass
class PathMapper:
    """负责把「旧项目」里的路径改写为「新项目」里的路径。

    - ``old_uid`` / ``old_pid`` → ``new_uid`` / ``new_pid``：工作区路径中的段；
    - ``old_workspace`` → ``new_workspace``：工作区绝对路径前缀；
    - ``root_mappings``：外部路径的「旧根目录 → 新根目录」映射（按长度降序匹配）。
    """

    old_user_id: int
    new_user_id: int
    old_project_id: int
    new_project_id: int
    old_workspace_root: Path | None
    new_workspace_root: Path | None
    root_mappings: dict[str, str] = field(default_factory=dict)

    def map_segments(self, value: str) -> str:
        """替换 ``user_<old>`` 段与 ``/<old_pid>/`` 段（保持原分隔符风格）。"""
        result = value
        if self.old_user_id != self.new_user_id:
            result = re.sub(rf"(?<![\w-])user_{self.old_user_id}(?![\w])", f"user_{self.new_user_id}", result)
        if self.old_project_id != self.new_project_id:
            pattern = re.compile(rf"(?<=[/\\]){self.old_project_id}(?=[/\\])")
            result = pattern.sub(str(self.new_project_id), result)
        return result

    def map_workspace(self, value: str, kind: PathKind) -> str:
        mapped = self.map_segments(value)
        if kind == "workspace_abs" and self.old_workspace_root and self.new_workspace_root:
            old_root, new_root = str(self.old_workspace_root), str(self.new_workspace_root)
            if norm(old_root) != norm(new_root):
                mapped = self.map_root(mapped, old_root, new_root)
        return mapped

    @staticmethod
    def map_root(value: str, old_root: str, new_root: str) -> str:
        """把 ``value`` 中匹配 ``old_root`` 的前缀替换为 ``new_root``（保留 ``/`` 风格）。"""
        if not old_root:
            return value
        source = value.replace("\\", "/")
        prefix = old_root.replace("\\", "/").rstrip("/")
        if not source.lower().startswith(prefix.lower()):
            return value
        tail = source[len(prefix):]
        if tail and not tail.startswith("/"):
            return value
        dest = new_root.replace("\\", "/")
        mapped = dest.rstrip("/") + tail if tail else dest
        return mapped.replace("/", "\\") if "\\" in value and "/" not in value else mapped

    def map_external(self, value: str) -> tuple[str, bool]:
        """按根目录映射外部路径，返回 ``(新路径, 是否已映射)``。"""
        if _URL_RE.match(value):
            return value, False
        value = native_path(value)
        for old_root, new_root in sorted(self.root_mappings.items(), key=lambda kv: len(kv[0]), reverse=True):
            if not old_root:
                continue
            mapped = self.map_root(value, old_root, new_root)
            if mapped != value:
                return native_path(mapped), True
        return value, False

    def map_any(self, value: str, kind: PathKind) -> str:
        if kind in ("workspace_rel", "workspace_abs"):
            return self.map_workspace(value, kind)
        if kind in ("external_image", "external_dir", "external_other"):
            mapped, _ = self.map_external(value)
            return mapped
        return value

    # ------------------------------------------------------------ JSON 文本改写

    def rewrite_json_text(self, raw: str) -> tuple[str, int]:
        """改写 JSON 文本内的路径字符串，返回 ``(新文本, 改写数量)``。

        无法解析为 JSON 时退化为字符串替换。
        """
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            new_text, count = self._rewrite_raw_text(raw)
            return new_text, count

        count = 0

        def walk(node):
            nonlocal count
            if isinstance(node, dict):
                return {key: walk(value) for key, value in node.items()}
            if isinstance(node, list):
                return [walk(value) for value in node]
            if isinstance(node, str) and _looks_like_path(node):
                if is_workspace_rel(node):
                    new_value = self.map_workspace(node, "workspace_rel")
                elif _URL_RE.match(node):
                    new_value = node
                else:
                    new_value, _ = self.map_external(self.map_segments(node))
                if new_value != node:
                    count += 1
                return new_value
            return node

        rewritten = walk(data)
        if not count:
            return raw, 0
        separator = (",", ":") if re.search(r'":"|","', raw.replace(" ", "")) else None
        try:
            return json.dumps(rewritten, ensure_ascii=False, separators=separator), count
        except (TypeError, ValueError):
            return raw, 0

    def _rewrite_raw_text(self, raw: str) -> tuple[str, int]:
        count = 0
        text = raw
        if self.old_user_id != self.new_user_id:
            text, n = re.subn(rf"(?<![\w-])user_{self.old_user_id}(?![\w])", f"user_{self.new_user_id}", text)
            count += n
        if self.old_project_id != self.new_project_id:
            text, n = re.subn(rf"(?<=[/\\]){self.old_project_id}(?=[/\\])", str(self.new_project_id), text)
            count += n
        for old_root, new_root in self.root_mappings.items():
            if old_root and old_root in text:
                text = text.replace(old_root, new_root)
                count += 1
        return text, count


# ---------------------------------------------------------------- 存在性校验


def resolve_ref_path(ref: PathRef, workspace_root: Path | None) -> Path | None:
    """把引用值解析成真实的文件系统路径（仅对工作区引用有意义）。"""
    if ref.kind == "workspace_rel":
        if workspace_root is None:
            return None
        return workspace_root / PurePosixPath(ref.value)
    if ref.kind == "workspace_abs":
        return Path(ref.value)
    return Path(ref.value) if ref.value else None


def check_exists(paths: list[str]) -> list[str]:
    """返回不存在的路径列表。"""
    return [path for path in paths if not Path(path).is_file()]


def find_missing_with_roots(paths: list[str], limit: int = 12) -> list[tuple[str, int]]:
    """按父目录聚类缺失路径，返回 ``(父目录, 缺失数量)``，按数量降序。"""
    from collections import Counter

    counter: Counter[str] = Counter()
    for path in paths:
        if Path(path).is_file():
            continue
        parent = str(Path(path).parent).replace("\\", "/")
        counter[parent] += 1
    return counter.most_common(limit)


def ref_exists(path: str, kind: PathKind) -> bool:
    """按引用类型校验存在性：目录类用 ``is_dir()``，其余用 ``is_file()``。

    直接把目录当文件判断会必然「缺失」，这是早期版本误报外部原图缺失的原因。
    """
    target = Path(path)
    return target.is_dir() if kind == "external_dir" else target.is_file()


def common_ancestors(directories: list[Path], levels: int = 4) -> list[tuple[str, int]]:
    """先按覆盖数、再按深度排序，首选所有缺失项共有的最深目录。"""
    from collections import Counter

    counter: Counter[Path] = Counter()
    for directory in directories:
        counter[directory] += 1
        counter.update(directory.parents)
    # 保留直接所在目录，便于分批映射不同分支。
    ranked = sorted(counter, key=lambda path: (counter[path], len(path.parts)), reverse=True)
    choices = dict.fromkeys(ranked[:levels] + directories[:100])
    return [(str(path), counter[path]) for path in choices if path.parts]


def collect_workspace_files(project_dir: Path, slim: bool = False) -> Iterator[tuple[str, Path]]:
    """遍历项目工作区目录，产出 ``(相对项目目录的 posix 路径, 绝对路径)``。

    ``slim=True`` 时跳过可再生的预览缓存（``c_p_f_*`` / ``rawOrignCache`` / ``ars*`` / ``trackingReport`` 等）。
    """
    if not project_dir.is_dir():
        return
    for path in sorted(project_dir.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(project_dir).as_posix()
        if slim and is_cache_file(relative):
            continue
        yield relative, path


def is_cache_file(relative: str) -> bool:
    """判断工作区内的相对路径是否属于「可再生预览缓存」。"""
    parts = relative.split("/")
    important = {"opt_record", "albumnThumbnail", "config_cache", "export_cache", "archive", "frc"}
    for part in parts:
        if part in important:
            return False
        if part in ("c_p_f_e", "c_p_o_p", "rawOrignCache", "trackingReport", "pt_m_fa"):
            return True
        if part.startswith("ars") and part[3:].isdigit():
            return True
    return False
