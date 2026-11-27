# Copyright (c) 2025 Rex Ackermann. All rights reserved.
# Licensed under the MIT License.
import os
import sys
import time
import asyncio
import logging
from pathlib import Path
from typing import Optional
import qasync
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QListWidget,
    QMessageBox,
    QInputDialog,
    QLineEdit,
    QGroupBox,
    QTabWidget,
    QStatusBar,
    QScrollArea,
    QFrame,
    QGridLayout,
    QSizePolicy,
)
from PyQt6.QtCore import Qt, QTimer, pyqtSlot, pyqtSignal, QPoint, QSize
from PyQt6.QtGui import QIcon, QFont, QKeyEvent, QBrush, QColor, QPalette, QCursor

from config import cfg
from android_tv_controller import AndroidTVController
from device_discovery import DeviceDiscovery
from adb_mouse import AdbMouse
from shield_mouse import ShieldMouse
from touchpad_widget import TrackpadWidget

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

        self.setWindowTitle("Android TV Remote (Linux)")
        screen = QApplication.screenAt(QCursor.pos()) or self.screen()
        available = screen.availableGeometry().size()
        self.setMinimumSize(QSize(540, 440).boundedTo(available))
        self.resize(available.width() // 3, available.height() * 3 // 4)

        # Controllers
        self.tv_controller = AndroidTVController()
        self.pointer_client = None
        self.shield_ports = {}
        self.discovery = DeviceDiscovery(self.on_device_found, self.on_device_lost)

        # Connect Signals
        self.device_found_sig.connect(self._add_device_sub)
        self.device_lost_sig.connect(self._remove_device_sub)

        # Keyboard State
        self._last_text = ""
        self._ignore_sync = False

        # UI Setup
        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.main_layout = QVBoxLayout(self.central_widget)

        self.setup_ui()
        self.setup_callbacks()

        # Start Discovery
        self.discovery.start_discovery()

        # Auto-connect to last device
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        
        # Use singleShot to ensure UI is ready before auto-connect
        QTimer.singleShot(100, self.auto_connect_startup)

    def auto_connect_startup(self):
        last_ip = cfg.get("last_connected_device_ip")
        if last_ip:
            self.update_status(f"Auto-connecting to {last_ip}...")
            asyncio.create_task(self._perform_connect(last_ip))
        else:
            self.update_status("Scanning for devices...")

    def setup_ui(self):
        # Tabs: Remote | Devices | Settings
        self.tabs = QTabWidget()
        self.main_layout.addWidget(self.tabs)
        
        # -- DEVICES TAB --
        self.devices_tab = QWidget()
        dev_layout = QVBoxLayout(self.devices_tab)
        
        self.device_list_widget = QListWidget()
        self.device_list_widget.itemDoubleClicked.connect(self.connect_to_selected_device)
        
        dev_list_header = QHBoxLayout()
        dev_list_header.addWidget(QLabel("Available Devices:"))
        btn_refresh = QPushButton("Refresh")
        btn_refresh.setFixedWidth(80)
        btn_refresh.clicked.connect(self.refresh_discovery)
        dev_list_header.addWidget(btn_refresh)
        
        dev_layout.addLayout(dev_list_header)
        dev_layout.addWidget(self.device_list_widget)
        
        btn_layout = QHBoxLayout()
        btn_connect_manual = QPushButton("Connect via IP")
        btn_connect_manual.clicked.connect(self.manual_connect_dialog)
        btn_layout.addWidget(btn_connect_manual)

        btn_repair = QPushButton("Force Re-pair")
        btn_repair.clicked.connect(self.repair_selected_device)
        btn_layout.addWidget(btn_repair)
        dev_layout.addLayout(btn_layout)

        # Simplified Pairing Input (Hidden by default, used via dialog)
        self.txt_pairing_code = QLineEdit()
        self.txt_pairing_code.hide() 
        
        self.tabs.addTab(self.devices_tab, "Devices")
        
        self.remote_scroll = QScrollArea()
        self.remote_scroll.setWidgetResizable(True)
        self.remote_scroll.setFrameShape(QFrame.Shape.NoFrame)
        
        self.remote_tab = QWidget()
        self.remote_tab.setObjectName("remote_tab")
        
        remote_layout = QVBoxLayout(self.remote_tab)
        remote_layout.setContentsMargins(10, 10, 10, 10)
        remote_layout.setSpacing(15)
        
        nav_group = QGroupBox("Navigation")
        nav_layout = QHBoxLayout(nav_group)
        nav_layout.setSpacing(16)
        dpad_grid = QGridLayout()
        dpad_grid.setSpacing(10)
        for index in range(3):
            dpad_grid.setColumnStretch(index, 1)
            dpad_grid.setRowStretch(index, 1)
        
        btn_up = LongPressButton("▲")
        btn_down = LongPressButton("▼")
        btn_left = LongPressButton("◀")
        btn_right = LongPressButton("▶")
        btn_center = LongPressButton("OK")
        btn_center.setObjectName("btn_center")
        btn_center.setProperty("class", "accent")
        
        # Connect Long Press for OK (usually Menu or Context)
        btn_center.longPressed.connect(lambda: self.tv_controller.send_key("CENTER", "START_LONG"))
        btn_center.released.connect(lambda: self.tv_controller.send_key("CENTER", "END_LONG") if btn_center._long_press_triggered else None)

        
        for btn in [btn_up, btn_down, btn_left, btn_right, btn_center]:
            btn.setFont(QFont("Inter", 16, QFont.Weight.Bold))
            btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            btn.setMinimumSize(btn.fontMetrics().height() * 2, btn.fontMetrics().height() * 2)
            
        dpad_grid.addWidget(btn_up, 0, 1)
        dpad_grid.addWidget(btn_left, 1, 0)
        dpad_grid.addWidget(btn_center, 1, 1)
        dpad_grid.addWidget(btn_right, 1, 2)
        dpad_grid.addWidget(btn_down, 2, 1)
        
        # Connect buttons
        btn_up.clicked.connect(lambda: self.tv_controller.send_key("DPAD_UP"))
        btn_down.clicked.connect(lambda: self.tv_controller.send_key("DPAD_DOWN"))
        btn_left.clicked.connect(lambda: self.tv_controller.send_key("DPAD_LEFT"))
        btn_right.clicked.connect(lambda: self.tv_controller.send_key("DPAD_RIGHT"))
        btn_center.clicked.connect(lambda: self.tv_controller.send_key("DPAD_CENTER"))

        # Function Buttons
        btn_back = LongPressButton("Back")
        btn_home = LongPressButton("Home")
        btn_menu = QPushButton("Menu")  # Often 'SETTINGS' or 'MENU'
        
        btn_back.clicked.connect(lambda: self.tv_controller.send_key("BACK"))
        btn_home.clicked.connect(lambda: self.tv_controller.send_key("HOME"))
        btn_menu.clicked.connect(lambda: self.tv_controller.send_key("SETTINGS"))

        # Connect Long Press for Back/Home
        btn_back.longPressed.connect(lambda: self.tv_controller.send_key("BACK", "START_LONG"))
        btn_back.released.connect(lambda: self.tv_controller.send_key("BACK", "END_LONG") if btn_back._long_press_triggered else None)
        btn_home.longPressed.connect(lambda: self.tv_controller.send_key("HOME", "START_LONG"))
        btn_home.released.connect(lambda: self.tv_controller.send_key("HOME", "END_LONG") if btn_home._long_press_triggered else None)

        for column, button in enumerate((btn_back, btn_home, btn_menu)):
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(button.text()) + button.fontMetrics().height())
            dpad_grid.addWidget(button, 3, column)
        nav_layout.addLayout(dpad_grid, 5)
        nav_layout.addLayout(self._build_trackpad_layout(), 6)
        remote_layout.addWidget(nav_group, 1)
        controls_layout = QVBoxLayout()
        remote_layout.addLayout(controls_layout, 2)
        
        # Power & Channel
        pc_layout = QHBoxLayout()
        btn_power = QPushButton("POWER")
        btn_power.setObjectName("btn_power") 
        btn_chup = QPushButton("CH +")
        btn_chdown = QPushButton("CH -")
        
        btn_power.clicked.connect(lambda: self.tv_controller.send_key("POWER"))
        btn_chup.clicked.connect(lambda: self.tv_controller.send_key("PAGE_UP"))   # Often CH+
        btn_chdown.clicked.connect(lambda: self.tv_controller.send_key("PAGE_DOWN")) # Often CH-
        
        pc_layout.addWidget(btn_power)
        pc_layout.addWidget(btn_chup)
        pc_layout.addWidget(btn_chdown)
        controls_layout.addLayout(pc_layout)
        
        # Volume
        vol_layout = QHBoxLayout()
        btn_voldown = QPushButton("Vol -")
        btn_mute = QPushButton("Mute")
        btn_volup = QPushButton("Vol +")
        
        btn_voldown.clicked.connect(lambda: self.tv_controller.send_key("VOLUME_DOWN"))
        btn_mute.clicked.connect(lambda: self.tv_controller.send_key("VOLUME_MUTE"))
        btn_volup.clicked.connect(lambda: self.tv_controller.send_key("VOLUME_UP"))
        
        vol_layout.addWidget(btn_voldown)
        vol_layout.addWidget(btn_mute)
        vol_layout.addWidget(btn_volup)
        controls_layout.addWidget(QLabel("Volume"))
        controls_layout.addLayout(vol_layout)
        
        # Media Controls
        media_group = QGroupBox("Media")
        media_layout = QVBoxLayout(media_group)
        
        row_media1 = QHBoxLayout()
        btn_prev = QPushButton("⏮")
        btn_rew = QPushButton(" << ")
        btn_play = QPushButton("▶")
        btn_pause = QPushButton("Ⅱ")
        btn_ff = QPushButton(" >> ")
        btn_next = QPushButton("⏭")
        
        for btn in [btn_prev, btn_rew, btn_play, btn_pause, btn_ff, btn_next]:
            btn.setFixedSize(50, 45) # Slightly larger for better touch/click targets
            btn.setFont(QFont("Inter", 12, QFont.Weight.Bold))
            
        btn_prev.clicked.connect(lambda: self.tv_controller.send_key("MEDIA_PREVIOUS"))
        btn_rew.clicked.connect(lambda: self.tv_controller.send_key("MEDIA_REWIND"))
        btn_play.clicked.connect(lambda: self.tv_controller.send_key("MEDIA_PLAY"))
        btn_pause.clicked.connect(lambda: self.tv_controller.send_key("MEDIA_PAUSE"))
        btn_ff.clicked.connect(lambda: self.tv_controller.send_key("MEDIA_FAST_FORWARD"))
        btn_next.clicked.connect(lambda: self.tv_controller.send_key("MEDIA_NEXT"))
        
        row_media1.addWidget(btn_prev)
        row_media1.addWidget(btn_rew)
        row_media1.addWidget(btn_play)
        row_media1.addWidget(btn_pause)
        row_media1.addWidget(btn_ff)
        row_media1.addWidget(btn_next)
        
        row_media2 = QHBoxLayout()
        btn_stop = QPushButton("⏹ STOP")
        btn_stop.setFixedHeight(45)
        btn_stop.setFont(QFont("Inter", 11, QFont.Weight.DemiBold))
        btn_stop.clicked.connect(lambda: self.tv_controller.send_key("MEDIA_STOP"))
        row_media2.addWidget(btn_stop)
        
        media_layout.addLayout(row_media1)
        media_layout.addLayout(row_media2)
        controls_layout.addWidget(media_group)
        
        feat_group = QGroupBox("Keyboard Input")
        feat_layout = QVBoxLayout(feat_group)
        feat_layout.setContentsMargins(15, 20, 15, 15)
        
        # Checkbox removed as it's now focus-aware by default
        
        input_sub = QHBoxLayout()
        self.txt_input = QLineEdit()
        self.txt_input.setPlaceholderText("Type real-time to TV...")
        self.txt_input.textChanged.connect(self.on_realtime_text)
        self._last_text = "" # For tracking deltas
        self._ignore_sync = False # To prevent feedback loops
        
        # UI Polish: buttons removed as requested
        input_sub.addWidget(self.txt_input)
        feat_layout.addLayout(input_sub)
        
        # FIX: ADD THE GROUP TO THE LAYOUT (WAS MISSING)
        controls_layout.addWidget(feat_group)
        controls_layout.addSpacing(10)

        
        controls_layout.addStretch()
        self.remote_scroll.setWidget(self.remote_tab)
        self.tabs.addTab(self.remote_scroll, "Remote")

        
        # -- SETTINGS TAB --
        self.settings_tab = QWidget()
        sets_layout = QVBoxLayout(self.settings_tab)
        sets_layout.setContentsMargins(20, 20, 20, 20)
        sets_layout.setSpacing(20)
        
        # Connection Status / Info
        info_group = QGroupBox("Active Connection")
        info_layout = QVBoxLayout(info_group)
        self.lbl_conn_info = QLabel("No device connected")
        info_layout.addWidget(self.lbl_conn_info)
        sets_layout.addWidget(info_group)
        
        
        # Troubleshooting
        debug_group = QGroupBox("Troubleshooting")
        debug_layout = QVBoxLayout(debug_group)
        btn_reset_keys = QPushButton("Clear Android TV Remote pairings")
        btn_reset_keys.setObjectName("btn_danger")
        btn_reset_keys.clicked.connect(self.reset_pairing_keys)
        debug_layout.addWidget(btn_reset_keys)
        forget_trackpad = QPushButton("Forget this Shield's trackpad pairing")
        forget_trackpad.clicked.connect(self._forget_trackpad)
        debug_layout.addWidget(forget_trackpad)
        debug_layout.addWidget(QLabel("<small><i>Resets certificates and forces new pairing.</i></small>"))
        sets_layout.addWidget(debug_group)
        
        sets_layout.addStretch()
        self.tabs.addTab(self.settings_tab, "Settings")

    def _build_trackpad_layout(self):
        trackpad_layout = QVBoxLayout()
        trackpad_layout.addWidget(QLabel("Trackpad"))
        self.trackpad = TrackpadWidget()
        trackpad_layout.addWidget(self.trackpad, 1)
        self.trackpad_buttons = QWidget()
        button_row = QHBoxLayout(self.trackpad_buttons)
        button_row.setContentsMargins(0, 0, 0, 0)
        for label, button in (("Left click", Qt.MouseButton.LeftButton),
                              ("Right click", Qt.MouseButton.RightButton)):
            control = QPushButton(label)
            control.clicked.connect(
                lambda checked=False, button=button: self.trackpad.click_button(button)
            )
            button_row.addWidget(control)
        self.trackpad_buttons.setEnabled(False)
        trackpad_layout.addWidget(self.trackpad_buttons)
        self.trackpad_retry = QPushButton("Retry trackpad")
        self.trackpad_retry.clicked.connect(self._trackpad_action)
        self.trackpad_retry.hide()
        trackpad_layout.addWidget(self.trackpad_retry)
        self.trackpad_pin_row = QWidget()
        pin_layout = QHBoxLayout(self.trackpad_pin_row)
        pin_layout.setContentsMargins(0, 0, 0, 0)
        self.trackpad_pin = QLineEdit()
        self.trackpad_pin.setPlaceholderText("PIN shown on the Shield")
        self.trackpad_pin.setAccessibleName("Shield trackpad PIN")
        self.trackpad_pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.trackpad_pin.setMaxLength(16)
        pin_layout.addWidget(self.trackpad_pin)
        submit_pin = QPushButton("Pair")
        submit_pin.clicked.connect(self._submit_trackpad_pin)
        self.trackpad_pin.returnPressed.connect(self._submit_trackpad_pin)
        pin_layout.addWidget(submit_pin)
        self.trackpad_pin_row.hide()
        trackpad_layout.addWidget(self.trackpad_pin_row)
        compatibility_note = QLabel("Trackpad verified only on NVIDIA Shield TV with PIN pairing. Other TVs are untested.")
        compatibility_note.setWordWrap(True)
        trackpad_layout.addWidget(compatibility_note)
        return trackpad_layout

    def setup_callbacks(self):
        self.tv_controller.on_connect_callback = self.handle_connected
        self.tv_controller.on_disconnect_callback = self.handle_disconnected
        self.tv_controller.on_error_callback = self.handle_error
        self.tv_controller.on_text_updated_callback = self.handle_tv_text_update

    def handle_tv_text_update(self, text):
        """Update app input field when TV text changes."""
        if text == self.txt_input.text():
            return

        self._ignore_sync = True
        self.txt_input.setText(text)
        self._last_text = text
        self._ignore_sync = False
        self.update_status("Text synced from TV")

    # -- Device Discovery Logic --
    def on_device_found(self, device_info):
        self.device_found_sig.emit(device_info)

    def on_device_lost(self, device_info):
        self.device_lost_sig.emit(device_info)

    def _add_device_sub(self, device_info):
        ip = device_info["ip"]
        port = device_info.get("port")
        if device_info.get("service_type") == "_nv_shield_remote._tcp.local.":
            self.shield_ports[ip] = port
        
        # Determine status
        is_connected = self.tv_controller.is_connected and self.tv_controller.ip_address == ip
        is_paired = self.tv_controller.is_paired(ip)
        
        status_text = "Discovered"
        palette = self.device_list_widget.palette()
        color = palette.color(QPalette.ColorRole.PlaceholderText)
        
        if is_connected:
            status_text = "Connected"
            color = palette.color(QPalette.ColorRole.Highlight)
        elif is_paired:
            status_text = "Paired"
            color = palette.color(QPalette.ColorRole.Text)
            
        display_text = f"{device_info['name']} ({ip}) - {status_text}"
        
        # Check if IP already exists by looking through all items
        existing_item = None
        for i in range(self.device_list_widget.count()):
            item = self.device_list_widget.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == ip:
                existing_item = item
                break
        
        if not existing_item:
            from PyQt6.QtWidgets import QListWidgetItem
            item = QListWidgetItem(display_text)
            item.setData(Qt.ItemDataRole.UserRole, ip)
            item.setForeground(QBrush(color))
            self.device_list_widget.addItem(item)
            self.update_status(f"Found: {device_info['name']} ({status_text})")
            logger.info(f"Added device to UI: {display_text}")
        else:
            # Update existing item with better info/status if found
            if port == 6466 or is_connected or is_paired:
                existing_item.setText(display_text)
                existing_item.setForeground(QBrush(color))
                logger.info(f"Updated existing device info: {display_text}")

    def _remove_device_sub(self, device_info):
        display_text = f"({device_info['ip']})"
        items = self.device_list_widget.findItems(display_text, Qt.MatchFlag.MatchContains)
        for item in items:
            self.device_list_widget.takeItem(self.device_list_widget.row(item))

    def refresh_discovery(self):
        self.update_status("Refreshing discovery...")
        self.device_list_widget.clear()
        self.discovery.stop_discovery()
        self.discovery = DeviceDiscovery(self.on_device_found, self.on_device_lost)
        self.discovery.start_discovery()

    def on_device_lost(self, device_info):
        pass # Remove if needed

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

    def show_error_message(self, title, message):
        """Show error message in status bar (non-blocking)."""
        logger.error(f"{title}: {message}")
        self.status_bar.setStyleSheet("background: palette(highlight); color: palette(highlighted-text);")
        self.status_bar.showMessage(f"❌ {title}: {message}", 5000)
        QTimer.singleShot(5000, lambda: self.status_bar.setStyleSheet(""))

    def show_info_message(self, title, message):
        """Show info message in status bar."""
        self.status_bar.showMessage(f"ℹ️ {title}: {message}", 3000)

    def show_warning_message(self, title, message):
        """Show warning message in status bar."""
        logger.warning(f"{title}: {message}")
        self.status_bar.setStyleSheet("background: palette(highlight); color: palette(highlighted-text);")
        self.status_bar.showMessage(f"⚠️ {title}: {message}", 5000)
        QTimer.singleShot(5000, lambda: self.status_bar.setStyleSheet(""))

    def handle_connected(self):
        # Update Settings connection info
        ip = self.tv_controller.ip_address
        self.lbl_conn_info.setText(f"Connected to: {ip}")
        self.lbl_conn_info.setStyleSheet("font-weight: bold;")
        
        self.update_status(f"Connected to {ip}")
        self._refresh_device_list_ui()
        
        # Switch to Remote tab automatically on success
        self.tabs.setCurrentIndex(1)
        if self.pointer_client is None:
            self._connect_trackpad()

    def handle_disconnected(self):
        self._disconnect_trackpad()
        self.update_status("Disconnected")
        self._refresh_device_list_ui()
        self.lbl_conn_info.setText("No device connected")
        self.lbl_conn_info.setStyleSheet("")

    def _disconnect_trackpad(self):
        self.trackpad_needs_pairing = False
        self.trackpad_pin_row.hide()
        self.trackpad_pin.clear()
        self.trackpad.set_status("Connect to a TV to use the trackpad.")
        self.trackpad_buttons.setEnabled(False)
        self.trackpad_retry.hide()
        if self.pointer_client is not None:
            self.trackpad.mouseReport.disconnect(self.pointer_client.report)
            self.pointer_client.close()
            self.pointer_client.deleteLater()
            self.pointer_client = None

    def _connect_trackpad(self):
        host = self.tv_controller.ip_address
        if not self.tv_controller.is_connected or not host:
            return
        self._disconnect_trackpad()
        self.trackpad.set_status("Connecting the TV mouse…")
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
        self.trackpad.set_status("Enter the PIN displayed on your Shield.")
        self.trackpad_pin.clear()
        self.trackpad_pin_row.setEnabled(True)
        self.trackpad_pin_row.show()
        self.trackpad_pin.setFocus()

    def _submit_trackpad_pin(self):
        code = self.trackpad_pin.text().strip()
        if not (code.isascii() and code.isalnum()):
            self.trackpad.set_status("Enter the PIN exactly as shown on the Shield.")
            return
        self.trackpad_pin_row.setEnabled(False)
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
        self.trackpad_needs_pairing = False
        self.trackpad_pin_row.hide()
        self.trackpad_retry.hide()
        self.trackpad.set_status()
        self.trackpad_buttons.setEnabled(True)
        logger.info("Trackpad ready on %s", self.tv_controller.ip_address)

    def _pointer_failed(self, message):
        self.trackpad_needs_pairing = False
        self.trackpad_pin_row.hide()
        self.trackpad_pin.clear()
        self.trackpad_retry.setText("Retry trackpad")
        self.trackpad.set_status(f"Trackpad unavailable\n{message}")
        self.trackpad_buttons.setEnabled(False)
        self.trackpad_retry.show()
        logger.warning("Trackpad unavailable: %s", message)

    def _refresh_device_list_ui(self):
        """Update existing list items with latest status colors."""
        palette = self.device_list_widget.palette()
        for i in range(self.device_list_widget.count()):
            item = self.device_list_widget.item(i)
            ip = item.data(Qt.ItemDataRole.UserRole)
            if not ip: continue
            
            is_connected = self.tv_controller.is_connected and self.tv_controller.ip_address == ip
            is_paired = self.tv_controller.is_paired(ip)
            
            # Clean name (strip previous status)
            name = item.text().split(' (')[0]
            
            status_text = "Discovered"
            color = palette.color(QPalette.ColorRole.PlaceholderText)
            if is_connected:
                status_text = "Connected"
                color = palette.color(QPalette.ColorRole.Highlight)
            elif is_paired:
                status_text = "Paired"
                color = palette.color(QPalette.ColorRole.Text)
                
            item.setText(f"{name} ({ip}) - {status_text}")
            item.setForeground(QBrush(color))

    def handle_error(self, msg):
        self.update_status(f"Error: {msg}")

    # -- Pairing Logic --
    @qasync.asyncSlot()
    async def reset_pairing_keys(self):
        # Using custom message box for consistency
        self.show_warning_message("Reset Pairs", "Are you sure you want to delete all pairings? You will need to re-pair with all devices.")
        # For a real app, you'd need a custom async dialog here to confirm.
        # For this example, we'll proceed with reset if the user clicks the button.
        
        success = await self.tv_controller.reset_keys()
        if success:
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
                self.txt_pairing_code.setText(code)
                await self.finish_pairing_flow()
        except Exception as e:
            self.show_error_message("Pairing Error", str(e))

    @qasync.asyncSlot()
    async def finish_pairing_flow(self):
        code = self.txt_pairing_code.text().strip()
        if not code:
            return

        try:
            self.update_status("Verifying pairing code...")
            await self.tv_controller.finish_pairing(code)
            self.update_status("Pairing successful! Re-connecting control channel...")
            self.txt_pairing_code.clear()

            # Immediately re-connect to establish functional control channel
            ip = self.tv_controller.ip_address
            if ip:
                await self._perform_connect(ip)
                # handle_connected will be called automatically on success
        except Exception as e:
            self.update_status(f"Pairing failed: {e}")
            self.show_error_message("Pairing Error", str(e))

    # -- Keyboard --
    def on_realtime_text(self, text):
        if self._ignore_sync:
            return

        if text != self._last_text:
            # We send the full text because our controller now correctly replaces
            # the TV's buffer using (0 -> current_len) indices.
            self.tv_controller.send_text(text)
            self._last_text = text

    def handle_tv_text_update(self, text):
        """Update app input field when TV text changes."""
        if text == self.txt_input.text():
            return

        logger.info(f"Syncing TV text to app: {text}")
        self._ignore_sync = True
        self.txt_input.setText(text)
        self.txt_input.setCursorPosition(len(text))
        self._last_text = text  # Catch up delta
        self._ignore_sync = False

    def clear_realtime_input(self):
        self.txt_input.clear()
        self._last_text = ""

    def send_text_input(self):
        # Deprecated by real-time text, but kept for compatibility
        text = self.txt_input.text()
        if text:
            self.tv_controller.send_text(text)
            self.txt_input.clear()

    def update_status(self, msg):
        self.status_bar.showMessage(msg)

    # -- Keyboard Handling --
    def keyPressEvent(self, event: QKeyEvent):
        if self.trackpad_pin_row.isVisible():
            return super().keyPressEvent(event)
        key = event.key()
        modifiers = event.modifiers()

        # 1. Global Navigation / Media Keys
        key_map = {
            Qt.Key.Key_Up: "DPAD_UP",
            Qt.Key.Key_Down: "DPAD_DOWN",
            Qt.Key.Key_Left: "DPAD_LEFT",
            Qt.Key.Key_Right: "DPAD_RIGHT",
            Qt.Key.Key_Return: "DPAD_CENTER",
            Qt.Key.Key_Enter: "DPAD_CENTER",
            Qt.Key.Key_Escape: "BACK",
            Qt.Key.Key_Home: "HOME",
            Qt.Key.Key_Menu: "SETTINGS",
            Qt.Key.Key_Backspace: "DEL",
            Qt.Key.Key_PageUp: "VOLUME_UP",
            Qt.Key.Key_PageDown: "VOLUME_DOWN",
            Qt.Key.Key_Pause: "MEDIA_PLAY_PAUSE",
            Qt.Key.Key_MediaPlay: "MEDIA_PLAY_PAUSE",
            Qt.Key.Key_MediaStop: "MEDIA_STOP",
            Qt.Key.Key_MediaPrevious: "MEDIA_PREVIOUS",
            Qt.Key.Key_MediaNext: "MEDIA_NEXT",
        }

        # Alt+F4 for Power
        if key == Qt.Key.Key_F4 and modifiers & Qt.KeyboardModifier.AltModifier:
            self.tv_controller.send_key("POWER")
            return

        # Handle global keys
        if key in key_map:
            if self.txt_input.hasFocus():
                # When focused, Return/Enter should always submit
                if key in [Qt.Key.Key_Return, Qt.Key.Key_Enter]:
                    self.tv_controller.send_key("DPAD_CENTER")
                    event.accept()
                    return
            else:
                self.tv_controller.send_key(key_map[key])
                return

        # 2. Direct Text Input (when not focused)
        if not self.txt_input.hasFocus():
            char = event.text()
            if char and char.isprintable():
                self.tv_controller.send_text(char)
                return

        super().keyPressEvent(event)

    def closeEvent(self, event):
        self._disconnect_trackpad()
        self.discovery.stop_discovery()
        asyncio.create_task(self.tv_controller.disconnect())
        event.accept()

