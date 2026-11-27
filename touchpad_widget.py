from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QFont, QPainter, QPalette, QPen
from PyQt6.QtWidgets import QApplication, QSizePolicy, QWidget


class TrackpadWidget(QWidget):
    mouseReport = pyqtSignal(int, int, int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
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
        self.mouse_buttons = 0
        self.scroll_remainder = 0
        self.press_pos = None
        self.is_dragging = False
        self.set_status("Connect to a TV to use the trackpad.")

    def set_status(self, message=None):
        if message is not None:
            self._release_pointer()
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
            label = "Slide to move the TV cursor • Tap to click\nTwo fingers to scroll • Esc to release"
        elif self.can_capture:
            label = "Click here to control the TV cursor"
        else:
            label = "Drag to move the TV cursor\nTap to click • Two fingers to scroll"
        painter.drawText(
            self.rect().adjusted(12, 8, -12, -8),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            label,
        )

    def _release_pointer(self):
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

    def keyPressEvent(self, event):
        if self.captured and event.key() == Qt.Key.Key_Escape:
            self._release_pointer()
            event.accept()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        self._release_pointer()
        super().focusOutEvent(event)

    def hideEvent(self, event):
        self._release_pointer()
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
                self.setFocus()
                self.setMouseTracking(True)
                self.grabMouse(QCursor(Qt.CursorShape.BlankCursor))
                self.update()
        else:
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
