"""
Range filtering module for PGN sources.

Provides classes and functions for filtering chess games by round range.
"""

from dataclasses import dataclass
from typing import Optional, Tuple


def parse_round_string(round_str: str) -> Tuple[int, int]:
    """
    Parse round string like '2.15' or '2' to (round_num, board_num).

    Args:
        round_str: E.g., "2.15", "2", "1.1"

    Returns:
        tuple: (round_number, board_number) - board defaults to 1 if not specified

    Example:
        >>> parse_round_string("2.15")
        (2, 15)
        >>> parse_round_string("3")
        (3, 1)
    """
    if not round_str:
        return (1, 1)  # Default fallback
    
    round_str = str(round_str).strip()
    
    if '.' in round_str:
        parts = round_str.split('.')
        try:
            return int(parts[0]), int(parts[1])
        except (ValueError, IndexError):
            return int(parts[0]), 1
    else:
        try:
            return int(round_str), 1
        except ValueError:
            return (1, 1)


@dataclass
class RoundRange:
    """
    Range filter for chess games by round.

    Attributes:
        source_id: Index of the source in the sources list (for backward compatibility)
        source_value: URL or file path of the source (used for matching)
        enabled: Whether this filter is active
        min_round_num: Minimum round number (e.g., 2 from "2.1")
        min_board_num: Minimum board number within round (e.g., 1 from "2.1")
        max_round_num: Maximum round number (e.g., 2 from "2.10")
        max_board_num: Maximum board number within round (e.g., 10 from "2.10")
    """
    source_id: int = -1
    source_value: Optional[str] = None
    enabled: bool = False
    
    min_round_num: Optional[int] = None
    min_board_num: Optional[int] = None
    max_round_num: Optional[int] = None
    max_board_num: Optional[int] = None

    def is_game_in_range(self, game_round: str) -> bool:
        """
        Check if a game's round falls within this filter range.

        Args:
            game_round: Value from [Round] header, e.g., "2.15" or "3"

        Returns:
            True if the game should be included, False otherwise
        """
        # If filter is disabled, include all games
        if not self.enabled:
            return True
        
        game_r, game_b = parse_round_string(game_round)
        
        # Check minimum bound
        if self.min_round_num is not None:
            if game_r < self.min_round_num:
                return False
            if game_r == self.min_round_num and self.min_board_num is not None:
                if game_b < self.min_board_num:
                    return False
        
        # Check maximum bound
        if self.max_round_num is not None:
            if game_r > self.max_round_num:
                return False
            if game_r == self.max_round_num and self.max_board_num is not None:
                if game_b > self.max_board_num:
                    return False
        
        return True


@dataclass
class SourceRangeInfo:
    """
    Information about the range of games in a source.

    Attributes:
        source_id: Index of the source
        source_type: Type of source ("web", "local", "livechess")
        value: URL, file path, or tournament ID
        total_games: Total number of games found
        min_round_num: Minimum round number in the source
        max_round_num: Maximum round number in the source
        min_board_num: Minimum board number (for X.Y format)
        max_board_num: Maximum board number (for X.Y format)
        first_game_info: Info about first game, e.g., "1.1 - White vs Black"
        last_game_info: Info about last game, e.g., "2.30 - White vs Black"
    """
    source_id: int
    source_type: str
    value: str
    
    total_games: int = 0
    min_round_num: int = 1
    max_round_num: int = 1
    min_board_num: int = 1
    max_board_num: int = 1
    
    first_game_info: str = ""
    last_game_info: str = ""

    @property
    def round_range_display(self) -> str:
        """Get display string for round range, e.g., "1.1 - 2.30"."""
        return f"{self.min_round_num}.{self.min_board_num} - {self.max_round_num}.{self.max_board_num}"

    @property
    def has_games(self) -> bool:
        """Check if source has any games."""
        return self.total_games > 0
