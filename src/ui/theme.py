# Copyright (c) 2026 Ragu Manjegowda (@ragu-manjegowda).
# Licensed under the MIT License.

import os
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QLineEdit


def _solarized_override(app):
    filename = QUrl(app.styleSheet()).fileName()
    for variant in ("dark", "light"):
        if filename == f"solarized-{variant}.qss":
            return variant
    requested = os.environ.get("QT_SOLARIZED_THEME")
    if requested in ("dark", "light"):
        return requested
    return None


def follow_solarized_variant(app, apply_variant):
    override = _solarized_override(app)
    if override:
        apply_variant(override)
        return

    hints = app.styleHints()
    variants = {Qt.ColorScheme.Dark: "dark", Qt.ColorScheme.Light: "light"}
    current = variants.get(hints.colorScheme())
    if current is None:
        window = app.palette().color(QPalette.ColorRole.Window)
        current = "dark" if window.lightness() < 128 else "light"
    apply_variant(current)

    def on_scheme_changed(scheme):
        nonlocal current
        variant = variants.get(scheme)
        if variant is not None and variant != current:
            current = variant
            apply_variant(variant)

    hints.colorSchemeChanged.connect(
        on_scheme_changed, Qt.ConnectionType.QueuedConnection
    )


def solarized_stylesheet(variant):
    filename = f"solarized-{variant}.qss"
    directory = Path(os.environ.get("QT_SOLARIZED_DIR") or "/usr/share/qt-solarized")
    try:
        return (directory / filename).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        bundled = Path(__file__).with_name("themes") / filename
        return bundled.read_text(encoding="utf-8")


def surface_palette(stylesheet, variant):
    """Let Qt resolve the QSS colors for our layered and custom-painted widgets."""
    sample = QLineEdit()
    sample.setStyleSheet(stylesheet)
    sample.ensurePolished()
    palette = sample.palette()
    roles = QPalette.ColorRole
    palette.setColor(roles.Button, palette.color(roles.AlternateBase))
    dark = variant == "dark"
    palette.setColor(roles.Mid, QColor("#586e75" if dark else "#93a1a1"))
    palette.setColor(roles.PlaceholderText, QColor("#93a1a1" if dark else "#526970"))
    return palette
