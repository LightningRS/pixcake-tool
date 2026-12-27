from itertools import islice
from pathlib import Path

from PySide6.QtCore import QRect, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QImageReader, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
)

from pixcake_tool.core.exporter import list_projects


def cover_paths(env, account, project):
    root = account.project_workspace_dir(project.id)
    for value in (project.project_icon or "").split(","):
        if value.strip():
            path = Path(value.strip())
            if not path.is_absolute():
                path = env.workspace_root / path
            if path.is_relative_to(root) and ".." not in path.parts:
                yield path
    folder = root / "albumnThumbnail"
    if folder.is_dir():
        yield from islice(folder.iterdir(), 8)


def cover(env, account, project):
    try:
        for path in cover_paths(env, account, project):
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            size = reader.size()
            if not size.isValid() or size.isEmpty():
                continue
            size.scale(400, 400, Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(size)
            image = reader.read()
            if not image.isNull():
                return image
    except OSError:
        pass
    return None


def scan(env, account):
    return [(p, cover(env, account, p)) for p in list_projects(env, account) if not p.disable]


class Cards(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(202, 184)

    def paint(self, painter, option, index):
        project, image = index.data(Qt.ItemDataRole.UserRole)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        focused = bool(option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_HasFocus))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(option.rect.topLeft())
        painter.setBrush(QColor("#edf0ff" if selected else "#ffffff"))
        painter.setPen(QColor("#4957cd" if selected or focused else "#dce1ed"))
        painter.drawRoundedRect(QRect(4, 4, 193, 175), 10, 10)
        rect = QRect(12, 12, 177, 104)
        center = Qt.AlignmentFlag.AlignCenter
        if image is None:
            painter.fillRect(rect, QColor("#e7ecf6"))
            painter.setPen(QColor("#7483a0"))
            painter.drawText(rect, center, "暂无封面")
        else:
            source = image.size().scaled(rect.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            crop = QRect(
                0,
                0,
                round(rect.width() * image.width() / source.width()),
                round(rect.height() * image.height() / source.height()),
            )
            crop.moveCenter(image.rect().center())
            painter.drawImage(rect, image, crop)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#4957cd" if selected else "#eeffffff"))
        painter.drawEllipse(QRect(159, 19, 22, 22))
        if selected:
            painter.setPen(QColor("white"))
            painter.drawLine(165, 30, 169, 34)
            painter.drawLine(169, 34, 176, 26)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#202940"))
        painter.drawText(
            14, 140, painter.fontMetrics().elidedText(project.name, Qt.TextElideMode.ElideRight, 171)
        )
        font.setBold(False)
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor("#61718d"))
        text = f"{project.thumbnail_count} 张   ·   #{project.id}"
        if not project.has_project_db:
            text = "缺少数据库"
        elif not project.has_workspace:
            text = "缺少工作区，请检查设置"
        painter.drawText(14, 163, text)
        painter.restore()


class Gallery(QListWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("gallery")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setItemDelegate(Cards(self))

    def populate(self, projects):
        self.clear()
        for project, image in projects:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, (project, image))
            item.setToolTip(f"{project.name}  ·  #{project.id}")
            item.setData(Qt.ItemDataRole.AccessibleTextRole, project.describe())
            if not (project.has_project_db and project.has_workspace):
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.addItem(item)

    def filter_items(self, query, select=False):
        with QSignalBlocker(self):
            return self._filter(query, select)

    def _filter(self, query, select):
        count = 0
        for i in range(self.count()):
            item = self.item(i)
            project, _ = item.data(Qt.ItemDataRole.UserRole)
            match = query.strip().casefold() in f"{project.name} {project.id}".casefold()
            if not match:
                item.setSelected(False)
            item.setHidden(not match)
            if match:
                count += 1
                if select and item.flags() & Qt.ItemFlag.ItemIsSelectable:
                    item.setSelected(True)
        return count

    def projects(self):
        return [
            item.data(Qt.ItemDataRole.UserRole)[0] for item in self.selectedItems() if not item.isHidden()
        ]
