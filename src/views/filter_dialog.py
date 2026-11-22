"""
Range Filter Dialog for configuring PGN source filters.

This dialog allows users to view game range information from each source
and configure round/board filters before combining PGN files.
"""

from typing import List, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QCheckBox, QSpinBox, QScrollArea, QWidget, QFrame
)

from src.models.filters import SourceRangeInfo, RoundRange


class FilterSourceRow(QWidget):
    """
    A single row displaying source info and filter controls.
    """
    
    def __init__(self, source_info: SourceRangeInfo, parent=None):
        super().__init__(parent)
        self.source_info = source_info
        self.filter_enabled = False
        
        # Store references to spinboxes (initially None)
        self.min_round_spin = None
        self.min_board_spin = None
        self.max_round_spin = None
        self.max_board_spin = None
        
        self._build_ui()
    
    def _build_ui(self):
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(10, 5, 10, 5)
        self.setLayout(main_layout)
        
        # Source info header
        source_type_label = {
            "web": "Web URL",
            "local": "Local File", 
            "livechess": "LiveChessCloud"
        }.get(self.source_info.source_type, "Unknown")
        
        header = QLabel(f"<b>Source {self.source_info.source_id + 1}: {source_type_label}</b>")
        main_layout.addWidget(header)
        
        # Games info
        info_text = f"Games found: {self.source_info.total_games} (Rounds {self.source_info.round_range_display})"
        if self.source_info.first_game_info:
            info_text += f"<br><small>First: {self.source_info.first_game_info}</small>"
        if self.source_info.last_game_info:
            info_text += f"<small>  Last: {self.source_info.last_game_info}</small>"
        
        info_label = QLabel(info_text)
        info_label.setWordWrap(True)
        main_layout.addWidget(info_label)
        
        # Filter checkbox - this will add spinboxes when checked
        self.filter_checkbox = QCheckBox("Enable range filter for this source")
        self.filter_checkbox.stateChanged.connect(self._on_filter_toggled)
        main_layout.addWidget(self.filter_checkbox)
        
        # Placeholder for filter controls (will be populated on first check)
        self.controls_placeholder = QWidget()
        self.controls_placeholder.setVisible(False)
        main_layout.addWidget(self.controls_placeholder)
        
        # Separator line
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        main_layout.addWidget(separator)
    
    def _create_spinboxes(self):
        """Create spinbox widgets for filter controls."""
        if self.min_round_spin is not None:
            return  # Already created
        
        # Single row layout for all filter controls
        controls_layout = QHBoxLayout()
        controls_layout.setContentsMargins(30, 5, 5, 5)
        
        # Min label
        min_label = QLabel("Min:")
        controls_layout.addWidget(min_label)
        
        # Min round
        controls_layout.addWidget(QLabel("Round:"))
        self.min_round_spin = QSpinBox()
        self.min_round_spin.setMinimum(1)
        self.min_round_spin.setMaximum(9999)
        self.min_round_spin.setValue(self.source_info.min_round_num if self.source_info.min_round_num else 1)
        controls_layout.addWidget(self.min_round_spin)
        
        # Min board
        controls_layout.addWidget(QLabel("Board:"))
        self.min_board_spin = QSpinBox()
        self.min_board_spin.setMinimum(1)
        self.min_board_spin.setMaximum(9999)
        self.min_board_spin.setValue(self.source_info.min_board_num if self.source_info.min_board_num else 1)
        controls_layout.addWidget(self.min_board_spin)
        
        # Spacer
        controls_layout.addSpacing(20)
        
        # Max label
        max_label = QLabel("Max:")
        controls_layout.addWidget(max_label)
        
        # Max round
        controls_layout.addWidget(QLabel("Round:"))
        self.max_round_spin = QSpinBox()
        self.max_round_spin.setMinimum(1)
        self.max_round_spin.setMaximum(9999)
        self.max_round_spin.setValue(self.source_info.max_round_num if self.source_info.max_round_num else 1)
        controls_layout.addWidget(self.max_round_spin)
        
        # Max board
        controls_layout.addWidget(QLabel("Board:"))
        self.max_board_spin = QSpinBox()
        self.max_board_spin.setMinimum(1)
        self.max_board_spin.setMaximum(9999)
        self.max_board_spin.setValue(self.source_info.max_board_num if self.source_info.max_board_num else 1)
        controls_layout.addWidget(self.max_board_spin)
        
        self.controls_placeholder.setLayout(controls_layout)
    
    def _on_filter_toggled(self, state):
        # Check if checkbox is checked (state != 0 means checked)
        self.filter_enabled = (state != 0)
        
        if self.filter_enabled:
            # Create spinboxes if not already created
            self._create_spinboxes()
            # Show the controls placeholder
            self.controls_placeholder.setVisible(True)
        else:
            # Hide the controls placeholder
            self.controls_placeholder.setVisible(False)
    
    def get_filter(self) -> Optional[RoundRange]:
        """Get RoundRange filter if enabled, None otherwise."""
        if not self.filter_enabled:
            return None
        
        # Ensure spinboxes exist before reading values
        if self.min_round_spin is None:
            self._create_spinboxes()
        
        return RoundRange(
            source_id=self.source_info.source_id,
            source_value=self.source_info.value,  # Store the source value for matching
            enabled=True,
            min_round_num=self.min_round_spin.value(),
            min_board_num=self.min_board_spin.value(),
            max_round_num=self.max_round_spin.value(),
            max_board_num=self.max_board_spin.value(),
        )


