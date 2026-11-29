# Copyright (c) 2025 Rex Ackermann. All rights reserved.
# Modified by Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.
import asyncio
import logging
import sys
import time

import qasync
from android_tv_remote.backends.adb_mouse import AdbMouse
from android_tv_remote.backends.shield_mouse import ShieldMouse
from android_tv_remote.core.config import cfg
from android_tv_remote.core.controller import AndroidTVController
from android_tv_remote.core.discovery import DeviceDiscovery
from android_tv_remote.ui.input_state import (
    InputEffect,
    InputEvent,
    InputSession,
)
from android_tv_remote.ui.keyboard import TVKeyboard
from android_tv_remote.ui.keymap import DIRECTIONS, Keymap
from android_tv_remote.ui.surfaces import (
    DeviceDelegate,
    DeviceList,
    ScrollPage,
    SectionPair,
    StatusLabel,
    Surface,
    create_application,
    label,
)
from android_tv_remote.ui.trackpad import TrackpadWidget
from PyQt6.QtCore import QEvent, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger(__name__)


class LongPressButton(QPushButton):
    """Button that distinguishes between short clicks and long presses."""

    longPressed = pyqtSignal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._handle_timeout)
        self._long_press_triggered = False

        self._repeat_timer = QTimer(self)
        self._repeat_timer.timeout.connect(self._handle_repeat)

    def mousePressEvent(self, event):
        self._long_press_triggered = False
        self._timer.start(350)  # 350ms for long press
        self._repeat_timer.stop()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._timer.stop()
        self._repeat_timer.stop()
        if self._long_press_triggered:
            # Consume the release to prevent triggering the normal click
            return
        super().mouseReleaseEvent(event)

    def _handle_timeout(self):
        self._long_press_triggered = True
        self.longPressed.emit()
        self._start_time = time.time()
        self._repeat_timer.start(250)  # Start slow, then accelerate

    def _handle_repeat(self):
        # Time-based acceleration: 250ms -> 30ms over 2 seconds
        elapsed = time.time() - self._start_time
        interval = max(30, int(250 - (elapsed * 110)))  # 110ms/s decay
        self._repeat_timer.setInterval(interval)
        self.click()


