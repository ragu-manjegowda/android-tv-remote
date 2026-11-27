import os
import sys
from pathlib import Path

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)


def label(text, role=None):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    return widget


class StatusLabel(QLabel):
    def __init__(self):
        super().__init__("No TV connected")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setObjectName("footer")
        self.setIndent(0)
        self.setWordWrap(True)

    def sizeHint(self):
        margins = self.contentsMargins()
        width = (
            self.fontMetrics().horizontalAdvance(self.text())
            + margins.left()
            + margins.right()
            + 1
        )
        return QSize(width, self.heightForWidth(width))


class Surface(QFrame):
    def __init__(self, title="", layer="section", action=None):
        super().__init__()
        self.setProperty("layer", layer)
        self.body = QVBoxLayout(self)
        inset = 12 if layer == "section" else 9
        self.body.setContentsMargins(inset, inset, inset, inset)
        self.body.setSpacing(7)
        if title:
            self.setAccessibleName(title)
            header = QHBoxLayout()
            header.addWidget(label(title, "title"), 1)
            if action:
                header.addWidget(action)
            self.body.addLayout(header)


class ScrollPage(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(2, 2, 2, 2)
        self.body.setSpacing(10)
        self.setWidget(self.content)
        self.viewport().setAutoFillBackground(False)
        self.content.setAutoFillBackground(False)


class SectionPair(QWidget):
    def __init__(self, left, right, breakpoint, weights=(1, 1), spacing=10):
        super().__init__()
        self.breakpoint = breakpoint
        self.row = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(spacing)
        self.row.addWidget(left, weights[0])
        self.row.addWidget(right, weights[1])

    def resizeEvent(self, event):
        direction = (
            QBoxLayout.Direction.LeftToRight
            if event.size().width() >= self.breakpoint
            else QBoxLayout.Direction.TopToBottom
        )
        if self.row.direction() != direction:
            self.row.setDirection(direction)
        super().resizeEvent(event)


class DeviceDelegate(QStyledItemDelegate):
    address_role = Qt.ItemDataRole.UserRole
    status_role = address_role + 1

    def sizeHint(self, option, index):
        return QSize(0, 2 * option.fontMetrics.height() + 24)

    def paint(self, painter, option, index):
        roles = QPalette.ColorRole
        palette = QApplication.palette()
        rect = option.rect.adjusted(1, 2, -1, -2)
        selected = option.state & (
            QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(palette.color(roles.Window))
        painter.setPen(
            QPen(
                palette.color(roles.Highlight if selected else roles.Mid),
                2 if selected else 1,
            )
        )
        painter.drawRoundedRect(rect, 10, 10)
        body = rect.adjusted(12, 4, -12, -4)
        status = index.data(self.status_role)
        status_width = option.fontMetrics.horizontalAdvance(status)
        status_left = body.right() - status_width
        painter.setPen(QPen(palette.color(roles.Highlight), 2))
        painter.drawLine(
            status_left - 7,
            body.center().y() - 8,
            status_left - 7,
            body.center().y() + 8,
        )
        painter.setPen(palette.color(roles.WindowText))
        painter.drawText(
            body,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            status,
        )
        font = QFont(option.font)
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        title = QRect(
            body.left(),
            body.top(),
            max(0, status_left - body.left() - 16),
            body.height() // 2,
        )
        painter.drawText(
            title,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
            metrics.elidedText(
                index.data(), Qt.TextElideMode.ElideRight, title.width()
            ),
        )
        painter.setFont(option.font)
        painter.setPen(palette.color(roles.PlaceholderText))
        painter.drawText(
            body,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
            index.data(self.address_role),
        )
        painter.restore()


class DeviceList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setItemDelegate(DeviceDelegate(self))
        self.setAccessibleName("Available TVs")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.viewport().setAutoFillBackground(False)

    def sizeHint(self):
        return QSize(
            0,
            min(self.count(), 5) * max(0, self.sizeHintForRow(0))
            + 2 * self.frameWidth(),
        )


def create_application():
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_QPA_PLATFORMTHEME", "gtk3")
    app = QApplication(sys.argv)
    roles = QPalette.ColorRole
    palette = app.palette()
    dark = palette.color(roles.Window).lightness() < 128
    card, section, ink, muted, edge, accent, danger = (
        (
            "#002b36",
            "#073642",
            "#eee8d5",
            "#93a1a1",
            "#586e75",
            "#859900",
            "#ef897a",
        )
        if dark
        else (
            "#fdf6e3",
            "#eee8d5",
            "#073642",
            "#526970",
            "#839496",
            "#186aa5",
            "#a22c24",
        )
    )
    if sys.version_info >= (3, 11):
        import tomllib

        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        variant = "dark" if dark else "light"
        try:
            with (config / "alacritty" / "themes" / f"solarized_{variant}.toml").open(
                "rb"
            ) as theme:
                colors = tomllib.load(theme)["colors"]
            custom = (
                colors["primary"]["background"],
                colors["normal"]["black" if dark else "white"],
                colors["normal"]["white" if dark else "black"],
                colors["bright"]["cyan" if dark else "green"],
                colors["bright"]["green" if dark else "blue"],
            )
            if all(
                isinstance(value, str) and QColor(value).isValid() for value in custom
            ):
                card, section, ink, muted, edge = custom
        except (OSError, ValueError, KeyError, TypeError):
            pass
    for role, color in (
        (roles.Window, card),
        (roles.Base, card),
        (roles.Button, section),
        (roles.Text, ink),
        (roles.WindowText, ink),
        (roles.ButtonText, ink),
        (roles.PlaceholderText, muted),
        (roles.Mid, edge),
        (roles.Highlight, accent),
        (roles.HighlightedText, card if dark else "#ffffff"),
    ):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(
        """
        QMainWindow#remoteWindow, QTabWidget::pane, QStackedWidget, QScrollArea, QListWidget {
            background: transparent; border: none;
        }
        QTabBar { background: palette(button); border: 1px solid palette(mid); border-radius: 10px; }
        QTabBar::tab { color: palette(window-text); padding: 7px 15px; margin: 2px;
                       border: 1px solid transparent; border-radius: 7px; }
        QTabBar::tab:selected, QTabBar::tab:focus { background: palette(window); border-color: palette(highlight); }
        QTabWidget::pane { top: 4px; }
        QFrame[layer="section"], QFrame[layer="card"] {
            background: palette(button); border: 1px solid palette(mid); border-radius: 16px;
        }
        QFrame[layer="card"] { background: palette(window); border-radius: 10px; }
        QLabel { color: palette(window-text); background: transparent; }
        QLabel[role="title"] { font-weight: bold; }
        QLabel[role="muted"], QLabel#footer { color: palette(placeholder-text); }
        QLabel[role="state"] { border-left: 3px solid palette(highlight); padding-left: 7px; }
        QLabel#footer { background: palette(button); border-radius: 7px; padding: 4px 10px; }
        QPushButton, QLineEdit {
            background: palette(window); color: palette(window-text); border: 1px solid palette(mid);
            border-radius: 8px; padding: 6px 8px; min-height: 18px;
        }
        QFrame[layer="card"] QPushButton { background: palette(button); }
        QPushButton#btn_danger { color: DANGER_COLOR; }
        QPushButton:hover, QPushButton:focus, QLineEdit:focus { border: 1px solid palette(highlight); }
        QPushButton:pressed { background: palette(highlight); color: palette(highlighted-text); }
        QPushButton:disabled, QLineEdit:disabled { color: palette(placeholder-text); border-style: dashed; }
        QScrollBar:vertical { width: 8px; background: transparent; }
        QScrollBar::handle:vertical { background: palette(mid); border-radius: 4px; min-height: 22px; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
    """.replace("DANGER_COLOR", danger)
    )
    return app
