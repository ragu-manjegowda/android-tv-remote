from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QFont, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QApplication, QSizePolicy, QWidget

from android_tv_remote.ui.keymap import DIRECTIONS


class TrackpadWidget(QWidget):
    mouseReport = pyqtSignal(int, int, int, int)
    pointerModeChanged = pyqtSignal()

    def __init__(self, keymap, parent=None):
        super().__init__(parent)
        escape = keymap.keys["escape"][0]
        click = keymap.keys["click"]
        moves = "/".join(next(iter(keymap.keys[name]), "—") for name in DIRECTIONS)
        self.capture_hint = (
            "Slide to move the TV cursor • Tap to click\n"
            f"Two fingers to scroll • {escape} to release"
        )
        self.pointer_hint = (
            f"{moves} to move\n"
            + (f"{click[0]} to click • " if click else "")
            + f"{escape} to leave"
        )
        self.setMinimumSize(200, max(96, self.fontMetrics().height() * 6))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Trackpad")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.can_capture = QApplication.platformName() in {
            "xcb",
            "windows",
            "cocoa",
        }
        self.captured = False
        self.pointer_active = False
        self.mouse_buttons = 0
        self.scroll_remainder = 0
        self.press_pos = None
        self.is_dragging = False
        self.set_status("Connect to a TV to use the trackpad.")

    def set_status(self, message=None):
        if message is not None:
            self.leave_pointer()
        self.status = message
        self.setEnabled(message is None)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        painter.setBrush(palette.brush(QPalette.ColorRole.Button))
        painter.setPen(QPen(palette.color(QPalette.ColorRole.Mid), 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 16, 16)
        painter.setPen(QPen(palette.color(QPalette.ColorRole.ButtonText)))
        font = painter.font()
        font.setFamily("Inter")
        font.setPointSize(10)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)

        if self.status is not None:
            label = self.status
        elif self.captured:
            label = self.capture_hint
        elif self.pointer_active:
            label = self.pointer_hint
        elif self.can_capture:
            label = "Click here to control the TV cursor"
        else:
            label = "Drag to move the TV cursor\nTap to click • Two fingers to scroll"
        painter.drawText(
            self.rect().adjusted(12, 8, -12, -8),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            label,
        )

    def enter_pointer(self):
        if self.isEnabled() and not self.pointer_active:
            self.setFocus()
            self.pointer_active = True
            self.pointerModeChanged.emit()
            self.update()

    def move_by_key(self, horizontal, vertical, fast=False):
        if self.pointer_active:
            step = 48 if fast else 12
            self.mouseReport.emit(
                self.mouse_buttons, horizontal * step, vertical * step, 0
            )

    def leave_pointer(self):
        if self.pointer_active:
            self.pointer_active = False
            self.pointerModeChanged.emit()
            self.update()
        if self.captured:
            self.captured = False
            self.setMouseTracking(False)
            self.releaseMouse()
            QCursor.setPos(self.capture_origin)
            self.update()
        if self.mouse_buttons:
            self.mouse_buttons = 0
            self.mouseReport.emit(0, 0, 0, 0)
        self.press_pos = None
        self.is_dragging = False
        self.scroll_remainder = 0

    def _mouse_button(self, button, pressed):
        mask = {
            Qt.MouseButton.LeftButton: 1,
            Qt.MouseButton.RightButton: 2,
            Qt.MouseButton.MiddleButton: 4,
        }.get(button, 0)
        buttons = self.mouse_buttons | mask if pressed else self.mouse_buttons & ~mask
        if self.mouse_buttons != buttons:
            self.mouse_buttons = buttons
            self.mouseReport.emit(buttons, 0, 0, 0)

    def click_button(self, button):
        if self.isEnabled():
            self._mouse_button(button, True)
            self._mouse_button(button, False)

    def focusOutEvent(self, event):
        self.leave_pointer()
        super().focusOutEvent(event)

    def hideEvent(self, event):
        self.leave_pointer()
        super().hideEvent(event)

    def wheelEvent(self, event):
        self.scroll_remainder += event.angleDelta().y()
        steps = int(self.scroll_remainder / 120)
        if steps:
            self.scroll_remainder -= steps * 120
            self.mouseReport.emit(self.mouse_buttons, 0, 0, steps)
        event.accept()

    def mousePressEvent(self, event):
        if self.captured:
            self._mouse_button(event.button(), True)
        elif self.can_capture:
            if event.button() == Qt.MouseButton.LeftButton:
                self.capture_origin = self.last_pos = event.globalPosition().toPoint()
                self.warp_target = None
                self.captured = True
                self.enter_pointer()
                self.setMouseTracking(True)
                self.grabMouse(QCursor(Qt.CursorShape.BlankCursor))
                self.update()
        else:
            self.enter_pointer()
            self.press_pos = self.last_pos = event.pos()
            self.is_dragging = False

    def mouseMoveEvent(self, event):
        if self.captured:
            position = event.globalPosition().toPoint()
            if position == self.warp_target:
                self.warp_target = None
            else:
                delta = position - self.last_pos
                if not delta.isNull():
                    self.mouseReport.emit(self.mouse_buttons, delta.x(), delta.y(), 0)
            self.last_pos = position
            if self.warp_target is None and not self.rect().adjusted(
                8, 8, -8, -8
            ).contains(event.pos()):
                self.warp_target = self.mapToGlobal(self.rect().center())
                QCursor.setPos(self.warp_target)
        elif self.press_pos is not None:
            if (
                self.is_dragging
                or (event.pos() - self.press_pos).manhattanLength()
                >= QApplication.startDragDistance()
            ):
                delta = event.pos() - self.last_pos
                self.is_dragging = True
                self.last_pos = event.pos()
                self.mouseReport.emit(0, delta.x(), delta.y(), 0)

    def mouseReleaseEvent(self, event):
        if self.captured:
            self._mouse_button(event.button(), False)
        elif self.press_pos is not None:
            if not self.is_dragging:
                self.click_button(event.button())
            self.press_pos = None