class AndroidTVRemoteApp(QMainWindow):
    # Signals for thread-safe UI updates from discovery thread
    device_found_sig = pyqtSignal(dict)
    device_lost_sig = pyqtSignal(dict)

    def __init__(self):
        super().__init__()

        self.setWindowTitle("Android TV Remote")
        self.setObjectName("remoteWindow")
        if sys.platform.startswith("linux"):
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        screen = QApplication.screenAt(QCursor.pos()) or self.screen()
        available = screen.availableGeometry().size()
        self.setMinimumSize(QSize(540, 440).boundedTo(available))
        self.resize(available.width() // 3, available.height() * 3 // 4)

        # Controllers
        self.tv_controller = AndroidTVController()
        self.keymap = Keymap(cfg)
        self.input_session = InputSession()
        self.pointer_client = None
        self.shield_ports = {}
        self.discovery = DeviceDiscovery(self.on_device_found, self.on_device_lost)

        # Connect Signals
        self.device_found_sig.connect(self._add_device_sub)
        self.device_lost_sig.connect(self._remove_device_sub)

        # UI Setup
        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.main_layout = QVBoxLayout(self.central_widget)

        self.setup_ui()
        self.setup_callbacks()
        self._mode_views = {
            "dpad": ("D-pad mode", self.remote_scroll),
            "pointer": ("Pointer mode", self.trackpad),
            "typing": ("Typing mode", self.txt_input),
        }
        self._input_notifications = {
            (self.txt_input, QEvent.Type.FocusIn): InputEvent.EDITOR_FOCUS,
            (self.txt_input, QEvent.Type.FocusOut): InputEvent.EDITOR_BLUR,
            (self.trackpad, QEvent.Type.FocusOut): InputEvent.POINTER_BLUR,
            (self.trackpad, QEvent.Type.Hide): InputEvent.POINTER_LOST,
            (self.remote_scroll, QEvent.Type.Hide): InputEvent.RESET,
            (self, QEvent.Type.WindowDeactivate): InputEvent.WINDOW_DEACTIVATE,
        }
        for widget in (
            self,
            self.tabs,
            self.tabs.tabBar(),
            self.remote_scroll,
            *self.remote_scroll.findChildren(QWidget),
        ):
            widget.installEventFilter(self)

        # Start Discovery
        self.discovery.start_discovery()

        self.startup_timer = QTimer(self)
        self.startup_timer.setSingleShot(True)
        self.startup_timer.timeout.connect(self.auto_connect_startup)
        self.startup_timer.start(100)

    def auto_connect_startup(self):
        last_ip = cfg.get("last_connected_device_ip")
        if last_ip:
            self.update_status(f"Auto-connecting to {last_ip}...")
            asyncio.create_task(self._perform_connect(last_ip))
        else:
            self.update_status("Scanning for devices...")

    def setup_ui(self):
        self.tabs = QTabWidget()
        self.main_layout.setContentsMargins(14, 12, 14, 10)
        self.main_layout.setSpacing(8)
        self.main_layout.addWidget(self.tabs)
        self._build_devices_tab()
        self._build_remote_tab()
        self._build_settings_tab()
        self._enable_remote(False)
        self.status_label = StatusLabel()
        footer = QHBoxLayout()
        footer.addWidget(self.status_label)
        footer.addStretch(1)
        self.main_layout.addLayout(footer)
        self.status_timer = QTimer(self)
        self.status_timer.setSingleShot(True)
        self.status_timer.timeout.connect(
            lambda: self.status_label.setText(self.last_status)
        )
        self.last_status = self.status_label.text()

    def _build_devices_tab(self):
        self.devices_tab = ScrollPage()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_discovery)
        available = Surface("Available TVs", action=refresh)
        self.device_list_widget = DeviceList()
        self.device_list_widget.itemActivated.connect(self.connect_to_selected_device)
        available.body.addWidget(self.device_list_widget)
        self.empty_devices = Surface("No TVs found", "card")
        self.empty_devices.body.addWidget(
            label("Refresh to scan again, or connect by IP below.", "muted")
        )
        available.body.addWidget(self.empty_devices)
        self.devices_tab.body.addWidget(available)

        actions = Surface("Connection actions")
        row = QHBoxLayout()
        connect = QPushButton("Connect by IP")
        connect.clicked.connect(self.manual_connect_dialog)
        self.repair_button = QPushButton("Re-pair selected TV")
        self.repair_button.clicked.connect(self.repair_selected_device)
        self.device_list_widget.itemSelectionChanged.connect(self._sync_device_actions)
        row.addWidget(connect, 1)
        row.addWidget(self.repair_button, 1)
        actions.body.addLayout(row)
        self._sync_device_actions()
        self.devices_tab.body.addWidget(actions)
        self.devices_tab.body.addStretch()
        self.tabs.addTab(self.devices_tab, "Devices")

    def _build_remote_tab(self):
        self.remote_scroll = ScrollPage()
        self.remote_tab = self.remote_scroll.content
        self.input_mode = label("D-pad mode", "state")
        navigation = Surface("Navigation", action=self.input_mode)
        self.dpad_card = self._build_dpad_card()
        self.trackpad_card = self._build_trackpad_card()
        navigation.body.addWidget(
            SectionPair(self.dpad_card, self.trackpad_card, 415, (5, 6)), 1
        )
        self.remote_scroll.body.addWidget(navigation, 1)

        controls = QVBoxLayout()
        self.remote_scroll.body.addLayout(controls, 2)
        self.power_section = Surface("Power & channels")
        self.power_section.body.addWidget(
            self._key_row(
                (
                    ("Power", "POWER", "Power"),
                    ("CH +", "PAGE_UP", "Channel up"),
                    ("CH −", "PAGE_DOWN", "Channel down"),
                )
            )
        )
        self.volume_section = Surface("Volume")
        self.volume_section.body.addWidget(
            self._key_row(
                (
                    ("Vol −", "VOLUME_DOWN", "Volume down"),
                    ("Mute", "VOLUME_MUTE", "Mute"),
                    ("Vol +", "VOLUME_UP", "Volume up"),
                )
            )
        )
        controls.addWidget(SectionPair(self.power_section, self.volume_section, 780))
        self.playback_section = Surface("Playback")
        playback_left = self._key_row(
            (
                ("⏮", "MEDIA_PREVIOUS", "Previous"),
                ("◀◀", "MEDIA_REWIND", "Rewind"),
                ("▶", "MEDIA_PLAY", "Play"),
            )
        )
        playback_right = self._key_row(
            (
                ("Ⅱ", "MEDIA_PAUSE", "Pause"),
                ("▶▶", "MEDIA_FAST_FORWARD", "Fast forward"),
                ("⏭", "MEDIA_NEXT", "Next"),
            )
        )
        self.playback_section.body.addWidget(
            SectionPair(playback_left, playback_right, 390, spacing=6)
        )
        self.playback_section.body.addWidget(
            self._key_row((("■ Stop", "MEDIA_STOP", "Stop"),))
        )
        controls.addWidget(self.playback_section)
        self.txt_input = TVKeyboard(self.keymap)
        paste = QPushButton("Paste")
        paste.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        paste.setToolTip("Send text from the laptop clipboard to the focused TV field")
        paste.clicked.connect(self._paste_to_tv)
        self.keyboard_section = Surface("Keyboard input", action=paste)
        self.txt_input.textCommitted.connect(
            lambda text: self.tv_controller.send_text(text)
        )
        self.txt_input.tvKey.connect(lambda key: self.tv_controller.send_key(key))
        self.txt_input.finishedTyping.connect(
            lambda: self._input_event(InputEvent.FINISH_TYPING)
        )
        keyboard_row = QHBoxLayout()
        keyboard_row.addWidget(self.txt_input, 1)
        submit = QPushButton("Enter")
        submit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        submit.setToolTip("Send Android Enter (for example, Go in a browser)")
        submit.clicked.connect(self.txt_input.submit)
        keyboard_row.addWidget(submit)
        self.keyboard_section.body.addLayout(keyboard_row)
        controls.addWidget(self.keyboard_section)
        controls.addWidget(self._build_shortcuts_card())
        controls.addStretch()
        self.tabs.addTab(self.remote_scroll, "Remote")

    def _build_shortcuts_card(self):
        card = Surface(layer="card")
        card.setAccessibleName("Shortcuts")
        self.shortcuts_toggle = QPushButton()
        self.shortcuts_toggle.setCheckable(True)
        card.body.addWidget(self.shortcuts_toggle)
        self.shortcuts_body = QWidget()
        grid = QGridLayout(self.shortcuts_body)
        grid.setContentsMargins(0, 0, 0, 0)
        for row, (bindings, description) in enumerate(self.keymap.help_rows()):
            keys = label(bindings, "title")
            keys.setWordWrap(True)
            action = label(description)
            action.setWordWrap(True)
            grid.addWidget(keys, row, 0)
            grid.addWidget(action, row, 1)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 3)
        card.body.addWidget(self.shortcuts_body)
        self._show_shortcuts(False)
        self.shortcuts_toggle.toggled.connect(self._show_shortcuts)
        return card

    def _show_shortcuts(self, visible):
        self.shortcuts_body.setVisible(visible)
        caption = ("Hide" if visible else "Show") + " shortcuts"
        bindings = " / ".join(self.keymap.keys["help"])
        self.shortcuts_toggle.setText(
            f"{caption}  ·  {bindings}" if bindings else caption
        )
        if visible:
            self._input_event(InputEvent.RESET)
            self.shortcuts_toggle.setFocus()
            self.remote_scroll.ensureWidgetVisible(self.shortcuts_toggle)

    def _input_event(self, event, capture_at=None):
        previous, current, effect = self.input_session.dispatch(event)
        if effect is InputEffect.TV_BACK:
            self.tv_controller.send_key("BACK")
        if previous is current:
            return
        if previous.mode == "typing" and current.mode != "typing":
            self.txt_input.reset_echo()
        self.trackpad.apply_transition(previous, capture_at)
        caption, target = self._mode_views[current.mode]
        self.input_mode.setText(caption)
        if effect is InputEffect.FOCUS_MODE:
            if target is not self.remote_scroll:
                self.remote_scroll.ensureWidgetVisible(target)
            target.setFocus()

    def _paste_to_tv(self):
        self._input_event(InputEvent.TYPE)
        self.txt_input.paste()

    def _key_button(self, text, key, name, long_key=None, repeat=False):
        button = LongPressButton(text) if long_key or repeat else QPushButton(text)
        button.setAccessibleName(name)
        button.setToolTip(name)
        button.clicked.connect(lambda: self.tv_controller.send_key(key))
        if long_key:
            button.longPressed.connect(
                lambda: self.tv_controller.send_key(long_key, "START_LONG")
            )
            button.released.connect(
                lambda: (
                    self.tv_controller.send_key(long_key, "END_LONG")
                    if button._long_press_triggered
                    else None
                )
            )
        return button

    def _key_row(self, keys):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for text, key, name in keys:
            row.addWidget(self._key_button(text, key, name), 1)
        return widget

    def _build_dpad_card(self):
        card = Surface("D-pad", "card")
        grid = QGridLayout()
        grid.setSpacing(4)
        for index in range(3):
            grid.setColumnStretch(index, 1)
            grid.setRowStretch(index, 1)
        for row, column, text, key, name in (
            (0, 1, "▲", "DPAD_UP", "Up"),
            (1, 0, "◀", "DPAD_LEFT", "Left"),
            (1, 1, "OK", "DPAD_CENTER", "OK"),
            (1, 2, "▶", "DPAD_RIGHT", "Right"),
            (2, 1, "▼", "DPAD_DOWN", "Down"),
        ):
            button = self._key_button(
                text, key, name, "CENTER" if text == "OK" else None, repeat=True
            )
            if text == "OK":
                button.setObjectName("btn_center")
            button.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
            )
            button.setMinimumHeight(button.fontMetrics().height() * 2)
            grid.addWidget(button, row, column)
        for column, (text, key) in enumerate(
            (("Back", "BACK"), ("Home", "HOME"), ("Menu", "SETTINGS"))
        ):
            grid.addWidget(
                self._key_button(text, key, text, key if text != "Menu" else None),
                3,
                column,
            )
        card.body.addLayout(grid, 1)
        return card

    def _build_trackpad_card(self):
        card = Surface("Trackpad", "card")
        self.trackpad = TrackpadWidget(self.keymap, self.input_session)
        self.trackpad.inputRequested.connect(self._input_event)
        card.body.addWidget(self.trackpad, 1)
        self.trackpad_buttons = QWidget()
        button_row = QHBoxLayout(self.trackpad_buttons)
        button_row.setContentsMargins(0, 0, 0, 0)
        for name, button in (
            ("Left click", Qt.MouseButton.LeftButton),
            ("Right click", Qt.MouseButton.RightButton),
        ):
            control = QPushButton(name)
            control.clicked.connect(
                lambda checked=False, button=button: self.trackpad.click_button(button)
            )
            button_row.addWidget(control, 1)
        self.trackpad_buttons.setEnabled(False)
        card.body.addWidget(self.trackpad_buttons)
        self.trackpad_retry = QPushButton("Retry trackpad")
        self.trackpad_retry.clicked.connect(self._trackpad_action)
        self.trackpad_retry.hide()
        card.body.addWidget(self.trackpad_retry)
        self.trackpad_pin_row = QWidget()
        pin_layout = QHBoxLayout(self.trackpad_pin_row)
        pin_layout.setContentsMargins(0, 0, 0, 0)
        self.trackpad_pin = QLineEdit()
        self.trackpad_pin.setPlaceholderText("Shield PIN")
        self.trackpad_pin.setAccessibleName("Shield trackpad PIN")
        self.trackpad_pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.trackpad_pin.setMaxLength(16)
        pin_layout.addWidget(self.trackpad_pin, 1)
        submit_pin = QPushButton("Pair")
        submit_pin.clicked.connect(self._submit_trackpad_pin)
        self.trackpad_pin.returnPressed.connect(self._submit_trackpad_pin)
        pin_layout.addWidget(submit_pin)
        self.trackpad_pin_row.hide()
        card.body.addWidget(self.trackpad_pin_row)
        note = label(
            "Verified on NVIDIA Shield TV with PIN pairing. Other TVs are untested.",
            "muted",
        )
        note.setWordWrap(True)
        card.body.addWidget(note)
        return card

    def _build_settings_tab(self):
        self.settings_tab = ScrollPage()
        connection = Surface("Active connection")
        card = Surface(layer="card")
        row = QHBoxLayout()
        details = QVBoxLayout()
        self.connection_title = label("No active connection", "title")
        self.connection_title.setWordWrap(True)
        self.connection_detail = label(
            "Choose a TV in Devices to get started.", "muted"
        )
        self.connection_detail.setWordWrap(True)
        details.addWidget(self.connection_title)
        details.addWidget(self.connection_detail)
        row.addLayout(details, 1)
        self.connection_state = label("", "state")
        self.connection_state.setWordWrap(True)
        self.connection_state.hide()
        row.addWidget(self.connection_state)
        card.body.addLayout(row)
        connection.body.addWidget(card)
        self.settings_tab.body.addWidget(connection)
        recovery = Surface("Pairing & recovery")
        self.forget_button = QPushButton("Forget trackpad")
        self.forget_button.setEnabled(False)
        self.forget_button.clicked.connect(self._forget_trackpad)
        reset = QPushButton("Clear all remote pairings…")
        reset.setObjectName("btn_danger")
        reset.clicked.connect(self.reset_pairing_keys)
        for title, description, button in (
            (
                "Shield trackpad",
                "Forget the mouse pairing for this Shield only.",
                self.forget_button,
            ),
            (
                "Android TV Remote pairings",
                "Disconnect and require fresh pairing with every TV.",
                reset,
            ),
        ):
            card = Surface(layer="card")
            row = QHBoxLayout()
            details = QVBoxLayout()
            details.addWidget(label(title, "title"))
            note = label(description, "muted")
            note.setWordWrap(True)
            details.addWidget(note)
            row.addLayout(details, 1)
            row.addWidget(button)
            card.body.addLayout(row)
            recovery.body.addWidget(card)
        self.settings_tab.body.addWidget(recovery)
        self.settings_tab.body.addStretch()
        self.tabs.addTab(self.settings_tab, "Settings")

    def _enable_remote(self, enabled):
        for widget in (
            self.dpad_card,
            self.power_section,
            self.volume_section,
            self.playback_section,
        ):
            widget.setEnabled(enabled)
        self.keyboard_section.setEnabled(enabled and self.trackpad_pin_row.isHidden())

    def _set_pin_visible(self, visible):
        self.trackpad_pin_row.setVisible(visible)
        self.keyboard_section.setEnabled(
            self.tv_controller.is_connected and not visible
        )

    def setup_callbacks(self):
        self.tv_controller.on_connect_callback = self.handle_connected
        self.tv_controller.on_disconnect_callback = self.handle_disconnected
        self.tv_controller.on_error_callback = self.handle_error

    # -- Device Discovery Logic --
    def on_device_found(self, device_info):
        self.device_found_sig.emit(device_info)

    def on_device_lost(self, device_info):
        self.device_lost_sig.emit(device_info)

    def _device_item(self, ip):
        for index in range(self.device_list_widget.count()):
            item = self.device_list_widget.item(index)
            if item.data(DeviceDelegate.address_role) == ip:
                return item
        return None

    def _sync_device_actions(self):
        has_devices = self.device_list_widget.count() > 0
        self.device_list_widget.setVisible(has_devices)
        self.device_list_widget.updateGeometry()
        self.empty_devices.setVisible(not has_devices)
        self.repair_button.setEnabled(bool(self.device_list_widget.selectedItems()))

    def _update_device_status(self, item):
        ip = item.data(DeviceDelegate.address_role)
        connected = (
            self.tv_controller.is_connected and self.tv_controller.ip_address == ip
        )
        status = (
            "Connected"
            if connected
            else "Paired"
            if self.tv_controller.is_paired(ip)
            else "Discovered"
        )
        item.setData(DeviceDelegate.status_role, status)
        item.setData(
            Qt.ItemDataRole.AccessibleTextRole, f"{item.text()}, {ip}, {status}"
        )
        item.setToolTip(f"{item.text()} ({ip}) · {status}")

    def _add_device_sub(self, device_info):
        ip = device_info["ip"]
        port = device_info.get("port")
        if device_info.get("service_type") == "_nv_shield_remote._tcp.local.":
            self.shield_ports[ip] = port
        item = self._device_item(ip)
        if item is None:
            item = QListWidgetItem(device_info["name"])
            item.setData(DeviceDelegate.address_role, ip)
            self._update_device_status(item)
            self.device_list_widget.addItem(item)
            self.update_status(f"Found: {item.text()}")
        elif port == 6466:
            item.setText(device_info["name"])
            self._update_device_status(item)
        if self.tv_controller.is_connected and self.tv_controller.ip_address == ip:
            self.connection_title.setText(item.text())
            self.connection_detail.setText(ip)
        self._sync_device_actions()

    def _remove_device_sub(self, device_info):
        item = self._device_item(device_info["ip"])
        if item is not None:
            self.device_list_widget.takeItem(self.device_list_widget.row(item))
            self._sync_device_actions()

    def refresh_discovery(self):
        self.update_status("Refreshing discovery...")
        self.device_list_widget.clear()
        self._sync_device_actions()
        self.discovery.stop_discovery()
        self.discovery = DeviceDiscovery(self.on_device_found, self.on_device_lost)
        self.discovery.start_discovery()

    # -- Connection Logic --
    @qasync.asyncSlot()
    async def connect_to_selected_device(self):
        item = self.device_list_widget.currentItem()
        if not item:
            return

        ip = item.data(Qt.ItemDataRole.UserRole)
        if not ip:
            return

        # Check if paired
        if not self.tv_controller.is_paired(ip):
            # Non-blocking dialog to avoid qasync re-entrancy on 3.14
            self.update_status(f"Device {ip} needs pairing...")
            asyncio.create_task(self._handle_unpaired_device(ip))
            return

        # Already paired, just connect in authorized mode
        await self._perform_connect(ip, wait_for_ready=True)

    async def _handle_unpaired_device(self, ip):
        """Handle device that needs pairing (non-blocking)."""
        reply = QMessageBox.question(
            self,
            "Pair Device",
            f"Device {ip} is not paired. Would you like to start pairing?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            # 1. Connect in pairing mode (don't wait for 'ready' signal)
            await self._perform_connect(ip, wait_for_ready=False)
            # 2. Start pairing flow
            await self.start_pairing_flow()

    def manual_connect_dialog(self):
        ip, ok = QInputDialog.getText(self, "Connect", "Enter TV IP Address:")
        if ok and ip:
            asyncio.create_task(self._perform_connect(ip))

    async def _perform_connect(self, ip, wait_for_ready=True):
        # Sanitize IP
        import re

        ip_match = re.search(r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})", ip)
        if not ip_match:
            self.update_status(f"Invalid IP: {ip}")
            return
        ip = ip_match.group(1)

        # Don't reconnect if already connected to this IP
        if self.tv_controller.is_connected and self.tv_controller.ip_address == ip:
            self.update_status(f"Already connected to {ip}")
            return

        self._disconnect_trackpad()
        self.update_status(f"Connecting to {ip}...")
        success = await self.tv_controller.connect(ip, wait_for_ready=wait_for_ready)

        if success:
            # handle_connected will be called via callback from controller
            pass
        else:
            self.show_error_message("Connection Error", f"Failed to connect to {ip}")

    def _notice(self, text, duration=5000):
        self.status_label.setText(text)
        self.status_timer.start(duration)

    def show_error_message(self, title, message):
        logger.error("%s: %s", title, message)
        self._notice(f"Error · {title}: {message}")

    def show_info_message(self, title, message):
        self._notice(f"{title}: {message}", 3000)

    def show_warning_message(self, title, message):
        logger.warning("%s: %s", title, message)
        self._notice(f"Warning · {title}: {message}")

    def handle_connected(self):
        ip = self.tv_controller.ip_address
        item = self._device_item(ip)
        self.connection_title.setText(item.text() if item is not None else "Android TV")
        self.connection_detail.setText(ip)
        self.connection_state.show()
        self._enable_remote(True)
        self.update_status(f"Connected to {self.connection_title.text()} ({ip})")
        self._refresh_device_list_ui()
        self.tabs.setCurrentWidget(self.remote_scroll)
        if self.pointer_client is None:
            self._connect_trackpad()

    def handle_disconnected(self):
        self._input_event(InputEvent.RESET)
        self._disconnect_trackpad()
        self._enable_remote(False)
        self.update_status("No TV connected")
        self._refresh_device_list_ui()
        self.connection_title.setText("No active connection")
        self.connection_detail.setText("Choose a TV in Devices to get started.")
        self.connection_state.hide()

    def _trackpad_state(self, state):
        self.connection_state.setText(f"Remote connected · Trackpad {state}")
        client = self.pointer_client
        self.forget_button.setEnabled(
            isinstance(client, ShieldMouse) and client.record.is_file()
        )

    def _disconnect_trackpad(self):
        self.trackpad_needs_pairing = False
        self.forget_button.setEnabled(False)
        self._set_pin_visible(False)
        self.trackpad_pin.clear()
        self.trackpad.set_status("Connect to a TV to use the trackpad.")
        self.trackpad_buttons.setEnabled(False)
        self.trackpad_retry.hide()
        if self.pointer_client is not None:
            client = self.pointer_client
            self.pointer_client = None
            self.trackpad.mouseReport.disconnect(client.report)
            task = client.close()
            if task is None or task.done():
                client.deleteLater()
            else:
                task.add_done_callback(lambda _: client.deleteLater())

    def _connect_trackpad(self):
        host = self.tv_controller.ip_address
        if not self.tv_controller.is_connected or not host:
            return
        self._disconnect_trackpad()
        self.trackpad.set_status("Connecting the TV mouse…")
        self._trackpad_state("connecting")
        native = cfg.get("trackpad_backend", "shield") != "adb"
        if native:
            self.pointer_client = ShieldMouse(cfg.KEYS_DIR, self)
            self.pointer_client.pairingNeeded.connect(self._trackpad_needs_pin)
            self.pointer_client.pinRequested.connect(self._show_trackpad_pin)
        else:
            self.pointer_client = AdbMouse(cfg.get("adb_path", "adb"), self)
        self.pointer_client.failed.connect(self._pointer_failed)
        self.pointer_client.ready.connect(self._pointer_ready)
        self.trackpad.mouseReport.connect(self.pointer_client.report)
        if native:
            self.pointer_client.start(host, self.shield_ports.get(host, 8987))
        else:
            self.pointer_client.start(host)

    def _trackpad_needs_pin(self):
        self.trackpad_needs_pairing = True
        self._trackpad_state("needs pairing")
        self.trackpad.set_status(
            "Pair the trackpad with your NVIDIA Shield. No Network debugging needed."
        )
        self.trackpad_retry.setText("Pair trackpad")
        self.trackpad_retry.show()

    def _trackpad_action(self):
        if self.trackpad_needs_pairing:
            self.trackpad_retry.hide()
            self.trackpad.set_status("Requesting a PIN on the Shield…")
            self.pointer_client.port = self.shield_ports.get(
                self.pointer_client.host, 8987
            )
            self.pointer_client.request_pairing()
        else:
            self._connect_trackpad()

    def _show_trackpad_pin(self):
        self._trackpad_state("needs PIN")
        self.trackpad.set_status("Enter the PIN displayed on your Shield.")
        self.trackpad_pin.clear()
        self.trackpad_pin_row.setEnabled(True)
        self._set_pin_visible(True)
        self.trackpad_pin.setFocus()

    def _submit_trackpad_pin(self):
        code = self.trackpad_pin.text().strip()
        if not (code.isascii() and code.isalnum()):
            self.trackpad.set_status("Enter the PIN exactly as shown on the Shield.")
            return
        self.trackpad_pin_row.setEnabled(False)
        self._trackpad_state("verifying PIN")
        self.trackpad_pin.clear()
        self.trackpad.set_status("Verifying the trackpad PIN…")
        self.pointer_client.submit_pin(code)

    def _forget_trackpad(self):
        client = self.pointer_client
        if not isinstance(client, ShieldMouse) or not client.record.exists():
            self.update_status("No saved trackpad pairing for the connected Shield.")
            return
        if (
            QMessageBox.question(
                self,
                "Forget trackpad",
                f"Forget the trackpad pairing for {client.host}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        ):
            client.record.unlink(missing_ok=True)
            self._connect_trackpad()

    def _pointer_ready(self):
        self._trackpad_state("ready")
        self.trackpad_needs_pairing = False
        self._set_pin_visible(False)
        self.trackpad_retry.hide()
        self.trackpad.set_status()
        self.trackpad_buttons.setEnabled(True)
        logger.info("Trackpad ready on %s", self.tv_controller.ip_address)

    def _pointer_failed(self, message):
        self._trackpad_state("unavailable")
        self.trackpad_needs_pairing = False
        self._set_pin_visible(False)
        self.trackpad_pin.clear()
        self.trackpad_retry.setText("Retry trackpad")
        self.trackpad.set_status(f"Trackpad unavailable\n{message}")
        self.trackpad_buttons.setEnabled(False)
        self.trackpad_retry.show()
        logger.warning("Trackpad unavailable: %s", message)

    def _refresh_device_list_ui(self):
        for index in range(self.device_list_widget.count()):
            self._update_device_status(self.device_list_widget.item(index))

    def handle_error(self, msg):
        self.update_status(f"Error: {msg}")

    # -- Pairing Logic --
    @qasync.asyncSlot()
    async def reset_pairing_keys(self):
        if (
            QMessageBox.question(
                self,
                "Clear remote pairings?",
                "Disconnect and clear remote pairings for all TVs? Shield trackpad pairings are kept.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        success = await self.tv_controller.reset_keys()
        if success:
            self.handle_disconnected()
            self.show_info_message(
                "Success", "Pairing keys reset. You can now try pairing again."
            )
        else:
            self.show_error_message("Error", "Failed to reset pairing keys.")

    @qasync.asyncSlot()
    async def repair_selected_device(self):
        item = self.device_list_widget.currentItem()
        if not item:
            return
        ip = item.data(Qt.ItemDataRole.UserRole)
        # 1. Connect in pairing mode (must establish protocol session first)
        await self._perform_connect(ip, wait_for_ready=False)
        # 2. Start pairing flow
        await self.start_pairing_flow()

    @qasync.asyncSlot()
    async def start_pairing_flow(self):
        if not self.tv_controller.client:
            self.show_warning_message(
                "Not Connected", "Please connect to a device first."
            )
            return

        try:
            self.update_status("Starting pairing on TV...")
            await self.tv_controller.start_pairing()

            # Prompt for code via dialog
            code, ok = QInputDialog.getText(
                self, "Pairing", "Enter the 6-character code shown on your TV:"
            )
            if ok and code:
                await self.finish_pairing_flow(code)
        except Exception as e:
            self.show_error_message("Pairing Error", str(e))

    async def finish_pairing_flow(self, code):
        code = code.strip()
        if not code:
            return

        try:
            self.update_status("Verifying pairing code...")
            await self.tv_controller.finish_pairing(code)
            self.update_status("Pairing successful! Re-connecting control channel...")

            # Immediately re-connect to establish functional control channel
            ip = self.tv_controller.ip_address
            if ip:
                await self._perform_connect(ip)
                # handle_connected will be called automatically on success
        except Exception as e:
            self.update_status(f"Pairing failed: {e}")
            self.show_error_message("Pairing Error", str(e))

    def update_status(self, msg):
        self.last_status = msg
        self.status_timer.stop()
        self.status_label.setText(msg)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind != QEvent.Type.KeyPress:
            notification = self._input_notifications.get((watched, kind))
            if notification is InputEvent.EDITOR_BLUR and event.reason() in (
                Qt.FocusReason.ActiveWindowFocusReason,
                Qt.FocusReason.PopupFocusReason,
            ):
                return super().eventFilter(watched, event)
            if notification is not None:
                self._input_event(notification)
            return super().eventFilter(watched, event)
        if (
            self.tabs.currentWidget() is not self.remote_scroll
            or self.trackpad_pin_row.isVisible()
            or isinstance(watched, QLineEdit)
            or isinstance(self.focusWidget(), QLineEdit)
            or QApplication.activeModalWidget()
            or QApplication.activePopupWidget()
        ):
            return super().eventFilter(watched, event)
        mode = self.input_session.state.mode
        action = self.keymap.action(event, mode)
        if not action or (action != "help" and not self.txt_input.isEnabled()):
            return super().eventFilter(watched, event)
        direction = action.removeprefix("fast_")
        fast = direction != action
        if event.isAutoRepeat() and action in (
            "help",
            "pointer",
            "type",
            "escape",
            "back",
            "home",
            "bookmark",
            "fullscreen",
            "search",
            "click",
            "dpad_center",
            "enter",
            "volume_mute",
            "media_play_pause",
        ):
            return True
        if action == "help":
            self.shortcuts_toggle.toggle()
        elif action == "pointer":
            if self.trackpad.isEnabled():
                self._input_event(InputEvent.POINTER)
            else:
                self._notice("Pointer unavailable. Check the Trackpad card.")
        elif action == "type":
            self._input_event(InputEvent.TYPE)
        elif action == "escape":
            self._input_event(InputEvent.ESCAPE)
        elif action == "click":
            self.trackpad.click_button(Qt.MouseButton.LeftButton)
        elif action in ("scroll_up", "scroll_down"):
            self.trackpad.scroll_wheel(1 if action == "scroll_up" else -1)
        elif direction in DIRECTIONS:
            key, horizontal, vertical = DIRECTIONS[direction]
            if self.trackpad.pointer_active:
                self.trackpad.move_by_key(horizontal, vertical, fast)
            else:
                self.tv_controller.send_key(key)
        else:
            self.tv_controller.send_key(action.upper())
        event.accept()
        return True


async def _shutdown(window):
    """Drain the application's dedicated event loop while its Qt objects are alive."""
    window.startup_timer.stop()
    window.discovery.stop_discovery()
    window._disconnect_trackpad()
    pending = asyncio.all_tasks() - {asyncio.current_task()}
    for task in pending:
        if not task.cancelling():
            task.cancel()
    if pending:
        for result in await asyncio.gather(*pending, return_exceptions=True):
            if isinstance(result, Exception):
                logger.error("Background task failed during shutdown", exc_info=result)
    await window.tv_controller.disconnect()


def main():
    app = create_application()

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    try:
        with loop:
            window = AndroidTVRemoteApp()
            window.show()
            try:
                loop.run_forever()
            finally:
                loop.run_until_complete(_shutdown(window))
    finally:
        asyncio.set_event_loop(None)
