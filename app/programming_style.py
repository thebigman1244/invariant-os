"""Consistent native Qt controls for Invariant programming windows."""
from PySide6.QtGui import QColor, QPalette


def apply_programming_style(application):
    application.setStyle('Fusion')
    palette = QPalette()
    colors = {
        'Window': '#161a24', 'WindowText': '#dce3ef',
        'Base': '#0f141b', 'AlternateBase': '#1c2530', 'Text': '#dce3ef',
        'Button': '#243441', 'ButtonText': '#dce3ef',
        'ToolTipBase': '#263746', 'ToolTipText': '#eef3f8',
        'BrightText': '#ffffff', 'Highlight': '#345686', 'HighlightedText': '#ffffff',
        'Link': '#8fb5ff', 'LinkVisited': '#c4a2ed', 'PlaceholderText': '#9daabc',
        'Light': '#526174', 'Midlight': '#344454', 'Mid': '#293645',
        'Dark': '#10151e', 'Shadow': '#080c12',
    }
    for name, color in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, name), QColor(color))
    for name in ('WindowText', 'Text', 'ButtonText', 'PlaceholderText'):
        palette.setColor(QPalette.ColorGroup.Disabled,
                         getattr(QPalette.ColorRole, name), QColor('#8592a4'))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, QColor('#2a3543'))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText, QColor('#adb8c6'))
    application.setPalette(palette)