def apply_solarized_surface_palette(app):
    if sys.version_info < (3, 11):
        return
    import tomllib

    roles = QPalette.ColorRole
    dark = app.palette().color(roles.Window).lightness() < 128
    variant = "dark" if dark else "light"
    config_dir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    theme_path = config_dir / "alacritty" / "themes" / f"solarized_{variant}.toml"
    try:
        with theme_path.open("rb") as theme_file:
            colors = tomllib.load(theme_file)["colors"]
        background = QColor(colors["primary"]["background"])
        card = QColor(colors["normal"]["black" if dark else "white"])
        text = QColor(colors["bright"]["white" if dark else "black"])
        outline = QColor(colors["bright"]["cyan" if dark else "green"])
    except (OSError, ValueError, KeyError, TypeError):
        return
    if not all(color.isValid() for color in (background, card, text, outline)):
        return

    palette = app.palette()
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, roles.Window, background)
        palette.setColor(group, roles.Button, card)
        palette.setColor(group, roles.ButtonText, text)
        palette.setColor(group, roles.Mid, outline)
    app.setPalette(palette)


def create_application():
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_QPA_PLATFORMTHEME", "gtk3")
    app = QApplication(sys.argv)
    if sys.platform.startswith("linux"):
        apply_solarized_surface_palette(app)
    
    app.setStyleSheet("""
        QMainWindow, QWidget#devices_tab, QWidget#settings_tab {
            background-color: palette(window);
            color: palette(window-text);
            font-family: 'Inter', 'Segoe UI', Arial, sans-serif;
            font-size: 14px;
        }
        
        /* ScrollArea Styling */
        QScrollArea { border: none; background: transparent; }
        QScrollBar:vertical {
            border: none;
            background: palette(window);
            width: 8px;
            margin: 0px;
        }
        QScrollBar::handle:vertical {
            background: palette(mid);
            min-height: 20px;
            border-radius: 4px;
        }
        QScrollBar::handle:vertical:hover { background: palette(highlight); }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        
        QTabWidget::pane { 
            border: none;
            background: palette(window);
            border-top: 1px solid palette(mid);
        }
        
        QTabBar::tab {
            background: palette(button);
            color: palette(button-text);
            padding: 10px 20px;
            border: 1px solid palette(mid);
            border-bottom: none;
            border-top-left-radius: 8px;
            border-top-right-radius: 8px;
            margin-right: 2px;
            min-width: 80px;
        }
        
        QTabBar::tab:selected {
            background: palette(window);
            color: palette(window-text);
            border-bottom: 2px solid palette(highlight);
        }
        
        QGroupBox {
            background: palette(button);
            border: 1px solid palette(mid);
            border-radius: 12px;
            margin-top: 20px;
            padding-top: 15px;
            font-weight: bold;
            color: palette(window-text);
        }
        
        QGroupBox::title {
            subcontrol-origin: margin;
            subcontrol-position: top center;
            padding: 0 10px;
        }
        
        QPushButton {
            background: palette(button);
            border: 1px solid palette(mid);
            border-radius: 8px;
            padding: 10px;
            color: palette(button-text);
            font-weight: 500;
        }

        QGroupBox QPushButton {
            background: palette(window);
        }
        
        QPushButton:hover, QPushButton:focus {
            border-color: palette(highlight);
        }

        QPushButton:pressed {
            background: palette(highlight);
            border-color: palette(highlight);
            padding-left: 2px;
            padding-top: 2px;
            color: palette(highlighted-text);
        }
        
        QPushButton[class="accent"] {
            border-color: palette(highlight);
            font-weight: bold;
        }
        
        QPushButton[class="accent"]:hover, QPushButton[class="accent"]:focus {
            border-color: palette(button-text);
        }
        
        QPushButton#btn_center {
            border-width: 2px;
        }
        
        QPushButton#btn_power, QPushButton#btn_danger {
            font-weight: bold;
        }
        
        QLineEdit {
            background: palette(window);
            border: 1px solid palette(mid);
            border-radius: 8px;
            padding: 12px;
            color: palette(text);
            font-size: 15px;
            selection-background-color: palette(highlight);
            selection-color: palette(highlighted-text);
        }
        QLineEdit:focus { border-color: palette(highlight); }
        
        QListWidget {
            background: palette(button);
            border: 1px solid palette(mid);
            border-radius: 8px;
            padding: 4px;
            outline: none;
        }
        QListWidget::item { padding: 10px; border-radius: 6px; }
        QListWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }
        
        QStatusBar { background: palette(window); color: palette(window-text); border-top: 1px solid palette(mid); }
    """)
    return app

def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    app = create_application()

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    window = AndroidTVRemoteApp()
    window.show()

    with loop:
        loop.run_forever()


if __name__ == "__main__":
    main()
