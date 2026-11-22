from __future__ import annotations

import platform
import pathlib
import re
from datetime import datetime
from typing import Optional, Callable, List

from PyQt6.QtCore import Qt, QSize, QEvent
from PyQt6.QtGui import QPixmap, QMovie, QColor, QAction
from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QStatusBar,
    QMessageBox,
    QMenu,
    QWidgetAction,
    QCheckBox,
    QSpinBox,
    QSizePolicy,
)

from src.helpers import resource_path, Status
from src.models.events import ClaimType, ClaimsStore

# Import new component classes
from src.views.components.button_box import ButtonBox
from src.views.components.claims_table import ClaimsTable
from src.views.components.menu_builder import MenuBarBuilder
from src.views.dialogs.about_dialog import AboutDialog


def sources_warning() -> None:
    """Display a warning dialog when no valid PGN sources are found."""
    from PyQt6.QtWidgets import QMessageBox
    
    warning_dialog = QMessageBox()
    warning_dialog.setIcon(QMessageBox.Icon.Warning)
    warning_dialog.setWindowTitle("Warning")
    warning_dialog.setText("PGN File(s) Not Found")
    warning_dialog.setInformativeText("Please enter at least one valid PGN source.")
    warning_dialog.exec()

class ChessClaimView(QMainWindow):
    """
    Main application window.

    Displays:
    - claims table (via ClaimsTable component)
    - control buttons (via ButtonBox component)
    - status bar with sources / download / scan status
    """
    ICON_SIZE = 16
    
    __slots__ = [
        "controller",
        "button_box",
        "claims_table_widget",
        "ok_pixmap",
        "error_pixmap",
        "source_label",
        "source_image",
        "range_label",  # NEW: Range filter display
        "range_image",  # NEW: Range tick icon
        "download_label",
        "download_image",
        "scan_label",
        "scan_image",
        "engine_label",
        "engine_image",
        "spinner",
        "status_bar",
        "about_dialog",
        "notification",
        "notifications_enabled_action",
        "scoresheet_action",
        "scoresheet_spin",
        "possible_threefold_action",
        "possible_fiftymove_action",
        "possible_incorrect_result_action",
        "timecontrol_action",
        "timecontrol_spin",
        "low_time_action",
        "low_time_spin",
        "flag_fall_action",
        "sofia_action",
        "sofia_spin",
        "claims_store",
        "clear_resolved_button",
    ]

    def __init__(self, controller) -> None:
        super().__init__()
        self.controller = controller
        
        # Use same ClaimsStore as controller - SINGLE SOURCE OF TRUTH
        self.claims_store = controller.claims_store

        # Basic window setup
        self.resize(720, 275)
        self.setWindowTitle("Akiba")
        self.center()

        # Status icons and labels (shared by status bar components)
        self.ok_pixmap = QPixmap(resource_path("check_icon.png"))
        self.error_pixmap = QPixmap(resource_path("error_icon.png"))

        # Initialize notification system
        if platform.system() == "Darwin":
            from src.notifications.mac import Notification
            self.notification = Notification()
        elif platform.system() == "Windows":
            from windows_toasts import WindowsToaster, ToastImageAndText2, ToastDisplayImage, ToastDuration
            self.notification = WindowsToaster("Akiba")
        else:
            self.notification = None

        # Main widgets - using new components
        self.claims_table_widget = ClaimsTable(controller)
        self.button_box = ButtonBox()
        
        # Alias for backward compatibility with controller
        self.claims_table = self.claims_table_widget

        # Status bar labels and images
        self.source_label = QLabel()
        self.source_image = QLabel()
        self.range_label = QLabel()  # NEW: Range filter display
        self.range_image = QLabel()  # NEW: Range tick icon
        self.download_label = QLabel()
        self.download_image = QLabel()
        self.scan_label = QLabel()
        self.scan_image = QLabel()
        
        # Engine status labels (for mismatched result analysis) - hidden by default
        self.engine_label = QLabel("Engine")
        self.engine_image = QLabel()
        self.engine_label.setVisible(False)
        self.engine_image.setVisible(False)

        # Spinner for scan status
        self.spinner = QMovie(resource_path("spinner.gif"))

        # Clear Resolved button (for status bar)
        self.clear_resolved_button = QPushButton("Clear Resolved")
        self.clear_resolved_button.setObjectName("clearResolved")

        # Status bar
        self.status_bar = QStatusBar()

        # About dialog
        self.about_dialog = AboutDialog()

        # Menu widgets (settings) - kept in main view as they control controller state
        self._setup_menu_widgets()

        # Build the UI
        self._build_ui()
        
        # Connect buttons to controller callbacks
        self.button_box.set_scan_button_callback(self.controller.on_scan_button_clicked)
        self.button_box.set_stop_button_callback(self.controller.on_stop_button_clicked)
        self.button_box.set_board_button_callback(self.controller.on_board_viewer_clicked)
        
        self.create_status_bar()
        self.create_menu()

    def _setup_menu_widgets(self) -> None:
        """Setup menu widgets for settings."""
        
        # Notification system toggle
        self.notifications_enabled_action = QCheckBox("Enable Windows/Mac notifications")
        self.notifications_enabled_action.setChecked(True)
        
        # Scoresheet reminder
        self.scoresheet_action = QCheckBox("Scoresheet change after move")
        self.scoresheet_action.setChecked(False)
        self.scoresheet_spin = QSpinBox()
        self.scoresheet_spin.setRange(1, 200)
        self.scoresheet_spin.setValue(55)
        self.scoresheet_spin.setEnabled(False)

        # Time control reminder
        self.timecontrol_action = QCheckBox("Time control after move")
        self.timecontrol_action.setChecked(False)
        self.timecontrol_spin = QSpinBox()
        self.timecontrol_spin.setRange(1, 200)
        self.timecontrol_spin.setValue(38)
        self.timecontrol_spin.setEnabled(False)

        # Possible Threefold Reminder
        self.possible_threefold_action = QCheckBox("Possible threefold (2 fold)")
        self.possible_threefold_action.setChecked(False)

        # Possible 50-move Reminder
        self.possible_fiftymove_action = QCheckBox("Possible 50-move (45 moves)")
        self.possible_fiftymove_action.setChecked(False)

        # Possible Incorrect Result Reminder
        self.possible_incorrect_result_action = QCheckBox("Possible incorrect result")
        self.possible_incorrect_result_action.setChecked(False)

        # Low Time Reminder
        self.low_time_action = QCheckBox("Low time - if less second than")
        self.low_time_action.setChecked(False)
        self.low_time_spin = QSpinBox()
        self.low_time_spin.setRange(1, 600)
        self.low_time_spin.setValue(120)
        self.low_time_spin.setEnabled(False)

        # Flag Fall Reminder
        self.flag_fall_action = QCheckBox("Flag fall (00:00:00)")
        self.flag_fall_action.setChecked(False)

        # Illegal Move Reminder
        self.illegal_move_action = QCheckBox("First illegal move")
        self.illegal_move_action.setChecked(False)

        # Draw agreement (Sofia rule)
        self.sofia_action = QCheckBox("Draw before move completed (Sofia rule)")
        self.sofia_action.setChecked(False)
        self.sofia_spin = QSpinBox()
        self.sofia_spin.setRange(1, 200)
        self.sofia_spin.setValue(30)
        self.sofia_spin.setEnabled(False)

    def _build_ui(self) -> None:
        """Build the main UI layout."""
        # Main layout - use claims_table_widget.table from component
        container_layout = QVBoxLayout()
        container_layout.setSpacing(0)
        container_layout.addWidget(self.claims_table_widget.table)
        container_layout.addWidget(self.button_box)

        container_widget = QWidget()
        container_widget.setLayout(container_layout)

        self.setCentralWidget(container_widget)
        self.setStatusBar(self.status_bar)
        
        # Adjust window width to fit table properly (from backup: create_claims_table does this)
        self.resize(860, self.height())

    def center(self) -> None:
        """Center the window on the screen."""
        from PyQt6.QtGui import QGuiApplication
        
        # Get primary screen geometry (PyQt6 replacement for QDesktopWidget)
        screen = QGuiApplication.primaryScreen().geometry()
        size = self.geometry()
        self.move(
            int((screen.width() - size.width()) / 2),
            int((screen.height() - size.height()) / 2),
        )

    def set_gui(self) -> None:
        """Initialize all GUI components (wrapper for backward compatibility)."""
        # All initialization is already done in __init__
        pass

    def create_menu(self) -> None:
        """Create the main menu bar using MenuBarBuilder."""
        builder = MenuBarBuilder(self)
        builder.build_menu()

        # Connect signals to update settings in controller
        self.notifications_enabled_action.stateChanged.connect(
            lambda state: (setattr(self.controller, "notifications_enabled", bool(state)), self.controller.save_options())
        )
        
        self.scoresheet_action.stateChanged.connect(self._update_scoresheet_settings)
        self.scoresheet_spin.valueChanged.connect(self._update_scoresheet_settings)
        
        self.timecontrol_action.stateChanged.connect(self._update_timecontrol_settings)
        self.timecontrol_spin.valueChanged.connect(self._update_timecontrol_settings)
        
        self.possible_threefold_action.stateChanged.connect(
            lambda state: (setattr(self.controller, "possible_threefold_enabled", bool(state)), self.controller.save_options())
        )

        self.possible_fiftymove_action.stateChanged.connect(
            lambda state: (setattr(self.controller, "possible_fiftymove_enabled", bool(state)), self.controller.save_options())
        )

        # Possible incorrect result reminder connection
        self.possible_incorrect_result_action.stateChanged.connect(
            lambda state: (setattr(self.controller, "possible_incorrect_result_enabled", bool(state)), self.controller.save_options())
        )

        self.low_time_action.stateChanged.connect(self._update_low_time_settings)
        self.low_time_spin.valueChanged.connect(self._update_low_time_settings)

        self.flag_fall_action.stateChanged.connect(
            lambda state: (setattr(self.controller, "flag_fall_reminder_enabled", bool(state)), self.controller.save_options())
        )

        # Illegal move reminder connection
        self.illegal_move_action.stateChanged.connect(
            lambda state: (setattr(self.controller, "illegal_move_reminder_enabled", bool(state)), self.controller.save_options())
        )

        # Sofia rule reminder connection
        self.sofia_action.stateChanged.connect(self._update_sofia_settings)
        self.sofia_spin.valueChanged.connect(self._update_sofia_settings)

    def _update_scoresheet_settings(self) -> None:
        """Update controller settings from menu widgets."""
        enabled = self.scoresheet_action.isChecked()
        self.scoresheet_spin.setEnabled(enabled)

        self.controller.scoresheet_reminder_enabled = enabled
        self.controller.scoresheet_threshold = self.scoresheet_spin.value()
        
        # Save options to persist settings
        self.controller.save_options()
        
    def _update_timecontrol_settings(self) -> None:
        enabled = self.timecontrol_action.isChecked()
        self.timecontrol_spin.setEnabled(enabled)
        self.controller.timecontrol_reminder_enabled = enabled
        self.controller.timecontrol_threshold = self.timecontrol_spin.value()
        
        # Save options to persist settings
        self.controller.save_options()

    def _update_low_time_settings(self):
        enabled = self.low_time_action.isChecked()
        self.low_time_spin.setEnabled(enabled)
        self.controller.low_time_reminder_enabled = enabled
        self.controller.low_time_threshold_seconds = self.low_time_spin.value()
        
        # Save options to persist settings
        self.controller.save_options()
    
    def _update_sofia_settings(self) -> None:
        """Update controller settings from Sofia rule menu widgets."""
        enabled = self.sofia_action.isChecked()
        self.sofia_spin.setEnabled(enabled)

        self.controller.sofia_rule_enabled = enabled
        self.controller.sofia_rule_threshold = self.sofia_spin.value()
        
        # Save options to persist settings
        self.controller.save_options()

    def create_status_bar(self) -> None:
        """Create and configure the status bar."""
        sources_button = QPushButton("Add Sources")
        sources_button.setObjectName("sources")
        sources_button.clicked.connect(self.controller.on_sources_button_clicked)
        
        # Set fixed width for Add Sources button (based on Clear Resolved text length)
        sources_button.setMinimumWidth(125)

        self.source_image.setObjectName("source-image")
        self.range_image.setObjectName("range-image")
        self.download_image.setObjectName("download-image")
        self.scan_image.setObjectName("scan-image")

        self.spinner.setScaledSize(QSize(self.ICON_SIZE, self.ICON_SIZE))
        self.spinner.start()

        self.status_bar.setSizeGripEnabled(False)
        
        # Create a layout for the entire status bar content
        status_layout = QHBoxLayout()
        status_layout.setContentsMargins(0, 0, 0, 0)
        status_layout.setSpacing(10)
        
        # Add sources button on the far left side (fixed width)
        sources_button.setMinimumWidth(125)
        status_layout.addWidget(sources_button)
        
        # Create center container for Source and Scan labels with spacing from sources
        center_container = QWidget()
        center_layout = QHBoxLayout()
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(10)  # uniform spacing between all elements
        
        # Add widgets with consistent spacing
        center_layout.addWidget(self.source_label)
        center_layout.addWidget(self.source_image)
        
        # NEW: Range filter label and tick icon (hidden by default, shown when filters are active)
        self.range_label.setVisible(False)
        self.range_image.setVisible(False)
        center_layout.addWidget(self.range_label)
        center_layout.addWidget(self.range_image)
        
        center_layout.addWidget(self.download_label)
        center_layout.addWidget(self.download_image)
        center_layout.addWidget(self.scan_label)
        center_layout.addWidget(self.scan_image)
        center_layout.addWidget(self.engine_label)
        center_layout.addWidget(self.engine_image)
        
        center_container.setLayout(center_layout)
        status_layout.addWidget(center_container)
        
        # Add stretchable space to push everything left
        status_layout.addStretch()
        
        # Add clear resolved button on the right side (same width as Add Sources)
        self.clear_resolved_button.setMinimumWidth(125)
        self.clear_resolved_button.clicked.connect(self.controller.on_clear_resolved_clicked)
        status_layout.addWidget(self.clear_resolved_button)
        
        # Create a widget to hold the layout and set it as the status bar
        status_widget = QWidget()
        status_widget.setLayout(status_layout)
        self.status_bar.addPermanentWidget(status_widget, stretch=1)
        
        self.status_bar.setContentsMargins(10, 5, 9, 5)

    def add_item_to_table(self, entry) -> None:
        """Add a claim to the table using ClaimsTable component."""
        self.claims_table_widget.add_claim(entry)

    def clear_claims_table(self) -> None:
        """Clear all rows from the claims table using component method."""
        self.claims_table_widget.clear()

    def clear_ack_rows(self) -> None:
        """Clear only acknowledged (✅) rows from the claims table."""
        self.claims_table_widget.clear_ack_rows()

    # Alias for backward compatibility with controller
    clear_table = clear_claims_table
    
    def refresh_table(self) -> None:
        """Refresh the claims table (alias for resize_columns)."""
        self.claims_table_widget.refresh_table()

    def set_sources_status(self, status: Status, valid_sources: Optional[List] = None) -> None:
        """
        Update the sources status in the status bar.

        Shows a tooltip listing all valid sources.
        """
        if valid_sources is None:
            valid_sources = []

        count = len(valid_sources)
        self.source_label.setText(f"Sources ({count})")

        try:
            text = ""
            for idx, source in enumerate(valid_sources):
                text += f"{idx + 1}) {source.get_value()}"
                if idx != len(valid_sources) - 1:
                    text += "\n"
            self.source_label.setToolTip(text)
        except TypeError:
            # In case valid_sources is not iterable or contains unexpected types
            pass

        self.set_pixmap(self.source_image, status)

    def set_range_status(self, filter_count: int = 0) -> None:
        """Update the range filter status in the status bar.
        
        Args:
            filter_count: Number of active range filters (default: 0)
        """
        if filter_count > 0:
            self.range_label.setText(f"Range ({filter_count})")
            self.set_pixmap(self.range_image, Status.OK)
            self.range_label.setVisible(True)
            self.range_image.setVisible(True)
        else:
            self.range_label.setVisible(False)
            self.range_image.setVisible(False)

    def set_download_status(self, status: Status) -> None:
        """Update the download status in the status bar."""
        timestamp = str(datetime.now().strftime("%H:%M:%S"))
        self.download_label.setText(f"Download ({timestamp})")

        self.set_pixmap(self.download_image, status)

        if status == Status.STOP:
            self.download_image.clear()
            self.download_label.clear()

    def set_scan_status(self, status: Status) -> None:
        """Update the scan status in the status bar."""
        timestamp = str(datetime.now().strftime("%H:%M:%S"))
        self.scan_label.setText(f"Scan ({timestamp})")
        self.set_pixmap(self.scan_image, status)

        if status == Status.ACTIVE:
            self.scan_image.clear()
            self.scan_image.setMovie(self.spinner)
        elif status == Status.STOP:
            self.scan_label.clear()
            self.scan_image.clear()

    def change_scan_button_text(self, status: Status) -> None:
        """Change the scan button text depending on the scan status."""
        if status == Status.ACTIVE:
            self.button_box.scan_button.setText("Scanning PGN...")
        elif status == Status.STOP:
            self.button_box.scan_button.setText("Start Scan")
        elif status == Status.WAIT:
            self.button_box.scan_button.setText("Please Wait")

    def set_pixmap(self, image: QLabel, status: Status) -> None:
        """Set the appropriate status icon."""
        if status in (Status.OK, Status.WAIT):
            image.setPixmap(
                self.ok_pixmap.scaled(
                    self.ICON_SIZE,
                    self.ICON_SIZE,
                    transformMode=Qt.TransformationMode.SmoothTransformation,
                )
            )
        elif status == Status.ERROR:
            image.setPixmap(
                self.error_pixmap.scaled(
                    self.ICON_SIZE,
                    self.ICON_SIZE,
                    transformMode=Qt.TransformationMode.SmoothTransformation,
                )
            )

    def enable_buttons(self) -> None:
        """Enable main control buttons."""
        self.button_box.scan_button.setEnabled(True)
        self.button_box.stop_button.setEnabled(True)

    def disable_buttons(self) -> None:
        """Disable main control buttons."""
        self.button_box.scan_button.setEnabled(False)
        self.button_box.stop_button.setEnabled(False)

    def enable_status_bar(self) -> None:
        """Show download and scan status messages in the status bar."""
        self.download_label.setVisible(True)
        self.scan_label.setVisible(True)
        self.download_image.setVisible(True)
        self.scan_image.setVisible(True)

    def disable_status_bar(self) -> None:
        """Hide download and scan status messages from the status bar."""
        self.download_label.setVisible(False)
        self.download_image.setVisible(False)
        self.scan_label.setVisible(False)
        self.scan_image.setVisible(False)

    def set_engine_status(self, enabled: bool, last_analysis_time: Optional[str] = None) -> None:
        """Update the engine status in the status bar."""
        if enabled:
            # Show engine status when analysis is active
            self.engine_label.setVisible(True)
            self.engine_image.setVisible(True)
            
            if last_analysis_time:
                self.engine_image.setPixmap(
                    self.ok_pixmap.scaled(
                        self.ICON_SIZE,
                        self.ICON_SIZE,
                        transformMode=Qt.TransformationMode.SmoothTransformation,
                    )
                )
                self.engine_label.setText(f"Engine ({last_analysis_time})")
            else:
                self.engine_image.setPixmap(
                    self.ok_pixmap.scaled(
                        self.ICON_SIZE,
                        self.ICON_SIZE,
                        transformMode=Qt.TransformationMode.SmoothTransformation,
                    )
                )
                self.engine_label.setText("Engine (waiting)")
        else:
            # Hide only the tick icon, keep label with last timestamp visible
            self.engine_image.setVisible(False)

    def closeEvent(self, event: QEvent) -> None:
        """
        Reimplement the close event to warn if scanning is in progress.
        """
        try:
            if self.controller.scan_worker and self.controller.scan_worker.isRunning():
                exit_dialog = QMessageBox()
                exit_dialog.setWindowTitle("Warning")
                exit_dialog.setText("Scanning in Progress")
                exit_dialog.setInformativeText("Do you want to quit?")
                exit_dialog.setIcon(exit_dialog.Warning)
                exit_dialog.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
                exit_dialog.setDefaultButton(QMessageBox.Cancel)

                # --- button width adjustment ---
                yes_button = exit_dialog.button(QMessageBox.Yes)
                cancel_button = exit_dialog.button(QMessageBox.Cancel)
                yes_button.setMinimumWidth(100)
                cancel_button.setMinimumWidth(100)
                # --------------------------------

                replay = exit_dialog.exec()

                if replay == QMessageBox.Yes:
                    event.accept()
                else:
                    event.ignore()
            else:
                event.accept()
        except Exception:
            event.accept()

    def load_about_dialog(self) -> None:
        """Display the About dialog."""
        self.about_dialog.set_gui()
        self.about_dialog.show()
    def open_user_manual(self) -> None:
        """Open the user documentation file in an internal window with clickable links."""
        import os
        import re
        from src.helpers import resource_path
        
        # Get the path to USER_DOCUMENTATION.md using resource_path (works for both dev and frozen mode)
        manual_path = resource_path("USER_DOCUMENTATION.md")
        
        if not os.path.exists(manual_path):
            QMessageBox.warning(
                self,
                "User Manual Not Found",
                "The user documentation file could not be found."
            )
            return
        
        # Read the markdown file
        try:
            with open(manual_path, 'r', encoding='utf-8') as f:
                markdown_content = f.read()
        except Exception as e:
            QMessageBox.warning(
                self,
                "Error Reading Manual",
                f"Could not read the user documentation:\n\n{str(e)}"
            )
            return
        
        # Convert markdown to HTML manually (without external dependencies)
        html_content = self._markdown_to_html(markdown_content)
        
        # Create a new window for the manual
        from PyQt6.QtWidgets import QMainWindow, QVBoxLayout, QWidget
        from PyQt6.QtGui import QTextDocument
        
        self.manual_window = QMainWindow()
        self.manual_window.setWindowTitle("Akiba - User Manual")
        self.manual_window.setMinimumSize(800, 600)
        
        # Create central widget and layout
        central_widget = QWidget()
        self.manual_window.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        
        # Create QTextBrowser for displaying HTML with clickable links
        from PyQt6.QtWidgets import QTextBrowser
        self.manual_browser = QTextBrowser()
        self.manual_browser.setDocument(QTextDocument())
        self.manual_browser.setHtml(html_content)
        self.manual_browser.setFontFamily("Segoe UI")
        self.manual_browser.setFontPointSize(10)
        
        # Enable external links to open in system browser
        self.manual_browser.setOpenExternalLinks(True)
        
        layout.addWidget(self.manual_browser)
        
        # Show the window
        self.manual_window.show()
    
    def _markdown_to_html(self, markdown_text: str) -> str:
        """Convert markdown text to HTML with proper link support."""
        lines = markdown_text.split('\n')
        html_lines = []
        in_code_block = False
        in_list = False
        list_type = None  # 'ordered' or 'unordered'
        in_table = False  # Track if we're inside a table
        
        # CSS styles for the HTML document
        css_styles = """
        <style>
            body {
                font-family: "Segoe UI", Arial, sans-serif;
                margin: 20px;
                line-height: 1.6;
                color: #333;
                max-width: 900px;
            }
            h1 { color: #2c3e50; border-bottom: 2px solid #3498db; padding-bottom: 10px; margin-top: 24px; }
            h2 { color: #2c3e50; border-bottom: 1px solid #bdc3c7; padding-bottom: 8px; margin-top: 24px; }
            h3 { color: #34495e; margin-top: 20px; }
            h4, h5, h6 { color: #34495e; margin-top: 16px; }
            a { color: #3498db; text-decoration: none; cursor: pointer; }
            a:hover { text-decoration: underline; }
            code {
                background-color: #f4f4f4;
                padding: 2px 6px;
                border-radius: 3px;
                font-family: "Consolas", "Courier New", monospace;
            }
            pre {
                background-color: #f4f4f4;
                padding: 12px;
                border-radius: 5px;
                overflow-x: auto;
            }
            pre code {
                background-color: transparent;
                padding: 0;
            }
            blockquote {
                border-left: 4px solid #3498db;
                margin: 0;
                padding-left: 16px;
                color: #7f8c8d;
            }
            table {
                border-collapse: collapse;
                width: 100%;
                margin: 16px 0;
            }
            th, td {
                border: 1px solid #bdc3c7;
                padding: 8px 12px;
                text-align: left;
            }
            th {
                background-color: #ecf0f1;
                font-weight: bold;
            }
            tr:nth-child(even) {
                background-color: #f9f9f9;
            }
            ul, ol {
                margin: 8px 0;
                padding-left: 30px;
            }
            li {
                margin: 4px 0;
            }
            hr {
                border: none;
                border-top: 1px solid #bdc3c7;
                margin: 20px 0;
            }
            .back-link {
                margin-top: 20px;
                margin-bottom: 10px;
                text-align: center;
            }
            .back-link a {
                background-color: #3498db;
                color: white !important;
                padding: 10px 25px;
                border-radius: 5px;
                text-decoration: none !important;
                display: inline-block;
            }
            .back-link a:hover {
                background-color: #2980b9;
            }
        </style>
        """
        
        # Track H2 sections for adding Back links at the end of each section
        previous_h2_anchor = None
        first_h2_seen = False  # Don't add Back link before the first H2 section
        
        for line in lines:
            stripped = line.strip()
            
            # Empty line
            if not stripped:
                if in_list:
                    html_lines.append('</' + list_type + '>')
                    in_list = False
                html_lines.append('')
                continue
            
            # Code block start/end
            if stripped.startswith('```'):
                if in_code_block:
                    html_lines.append('</code></pre>')
                    in_code_block = False
                else:
                    if in_list:
                        html_lines.append('</' + list_type + '>')
                        in_list = False
                    html_lines.append('<pre><code>')
                    in_code_block = True
                continue
            
            # Code block content
            if in_code_block:
                html_lines.append(self._escape_html(stripped))
                continue
            
            # Horizontal rule - close table first
            if stripped == '---' or stripped.startswith('***') or stripped.startswith('___'):
                if in_table:
                    html_lines.append('</table>')
                    in_table = False
                if in_list:
                    html_lines.append('</' + list_type + '>')
                    in_list = False
                # Add Back link before the horizontal rule separator (only after first H2 section)
                if first_h2_seen and previous_h2_anchor is not None:
                    html_lines.append('<div class="back-link">')
                    html_lines.append('<a href="#top">← Back to Main Menu</a>')
                    html_lines.append('</div>')
                html_lines.append('<hr>')
                continue
            
            # Headers - close table first (no Back link here since HR handles it)
            header_match = re.match(r'^(#{1,6})\s+(.+)$', stripped)
            if header_match:
                if in_table:
                    html_lines.append('</table>')
                    in_table = False
                if in_list:
                    html_lines.append('</' + list_type + '>')
                    in_list = False
                
                level = len(header_match.group(1))
                raw_text = header_match.group(2)
                # Create anchor ID from raw text (before inline processing)
                anchor_id = self._slugify(raw_text)
                # Then process inline markup for display
                text = self._process_inline_markup(raw_text)
                
                if level == 2:
                    previous_h2_anchor = anchor_id
                    first_h2_seen = True  # Mark that we've seen the first H2 section
                
                html_lines.append(f'<h{level} id="{anchor_id}">{text}</h{level}>')
                continue
            
            # Unordered list - close table first
            unordered_match = re.match(r'^[-*]\s+(.+)$', stripped)
            if unordered_match:
                if in_table:
                    html_lines.append('</table>')
                    in_table = False
                if not in_list or list_type != 'ul':
                    if in_list:
                        html_lines.append('</' + list_type + '>')
                    html_lines.append('<ul>')
                    in_list = True
                    list_type = 'ul'
                text = self._process_inline_markup(unordered_match.group(1))
                html_lines.append(f'<li>{text}</li>')
                continue
            
            # Ordered list - close table first
            ordered_match = re.match(r'^\d+\.\s+(.+)$', stripped)
            if ordered_match:
                if in_table:
                    html_lines.append('</table>')
                    in_table = False
                if not in_list or list_type != 'ol':
                    if in_list:
                        html_lines.append('</' + list_type + '>')
                    html_lines.append('<ol>')
                    in_list = True
                    list_type = 'ol'
                text = self._process_inline_markup(ordered_match.group(1))
                html_lines.append(f'<li>{text}</li>')
                continue
            
            # Table rows (simple handling)
            if '|' in stripped:
                if in_list:
                    html_lines.append('</' + list_type + '>')
                    in_list = False
                cells = [cell.strip() for cell in stripped.split('|')]
                # Skip separator row
                if all(c.replace('-', '').replace(':', '').strip() == '' for c in cells):
                    continue
                if not in_table:
                    html_lines.append('<table>')
                    in_table = True
                
                tag = 'th' if html_lines and html_lines[-1].startswith('<tr>') else 'td'
                
                cell_html = ''.join(f'<{tag}>{self._process_inline_markup(c)}</{tag}>' for c in cells if c)
                html_lines.append(f'<tr>{cell_html}</tr>')
                continue
            
            # Close table before regular paragraph
            if in_table:
                html_lines.append('</table>')
                in_table = False
            
            # Regular paragraph
            if in_list:
                html_lines.append('</' + list_type + '>')
                in_list = False
            text = self._process_inline_markup(stripped)
            html_lines.append(f'<p>{text}</p>')
        
        # Close any open tags
        if in_code_block:
            html_lines.append('</code></pre>')
        if in_list:
            html_lines.append('</' + list_type + '>')
        if in_table:
            html_lines.append('</table>')
        
        return f'''<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
{css_styles}
</head>
<body id="top">
{''.join(html_lines)}
</body>
</html>'''
    
    def _process_inline_markup(self, text: str) -> str:
        """Process inline markdown markup (bold, italic, code, links)."""
        # Escape HTML first
        text = self._escape_html(text)
        
        # Inline code (must be before other processing to avoid conflicts)
        text = re.sub(r'`([^`]+)`', r'<code>\1</code>', text)
        
        # Bold (before italic to avoid conflicts)
        text = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', text)
        text = re.sub(r'__([^_]+)__', r'<strong>\1</strong>', text)
        
        # Italic
        text = re.sub(r'\*([^*]+)\*', r'<em>\1</em>', text)
        text = re.sub(r'_([^_]+)_', r'<em>\1</em>', text)
        
        # Links [text](url) - these will be clickable
        def replace_link(match):
            link_text = match.group(1)
            url = match.group(2)
            # If it's an anchor link (starts with #), keep it as is
            if url.startswith('#'):
                return f'<a href="{url}">{link_text}</a>'
            # External links - will open in system browser due to setOpenExternalLinks(True)
            return f'<a href="{url}">{link_text}</a>'
        
        text = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', replace_link, text)
        
        return text
    
    def _escape_html(self, text: str) -> str:
        """Escape HTML special characters."""
        import html as html_module
        return html_module.escape(text, quote=True)
    
    def _slugify(self, text: str) -> str:
        """Convert text to a URL-friendly slug for anchor IDs."""
        # Convert to lowercase
        text = text.lower()
        # Replace spaces with hyphens
        text = text.replace(' ', '-')
        # Remove special characters but keep letters, numbers, hyphens
        text = re.sub(r'[^a-z0-9\-]', '', text)
        # Remove multiple consecutive hyphens
        text = re.sub(r'-+', '-', text)
        # Strip leading/trailing hyphens
        text = text.strip('-')
        return text
    
    def notify(self, claim_type: ClaimType, players: str, move: str) -> None:
        """Send a desktop notification depending on the OS."""
        # Check if notifications are enabled in controller settings
        if not getattr(self.controller, 'notifications_enabled', True):
            return

        if self.notification is None:
            return

        if platform.system() == "Darwin":
            from src.notifications.mac import Notification
            if isinstance(self.notification, Notification):
                self.notification.clearNotifications()
                self.notification.notify(claim_type.value, players, move)

        elif platform.system() == "Windows":
            try:
                newToast = ToastImageAndText2()
                newToast.SetHeadline(str(claim_type))
                newToast.SetBody(f"{players}\n{move}")
                newToast.AddImage(ToastDisplayImage.fromPath(resource_path("notification_icon.png")))
                newToast.SetDuration(ToastDuration("short"))
                if hasattr(self.notification, 'show_toast'):
                    self.notification.show_toast(newToast)
            except Exception:
                # Fallback to simple text notification
                try:
                    from windows_toasts import ToastText1
                    toast = ToastText1()
                    toast.SetHeadline(str(claim_type))
                    toast.SetText1(f"{players}\n{move}")
                    if hasattr(self.notification, 'show_toast'):
                        self.notification.show_toast(toast)
                except Exception:
                    pass

