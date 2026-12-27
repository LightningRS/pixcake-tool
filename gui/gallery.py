from itertools import islice
from pathlib import Path

from PySide6.QtCore import QEvent, QRect, QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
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
        yield from islice(folder.iterdir(), 40)


def previews(env, account, project):
    """按项目封面顺序选图，忽略重复路径、损坏文件和不可读目录。"""
    images = []
    seen = set()
    try:
        for path in cover_paths(env, account, project):
            if path in seen:
                continue
            seen.add(path)
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            size = reader.size()
            if not size.isValid() or size.isEmpty():
                continue
            size.scale(360, 360, Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(size)
            image = reader.read()
            if not image.isNull():
                images.append(image)
                if len(images) == 5:
                    break
    except OSError:
        pass
    return images


def scan(env, account):
    return [(p, previews(env, account, p)) for p in list_projects(env, account) if not p.disable]


class PreviewStrip(QFrame):
    """在卡片上方或下方平铺等高图片，不拦截鼠标。"""

    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet("QFrame {background:#172035; border-radius:8px;}")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(5)
        self.tiles = [QLabel() for _ in range(5)]
        for tile in self.tiles:
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(tile)

    def display(self, card, images, bounds):
        width = min(920, bounds.width() - 40) - 5 * (len(images) - 1)
        height = max(1, min(214, int(width / sum(i.width() / i.height() for i in images))))
        for index, tile in enumerate(self.tiles):
            if index < len(images):
                pixmap = QPixmap.fromImage(images[index]).scaledToHeight(
                    height, Qt.TransformationMode.SmoothTransformation
                )
                tile.setPixmap(pixmap)
                tile.setFixedSize(pixmap.size())
                tile.show()
            else:
                tile.clear()
                tile.hide()
        self.layout().activate()
        self.setFixedSize(self.layout().sizeHint())
        x = card.center().x() - self.width() // 2
        y = card.bottom() + 6
        if y + self.height() > bounds.bottom():
            y = card.top() - self.height() - 6
        self.move(max(bounds.left() + 4, min(x, bounds.right() - self.width() - 4)), max(bounds.top() + 4, y))
        self.show()


class Cards(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(202, 184)

    def paint(self, painter, option, index):
        project, images = index.data(Qt.ItemDataRole.UserRole)
        image = images[0] if images else None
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
        self.strip = PreviewStrip(self)
        self.hover_timer = QTimer(self)
        self.hover_timer.setSingleShot(True)
        self.hover_timer.timeout.connect(self.show_preview)
        self.hover_row = -1
        self.verticalScrollBar().valueChanged.connect(self.dismiss_preview)
        self.model().modelAboutToBeReset.connect(self.dismiss_preview)

    def dismiss_preview(self):
        self.hover_timer.stop()
        self.hover_row = -1
        self.strip.hide()

    def viewportEvent(self, event):
        if hasattr(self, "strip"):
            kind = event.type()
            if kind == QEvent.Type.MouseMove:
                index = self.indexAt(event.position().toPoint())
                if index.row() != self.hover_row:
                    self.dismiss_preview()
                    if index.isValid() and not event.buttons():
                        self.hover_row = index.row()
                        self.hover_timer.start(230)
            elif kind in (
                QEvent.Type.Leave,
                QEvent.Type.Hide,
                QEvent.Type.MouseButtonPress,
                QEvent.Type.Resize,
            ):
                self.dismiss_preview()
        return super().viewportEvent(event)

    def show_preview(self):
        item = self.item(self.hover_row)
        if not item or not self.isVisible() or not self.isEnabled() or item.isHidden():
            return
        _, images = item.data(Qt.ItemDataRole.UserRole)
        if images:
            rect = self.visualItemRect(item)
            rect.moveTopLeft(self.viewport().mapToGlobal(rect.topLeft()))
            self.strip.display(rect, images, self.screen().availableGeometry())

    def populate(self, projects):
        self.clear()
        for project, images in projects:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, (project, images))
            item.setData(Qt.ItemDataRole.AccessibleTextRole, project.describe())
            if not (project.has_project_db and project.has_workspace):
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.addItem(item)

    def filter_items(self, query, select=False):
        self.dismiss_preview()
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
