"""The colours of FLUX, as a Qt style sheet."""

STYLE = """
QWidget { background: #161514; color: #cac8c5; font-size: 12px; }
QLineEdit, QComboBox, QSpinBox, QTreeWidget {
    background: #1d1c1b; border: 1px solid #3a3836; border-radius: 4px; padding: 4px;
}
QComboBox QAbstractItemView { background: #242321; selection-background-color: #3a3836; }
QTreeWidget::item { padding: 4px 0; }
QTreeWidget::item:selected { background: #3a3836; color: #ffffff; }
QHeaderView::section { background: #161514; color: #a3a09c; border: none; padding: 4px; }
QTabWidget::pane { border: 1px solid #2c2b29; border-radius: 4px; }
QTabBar::tab { padding: 6px 14px; color: #a3a09c; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #cac8c5; border-bottom: 2px solid #c07a52; }
QGroupBox { border: 1px solid #2c2b29; border-radius: 4px; margin-top: 14px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #a3a09c; }
QPushButton#main { background: #c07a52; color: #161514; border-radius: 4px; padding: 8px; font-weight: bold; }
QPushButton#main:disabled { background: #3a3836; color: #a3a09c; }
QLabel#message { color: #a3a09c; }
"""