class RangeFilterDialog(QDialog):
    """
    Dialog for configuring round range filters for all PGN sources.
    
    Displays game range information from each source and allows users
    to enable/disable filtering with custom min/max round/board values.
    """
    
    def __init__(self, sources_info: List[SourceRangeInfo], parent=None):
        """
        Args:
            sources_info: List of SourceRangeInfo objects for each source
            parent: Parent widget
        """
        super().__init__(parent)
        self.sources_info = sources_info
        self.filter_rows: List[FilterSourceRow] = []
        
        self._build_ui()
    
    def _build_ui(self):
        self.setWindowTitle("Range Filters")
        self.setMinimumWidth(700)
        self.setMinimumHeight(400)
        
        main_layout = QVBoxLayout()
        self.setLayout(main_layout)
        
        # Instructions
        instructions = QLabel(
            "Configure range filters for each source. Only games within the specified "
            "range will be included in the combined PGN file.<br><br>"
            "<i>Tip: Leave filter disabled to include all games from a source.</i>"
        )
        instructions.setWordWrap(True)
        main_layout.addWidget(instructions)
        
        # Scroll area for source rows
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(300)
        
        scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout()
        scroll_content.setLayout(self.scroll_layout)
        
        # Create filter row for each source
        for info in self.sources_info:
            if info.has_games:
                row = FilterSourceRow(info)
                self.filter_rows.append(row)
                self.scroll_layout.addWidget(row)
        
        # Add stretch to push content to top
        self.scroll_layout.addStretch()
        
        scroll.setWidget(scroll_content)
        main_layout.addWidget(scroll)
        
        # Button box
        button_box = QHBoxLayout()
        button_box.addStretch()
        
        ok_button = QPushButton("OK")
        ok_button.clicked.connect(self.accept)
        
        cancel_button = QPushButton("Cancel")
        cancel_button.clicked.connect(self.reject)
        
        button_box.addWidget(ok_button)
        button_box.addWidget(cancel_button)
        
        main_layout.addLayout(button_box)
    
    def get_filters(self) -> List[RoundRange]:
        """
        Get list of enabled filters.
        
        Returns:
            List of RoundRange objects for sources with filters enabled
        """
        filters = []
        for row in self.filter_rows:
            filter_obj = row.get_filter()
            if filter_obj:
                filters.append(filter_obj)
        return filters
