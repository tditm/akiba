from __future__ import annotations

import os.path
from queue import Queue
from threading import Thread, Lock
from typing import List, TYPE_CHECKING, Dict, Optional, Any, Set

from PyQt6.QtCore import QRunnable, QThread, pyqtSignal
from chess.pgn import read_game
import chess

from src.helpers import get_appdata_path, Status
from src.claims.manager import ClaimsManager
from src.models.events import get_players, ClaimType, ClaimEntry
from src.models.download import check_download, download_pgn
from src.models.livechesscloud import (
    extract_tournament_id, fetch_tournament,
    TournamentData, LiveChessCloudSource, get_rounds_with_games,
    fetch_index, fetch_game, generate_pgn_for_round
)

from src.models.filters import SourceRangeInfo, parse_round_string

if TYPE_CHECKING:
    from src.controllers import SourceDialogController
    from src.views.dialog_view import SourceHBox
    from threading import Event, Lock
    from PyQt6.QtWidgets import QAction


# ---------------------------------------------------------
# FETCH RANGE INFO WORKER
# ---------------------------------------------------------

class FetchRangeInfo:
    """
    Worker to fetch range information from a PGN source.
    
    Reads/downloads the PGN and extracts round range metadata without
    storing the actual games. Used for displaying filter options to user.
    
    This is a plain class (not QRunnable) so it can be used with standard threads.
    """
    
    def __init__(self, source: Any, source_id: int):
        """
        Args:
            source: SourceHBox object containing source configuration
            source_id: Index/ID of this source in the list
        """
        self.source = source
        self.source_id = source_id
    
    def run(self) -> Optional[SourceRangeInfo]:
        """Run the range info fetching and return SourceRangeInfo."""
        try:
            if self.source.has_url():
                return self._fetch_web_range_info()
            elif self.source.has_local():
                return self._fetch_local_range_info()
            elif self.source.has_livechess():
                return self._fetch_livechess_range_info()
        except Exception:
            pass
        return None
    
    def _fetch_local_range_info(self) -> Optional[SourceRangeInfo]:
        """Read local PGN file and extract range info."""
        filepath = self.source.get_value()
        
        if not filepath or not os.path.exists(filepath):
            return None
        
        games_data = []
        
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                while True:
                    game = read_game(f)
                    if not game:
                        break
                    
                    round_str = game.headers.get("Round", "")
                    white = game.headers.get("White", "?")
                    black = game.headers.get("Black", "?")
                    
                    r, b = parse_round_string(round_str)
                    games_data.append((r, b, f"{r}.{b} - {white} vs {black}"))
            
            if not games_data:
                return None
            
            # Sort by round, then board
            games_data.sort(key=lambda x: (x[0], x[1]))
            
            min_r = games_data[0][0]
            max_r = games_data[-1][0]
            min_b = games_data[0][1]
            max_b = games_data[-1][1]
            
            return SourceRangeInfo(
                source_id=self.source_id,
                source_type="local",
                value=filepath,
                total_games=len(games_data),
                min_round_num=min_r,
                max_round_num=max_r,
                min_board_num=min_b,
                max_board_num=max_b,
                first_game_info=games_data[0][2],
                last_game_info=games_data[-1][2],
            )
        except Exception:
            return None
    
    def _fetch_web_range_info(self) -> Optional[SourceRangeInfo]:
        """Download PGN from URL and extract range info."""
        url = self.source.get_value()
        
        if not url:
            return None
        
        # Download full PGN (acceptable per requirements)
        data = download_pgn(url)
        
        if not data:
            return None
        
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                content = data.decode("latin-1")
            except Exception:
                return None
        
        # Parse PGN content
        from io import StringIO
        f = StringIO(content)
        
        games_data = []
        
        while True:
            game = read_game(f)
            if not game:
                break
            
            round_str = game.headers.get("Round", "")
            white = game.headers.get("White", "?")
            black = game.headers.get("Black", "?")
            
            r, b = parse_round_string(round_str)
            games_data.append((r, b, f"{r}.{b} - {white} vs {black}"))
        
        if not games_data:
            return None
        
        # Sort by round, then board
        games_data.sort(key=lambda x: (x[0], x[1]))
        
        min_r = games_data[0][0]
        max_r = games_data[-1][0]
        min_b = games_data[0][1]
        max_b = games_data[-1][1]
        
        return SourceRangeInfo(
            source_id=self.source_id,
            source_type="web",
            value=url,
            total_games=len(games_data),
            min_round_num=min_r,
            max_round_num=max_r,
            min_board_num=min_b,
            max_board_num=max_b,
            first_game_info=games_data[0][2],
            last_game_info=games_data[-1][2],
        )
    
    def _fetch_livechess_range_info(self) -> Optional[SourceRangeInfo]:
        """Fetch range info from LiveChessCloud API."""
        # Get URL from SourceHBox and extract tournament ID
        url = self.source.get_value() if hasattr(self.source, 'get_value') else None
        
        if not url:
            return None
        
        from src.models.livechesscloud import extract_tournament_id
        tournament_id = extract_tournament_id(url)
        
        if not tournament_id:
            return None
        
        try:
            # Fetch tournament metadata
            tournament = fetch_tournament(tournament_id)
            
            if not tournament or not tournament.rounds:
                return None
            
            games_data = []
            
            # Get round number from source (default to 1)
            round_num = self.source.get_round_num() if hasattr(self.source, 'get_round_num') else 1
            
            # Fetch index for the specified round
            index_data = fetch_index(tournament_id, round_num)
            
            if not index_data:
                return None
            
            # Build games data from pairings
            white_name = "?"
            black_name = "?"
            
            for game_num, pairing in enumerate(index_data.pairings, start=1):
                # Get player names
                white_player = pairing.get("white", {}) if pairing else {}
                black_player = pairing.get("black", {}) if pairing else {}
                
                w_fname = white_player.get("fname", "") or ""
                w_lname = white_player.get("lname", "") or ""
                b_fname = black_player.get("fname", "") or ""
                b_lname = black_player.get("lname", "") or ""
                
                white_name = f"{w_lname}, {w_fname}".strip().strip(",") or "?"
                black_name = f"{b_lname}, {b_fname}".strip().strip(",") or "?"
                
                # Round format is "round.board" for LiveChessCloud
                r, b = round_num, game_num
                games_data.append((r, b, f"{r}.{b} - {white_name} vs {black_name}"))
            
            if not games_data:
                return None
            
            min_r = games_data[0][0]
            max_r = games_data[-1][0]
            min_b = games_data[0][1]
            max_b = games_data[-1][1]
            
            return SourceRangeInfo(
                source_id=self.source_id,
                source_type="livechess",
                value=url,  # Use full URL for matching, not just tournament_id
                total_games=len(games_data),
                min_round_num=min_r,
                max_round_num=max_r,
                min_board_num=min_b,
                max_board_num=max_b,
                first_game_info=games_data[0][2],
                last_game_info=games_data[-1][2],
            )
        except Exception:
            return None


# ---------------------------------------------------------
# GAME ANALYSIS QUEUE ITEM
# ---------------------------------------------------------

class GameAnalysisItem:
    """Represents a game waiting for analysis in the queue."""
    
    __slots__ = ["game", "declared_result", "final_fen", "game_id"]
    
    def __init__(self, game: Any, declared_result: str, final_fen: str):
        self.game = game
        self.declared_result = declared_result
        self.final_fen = final_fen
        self.game_id = "|".join([
            game.headers.get("Event", ""),
            game.headers.get("Site", ""),
            game.headers.get("Date", ""),
            game.headers.get("Round", ""),
            game.headers.get("White", ""),
            game.headers.get("Black", ""),
        ])


# ---------------------------------------------------------
# GAME QUEUE - Tracks games queued for analysis
# ---------------------------------------------------------

class GameQueue:
    """
    Thread-safe queue that tracks which games have been queued for analysis.
    Prevents duplicate queuing of the same game.
    """
    
    def __init__(self):
        self._queue = Queue()
        self._queued_games: Set[str] = set()  # Track ALL games (queued + analyzed)
        self._lock = Lock()
        self.stop_flag = False
    
    def put(self, item) -> bool:
        """
        Add a game to the queue if not already queued or analyzed.
        
        Returns:
            bool: True if added, False if already queued/analyzed
        """
        with self._lock:
            if item.game_id in self._queued_games:
                return False
            self._queued_games.add(item.game_id)
        self._queue.put(item)
        return True
    
    def get(self, timeout: float = 1.0):
        """Get an item from the queue with timeout."""
        return self._queue.get(timeout=timeout)
    
    def task_done(self):
        """Mark a task as done."""
        self._queue.task_done()
    
    def clear(self):
        """Clear only the queue (not analyzed games)."""
        # Empty the queue but keep tracked game IDs
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except Exception:
                pass
    
    def add_already_analyzed(self, game_id: str):
        """Mark a game as already analyzed (skip future queuing)."""
        with self._lock:
            self._queued_games.add(game_id)
    
    def is_queued(self, game_id: str) -> bool:
        """Check if a game is already in queue or analyzed."""
        with self._lock:
            return game_id in self._queued_games
    
    @property
    def size(self) -> int:
        """Get current queue size."""
        return self._queue.qsize()


# ---------------------------------------------------------
# ENGINE WORKER - Background Stockfish Analysis for Mismatched Result
# ---------------------------------------------------------

class EngineWorker(QThread):
    """
    Worker thread for sequential Stockfish engine analysis to prevent UI freeze.
    
    Processes games from a queue one at a time, analyzing each for 1-2 seconds
    to ensure accurate evaluation. Emits ClaimEntry if mismatch detected.
    """
    
    # Signal emits (game, entry) where entry is ClaimEntry or None
    analysis_complete = pyqtSignal(object, object)
    error_occurred = pyqtSignal(str)
    analysis_logged = pyqtSignal(int, str, str, float, str)  # game_index, board_number, declared_result, engine_score, last_moves
    queue_empty = pyqtSignal()  # Emitted when queue is empty
    
    def __init__(self, engine_path: str, game_queue: Any):
        super().__init__()
        self.engine_path = engine_path
        self.game_queue = game_queue  # Queue of GameAnalysisItem
        self.daemon = True
    
    def run(self):
        """Run analysis in background thread - processes queue sequentially."""
        try:
            from src.services.stockfish_wrapper import StockfishWrapper
            
            
            # Keep running as long as there are items in queue or worker is active
            while True:
                # Wait for an item from the queue (with timeout to check stop condition)
                try:
                    analysis_item = self.game_queue.get(timeout=2.0)
                except Exception:
                    # Queue empty or timeout - check if we should continue
                    if hasattr(self.game_queue, 'stop_flag') and self.game_queue.stop_flag:
                        break
                    continue
                
                if analysis_item is None:  # Poison pill to stop worker
                    break
                
                try:
                    with StockfishWrapper(self.engine_path) as engine:
                        # Analyze for 1.5 seconds to ensure accurate evaluation
                        # Returns (score, pv_str) tuple where pv_str is already formatted
                        result = engine.get_position_evaluation(analysis_item.final_fen, time_limit=1.5)
                        score = result[0]
                        pv_str = result[1] if len(result) > 1 else ""
                        
                        # Mark game as analyzed to prevent re-queuing on restart
                        game_id = "|".join([
                            analysis_item.game.headers.get("Event", ""),
                            analysis_item.game.headers.get("Site", ""),
                            analysis_item.game.headers.get("Date", ""),
                            analysis_item.game.headers.get("Round", ""),
                            analysis_item.game.headers.get("White", ""),
                            analysis_item.game.headers.get("Black", ""),
                        ])
                        self.game_queue.add_already_analyzed(game_id)
                        
                        # Log the analysis result (include board number for better identification)
                        game_index = self._get_game_index(analysis_item.game)
                        board_number = self._get_board_number(analysis_item.game)
                        self.analysis_logged.emit(game_index, board_number, analysis_item.declared_result, score, pv_str)
                        
                        # Check if result matches evaluation
                        # Threshold: >3.0 or <-3.0 for clear mismatch
                        # Gray zone (1.0 to 3.0 or -1.0 to -3.0) is NOT monitored
                        parsed_result = self._parse_result(analysis_item.declared_result)
                        
                        if parsed_result is not None and self._is_mismatch(score, parsed_result):
                            # Get last move for display (same as other checkers)
                            moves_list = list(analysis_item.game.mainline_moves())
                            
                            if moves_list:
                                ply_count = len(moves_list)
                                full_move_count = ply_count // 2
                                
                                # Replay board to get position before last move
                                temp_board = chess.Board()
                                for move in moves_list[:-1]:
                                    try:
                                        temp_board.push(move)
                                    except (ValueError, chess.InvalidMoveError):
                                        break
                                
                                if moves_list[:-1] or len(moves_list) == 1:
                                    try:
                                        last_san = temp_board.san(moves_list[-1])
                                        
                                        # Format move number with ellipsis for black's move
                                        if ply_count % 2 == 0:
                                            move_num_str = f"{full_move_count}...{last_san}"
                                        else:
                                            move_num_str = f"{full_move_count}.{last_san}"
                                    except Exception:
                                        move_num_str = ""
                                else:
                                    move_num_str = ""
                            else:
                                move_num_str = ""
                            
                            # Determine expected result based on engine score (threshold 1.0)
                            expected_result = self._get_expected_result(score)
                            
                            # Format move display with original declared result (no HTML tags)
                            declared_result = analysis_item.declared_result
                            if move_num_str:
                                move_display = f"{move_num_str} ({declared_result})"
                            else:
                                move_display = f"({declared_result})"
                            
                            # Get board number from game headers (same as ClaimsManager.get_board_number)
                            board_number = analysis_item.game.headers.get("Board")
                            if board_number and board_number != "None":
                                pass  # Use the Board header value
                            else:
                                rnd = analysis_item.game.headers.get("Round")
                                if rnd and rnd != "None":
                                    board_number = str(rnd)
                                else:
                                    board_number = "-"
                            
                            entry = ClaimEntry(
                                type=ClaimType.MISMATCHED_RESULT,
                                board_number=board_number,
                                players=get_players(analysis_item.game),
                                move=move_display,
                                game_index=self._get_game_index(analysis_item.game),
                                move_counter=len(moves_list) if moves_list else 0,
                                start_move_counter=0,
                                comment=f"Result mismatch: Engine evaluation {score:+.2f}",
                                game_id=analysis_item.game_id,
                            )
                            self.analysis_complete.emit(analysis_item.game, entry)
                        else:
                            # No mismatch
                            self.analysis_complete.emit(analysis_item.game, None)
                            
                except Exception as e:
                    self.error_occurred.emit(str(e))
                
                # Mark task as done if using Queue
                try:
                    self.game_queue.task_done()
                except Exception:
                    pass
                    
        except Exception as e:
            self.error_occurred.emit(str(e))
    
    def _get_game_index(self, game: Any) -> int:
        """Get game index from headers or default to 0."""
        try:
            return int(game.headers.get("Round", "0"))
        except (ValueError, TypeError):
            return 0
    
    def _get_board_number(self, game: Any) -> str:
        """Get board number from game headers (same as ClaimsManager.get_board_number)."""
        board = game.headers.get("Board")
        if board and board != "None":
            return str(board)
        
        rnd = game.headers.get("Round")
        if rnd and rnd != "None":
            return str(rnd)
        
        return "-"
    
    def _parse_result(self, result: str) -> Optional[int]:
        """Parse PGN result string to numeric value."""
        result_map = {
            "1-0": 1,      # White wins
            "0-1": -1,     # Black wins
            "1/2-1/2": 0,  # Draw
            "*": None      # Unknown
        }
        return result_map.get(result)
    
    def _is_mismatch(self, engine_score: float, declared_result: int) -> bool:
        """Check if engine evaluation mismatches declared result.
        
        Thresholds:
        - Score > +3.0 or < -3.0 → clear mismatch (flagged)
        - Score between +1.0 and +3.0 OR -1.0 and -3.0 → gray zone, NOT monitored
        - Score between -1.0 and +1.0 → draw expected
        """
        strong_threshold = 3.0
        weak_threshold = 1.0
        
        # White won (declared_result == 1)
        if declared_result == 1:
            # Flag only if engine strongly favors black (< -3.0)
            # Gray zone (-3.0 to -1.0) is NOT monitored
            if engine_score < -strong_threshold:
                return True
        
        # Black won (declared_result == -1)
        elif declared_result == -1:
            # Flag only if engine strongly favors white (> +3.0)
            # Gray zone (+1.0 to +3.0) is NOT monitored
            if engine_score > strong_threshold:
                return True
        
        # Draw (declared_result == 0)
        elif declared_result == 0:
            # Flag only if engine strongly favors one side (> +3.0 or < -3.0)
            # Gray zone (-3.0 to -1.0 and +1.0 to +3.0) is NOT monitored
            if engine_score > strong_threshold or engine_score < -strong_threshold:
                return True
        
        return False
    
    def _get_expected_result(self, engine_score: float) -> str:
        """Get expected result based on engine score.
        
        Returns:
            "1-0" if score > +1.0 (white advantage)
            "0-1" if score < -1.0 (black advantage)
            "1/2-1/2" if score between -1.0 and +1.0 (draw)
        """
        if engine_score > 1.0:
            return "1-0"
        elif engine_score < -1.0:
            return "0-1"
        else:
            return "1/2-1/2"
    
    def _make_game_id(self, game: Any) -> str:
        """Generate stable game identifier from PGN headers."""
        return "|".join([
            game.headers.get("Event", ""),
            game.headers.get("Site", ""),
            game.headers.get("Date", ""),
            game.headers.get("Round", ""),
            game.headers.get("White", ""),
            game.headers.get("Black", ""),
        ])


# ---------------------------------------------------------
# CHECK DOWNLOAD
# ---------------------------------------------------------

class CheckDownload(QRunnable):
    """Checks if a web source is valid."""

    __slots__ = ["controller", "source", "download_id"]

    def __init__(self, controller: SourceDialogController, source: SourceHBox, download_id: int):
        super().__init__()
        self.controller = controller
        self.source = source
        self.download_id = download_id

    def run(self):
        url = self.source.get_value()
        if check_download(url):
            self.source.set_status(Status.OK)
            if url not in self.controller.downloads:
                self.controller.add_valid_url(url, self.download_id)
        else:
            self.source.set_status(Status.ERROR)


# ---------------------------------------------------------
# DOWNLOAD GAMES
# ---------------------------------------------------------

class DownloadGames(QThread):
    """Downloads PGN files from the web."""

    status_signal = pyqtSignal(Status)
    INTERVAL = 4
    __slots__ = ["downloads", "stop_event", "app_path"]

    def __init__(self, downloads: Dict[str, str], stop_event: Event = None):
        super().__init__()
        self.downloads = downloads
        self.stop_event = stop_event
        self.app_path = get_appdata_path()

    def run(self) -> None:
        if not self.stop_event:
            return self.download_pgns()

        while not self.stop_event.is_set():
            self.download_pgns()
            self.stop_event.wait(self.INTERVAL)

    def download_pgns(self):
        for url in self.downloads:
            status = Status.OK

            data = download_pgn(url)
            if not data:
                status = Status.ERROR
            self.status_signal.emit(status)

            filename = self.downloads[url]
            try:
                with open(filename, "wb") as file:
                    file.write(data)
            except (FileNotFoundError, TypeError):
                self.status_signal.emit(Status.ERROR)
                continue


# ---------------------------------------------------------
# DOWNLOAD LIVECHESS GAMES
# ---------------------------------------------------------

class DownloadLiveChessGames(QThread):
    """Downloads and updates PGN from LiveChessCloud live tournaments."""
    
    status_signal = pyqtSignal(Status)
    INTERVAL = 4  # Same as DownloadGames for consistency
    
    __slots__ = ["sources", "stop_event", "app_path"]
    
    def __init__(self, sources: List[LiveChessCloudSource], stop_event: Event = None):
        super().__init__()
        self.sources = sources
        self.stop_event = stop_event
        self.app_path = get_appdata_path()
    
    def run(self) -> None:
        if not self.stop_event:
            return self.download_pgns()
        
        while not self.stop_event.is_set():
            self.download_pgns()
            self.stop_event.wait(self.INTERVAL)
    
    def download_pgns(self):
        """Fetch live games and update PGN files."""
        from src.models.livechesscloud import (
            fetch_tournament, fetch_index, fetch_game,
            generate_pgn_for_round
        )
        
        for source_index, source in enumerate(self.sources):
            status = Status.OK
            
            if not source.is_valid:
                continue
            
            tournament = fetch_tournament(source.tournament_id)
            if not tournament:
                self.status_signal.emit(Status.ERROR)
                status = Status.ERROR
                continue
            
            # Process only the specified round (default: 1)
            round_num = source.round_num if source.round_num is not None else 1
            round_data = fetch_index(source.tournament_id, round_num)
            
            if not round_data:
                self.status_signal.emit(Status.ERROR)
                status = Status.ERROR
                continue
            
            # Fetch all games in this round
            games = {}
            for game_num in range(1, len(round_data.pairings) + 1):
                game = fetch_game(source.tournament_id, round_num, game_num)
                if game and game.moves:
                    games[game_num] = game
            
            # Generate PGN for this round
            if not games:
                self.status_signal.emit(Status.ERROR)
                status = Status.ERROR
                continue
            
            pgn_content = generate_pgn_for_round(
                tournament, round_data, games, round_num
            )
            # Write PGN to file using source_index for consistent naming
            filename = source.get_filename(source_index)
            filepath = os.path.join(self.app_path, filename)
            
            try:
                with open(filepath, "w", encoding="utf-8") as f:
                    f.write(pgn_content)
            except Exception:
                self.status_signal.emit(Status.ERROR)
                status = Status.ERROR
    
    def get_filepaths(self) -> List[str]:
        """Get list of PGN file paths for this source type."""
        return [os.path.join(self.app_path, source.get_filename(idx))
                for idx, source in enumerate(self.sources) if source.is_valid]


# ---------------------------------------------------------
# SCAN PGN
# ---------------------------------------------------------

class Scan(QThread):
    """
    Continuously scans the combined PGN file for new games.
    Emits ClaimEntry objects to update the GUI.
    Uses GameQueue to ensure each finished game is analyzed only once.
    """

    __slots__ = ["filename", "claims_manager", "lock", "live_pgn_option", "stop_event", "game_queue"]

    add_entry_signal = pyqtSignal(object)   # emits ClaimEntry
    status_signal = pyqtSignal(Status)
    new_move_signal = pyqtSignal()
    game_queued_signal = pyqtSignal(object, str, str)  # game, declared_result, final_fen
    
    INTERVAL = 4

    def __init__(self, claims_manager: ClaimsManager, filename: str, lock: Lock,
                 live_pgn_option: QAction, stop_event: Event, game_queue: GameQueue = None):
        super().__init__()
        self.filename = filename
        self.claims_manager = claims_manager
        self.lock = lock
        self.live_pgn_option = live_pgn_option   # can be None
        self.stop_event = stop_event
        self.game_queue = game_queue or GameQueue()

    def run(self):
        last_size = 0

        while not self.stop_event.is_set():
            try:
                size_of_pgn = os.path.getsize(self.filename)
            except FileNotFoundError:
                size_of_pgn = 0

            if size_of_pgn != 0:
                self.status_signal.emit(Status.ACTIVE)
                self.new_move_signal.emit()
                self.check_pgn()

            self.status_signal.emit(Status.WAIT)
            last_size = size_of_pgn

            self.stop_event.wait(self.INTERVAL)

    def check_pgn(self):
        """
        Reads the PGN file and queues new finished games for analysis.
        Each game is queued only once using GameQueue tracking.
        """

        self.lock.acquire()
        try:
            with open(self.filename, "r", encoding="utf-8") as pgn:
                game_index = 0

                while not self.stop_event.is_set():
                    game = read_game(pgn)
                    if not game:
                        break

                    # ---------------------------------------------
                    # FIX: Live PGN optional
                    # ---------------------------------------------
                    if (
                        self.live_pgn_option
                        and self.live_pgn_option.isChecked()
                        and game.headers.get("Result") != "*"
                    ):
                        continue

                    if self.stop_event.is_set():
                        break
                    
                    # Use ClaimsManager for checking instead of old Claims class
                    entries, dont_check, _ = self.claims_manager.run_all_claims([game], None, game_index=game_index)

                    for entry in entries:
                        self.add_entry_signal.emit(entry)

                    # Check if game is finished and not yet queued/analyzed for mismatched result
                    result = game.headers.get("Result", "*")
                    if result != "*" and result not in ("*",):
                        game_id = "|".join([
                            game.headers.get("Event", ""),
                            game.headers.get("Site", ""),
                            game.headers.get("Date", ""),
                            game.headers.get("Round", ""),
                            game.headers.get("White", ""),
                            game.headers.get("Black", ""),
                        ])
                        
                        # Check if already queued or analyzed (using GameQueue tracking)
                        if not self.game_queue.is_queued(game_id):
                            # Get final position FEN
                            board = chess.Board()
                            for move in game.mainline_moves():
                                try:
                                    board.push(move)
                                except (ValueError, chess.InvalidMoveError):
                                    break
                            final_fen = board.fen()
                            
                            # Create analysis item and add to queue
                            analysis_item = GameAnalysisItem(game, result, final_fen)
                            
                            if not self.game_queue.put(analysis_item):
                                pass  # Game already in queue, skip

                    game_index += 1

        finally:
            self.lock.release()

    @staticmethod
    def is_file_updated(last_size: int, current_size: int):
        return current_size != 0 and last_size != current_size


# ---------------------------------------------------------
# STOP WORKERS
# ---------------------------------------------------------

class Stop(QThread):
    """Stops all running threads and resets the model."""

    enable_signal = pyqtSignal()
    disable_signal = pyqtSignal()

    __slots__ = ["stop_event", "make_pgn_worker", "scan_worker", "download_worker", "livechess_worker", "engine_worker", "game_queue"]

    def __init__(self, stop_event: Event, make_pgn_worker: Thread,
                 scan_worker: QThread, download_worker: QThread = None,
                 livechess_worker: QThread = None, engine_worker: QThread = None):
        super().__init__()
        self.stop_event = stop_event
        self.download_worker = download_worker
        self.livechess_worker = livechess_worker
        self.make_pgn_worker = make_pgn_worker
        self.scan_worker = scan_worker
        self.engine_worker = engine_worker
        self.game_queue = None

    def run(self):
        self.disable_signal.emit()
        self.stop_event.set()

        if self.download_worker:
            self.download_worker.wait()
        
        if self.livechess_worker:
            self.livechess_worker.wait()

        # Stop engine worker by sending poison pill and waiting
        if self.engine_worker and self.game_queue:
            try:
                self.game_queue.put(None)  # Poison pill
            except Exception:
                pass
            self.engine_worker.wait(5000)

        self.scan_worker.wait()
        self.make_pgn_worker.join()

        self.enable_signal.emit()


# ---------------------------------------------------------
# MAKE PGN
# ---------------------------------------------------------

class MakePgn(Thread):
    """
    Creates a combined PGN file from all available sources.
    This worker does NOT emit Qt signals (it is a plain Thread).
    Supports optional round range filtering for each source.
    """

    INTERVAL = 4
    __slots__ = ["filepaths", "stop_event", "is_running", "lock", "daemon", "filters", "source_value_map"]

    def __init__(self, filepaths: List[str], stop_event: Event = None, lock: Lock = None, filters: List[Any] = None, source_value_map: Dict[str, str] = None):
        super().__init__()
        self.filepaths = filepaths
        self.lock = lock
        self.stop_event = stop_event
        self.daemon = True
        self.filters = filters or []  # List of RoundRange filters
        self.source_value_map = source_value_map or {}  # Maps source value (URL) to filepath

        app_path = get_appdata_path()
        self.filename = os.path.join(app_path, "games.pgn")

    def run(self) -> None:
        if not self.stop_event:
            return self.make_pgn()

        while not self.stop_event.is_set():
            self.make_pgn()
            self.stop_event.wait(self.INTERVAL)

    def make_pgn(self):
        """
        Merges all PGN files into a single combined PGN.
        Applies round range filtering if filters are provided.
        Ensures proper separation between games.
        """
        import io
        from src.models.filters import RoundRange, parse_round_string
        
        data = b""
        
        # Build reverse mapping from filepath to source value for filter matching
        filepath_to_source_value = {}
        for source_value, mapped_filepath in self.source_value_map.items():
            normalized_mapped = mapped_filepath.replace("\\", "/")
            filepath_to_source_value[normalized_mapped] = source_value
        
        for filepath_index, filepath in enumerate(self.filepaths):
            # Find active filter for this source (if any) - match by source_value first, then fallback to source_id
            active_filter = None
            if self.filters:
                # Normalize the filepath for matching
                normalized_filepath = filepath.replace("\\", "/")
                
                # Get the source value (URL) for this filepath
                source_value_for_file = filepath_to_source_value.get(normalized_filepath, None)
                
                for f in self.filters:
                    f_source_value = getattr(f, 'source_value', None)
                    f_source_id = getattr(f, 'source_id', -1)
                    f_enabled = getattr(f, 'enabled', False)
                    
                    # Primary match: compare source_value with the source value for this filepath
                    if f_source_value is not None and source_value_for_file is not None:
                        normalized_filter_value = f_source_value.replace("\\", "/")
                        normalized_file_source_value = source_value_for_file.replace("\\", "/")
                        
                        # Direct match
                        if normalized_filter_value == normalized_file_source_value:
                            active_filter = f
                            break
                        
                        # For LiveChessCloud, also try matching by UUID fragment
                        # Extract UUID from filter value and file source value
                        if "livechesscloud" in normalized_file_source_value.lower():
                            # Get UUID from file source value (after #)
                            if "#" in normalized_file_source_value:
                                file_uuid = normalized_file_source_value.split("#")[-1].split("-")[0] if "-" in normalized_file_source_value.split("#")[-1] else normalized_file_source_value.split("#")[-1]
                            else:
                                file_uuid = None
                            
                            # Get UUID from filter value
                            if f_source_value and "#" in f_source_value:
                                filter_uuid = f_source_value.split("#")[-1].split("-")[0] if "-" in f_source_value.split("#")[-1] else f_source_value.split("#")[-1]
                            elif f_source_value and len(f_source_value) == 36 and "-" in f_source_value:  # UUID format
                                filter_uuid = f_source_value.split("-")[0]
                            else:
                                filter_uuid = None
                            
                            if file_uuid and filter_uuid and file_uuid == filter_uuid:
                                active_filter = f
                                break
                    
                    # Secondary match: compare source_value directly with filepath (for local files)
                    elif f_source_value is not None:
                        normalized_filter_value = f_source_value.replace("\\", "/")
                        
                        if normalized_filepath == normalized_filter_value:
                            active_filter = f
                            break
                    
                    # Fallback match: compare source_id with filepath_index (backward compatibility)
                    elif f_source_id == filepath_index and f_enabled:
                        active_filter = f
                        break
            
            try:
                # If no active filter, copy content binarily to preserve all data including clocks/EMTs
                if active_filter is None:
                    with open(filepath, "rb") as in_file:
                        content = in_file.read().strip()
                        if content:
                            data += b"\n\n" + content + b"\n\n"
                else:
                    # Filter is active - parse and filter games
                    with open(filepath, "r", encoding="utf-8") as in_file:
                        content = ""
                        
                        while True:
                            game = read_game(in_file)
                            if not game:
                                break
                            
                            # Check filter
                            round_str = game.headers.get("Round", "")
                            in_range = active_filter.is_game_in_range(round_str)
                            
                            if not in_range:
                                continue  # Skip this game
                            
                            # Serialize game preserving comments
                            pgn_io = io.StringIO()
                            
                            for tag, value in game.headers.items():
                                if value and str(value) != "None":
                                    pgn_io.write(f'[{tag} "{value}"]\n')
                            
                            pgn_io.write("\n")
                            
                            board = game.board()
                            for node in game.mainline():
                                if node.move:
                                    try:
                                        san = board.san(node.move)
                                        pgn_io.write(san + " ")
                                        board.push(node.move)
                                        
                                        if node.comment:
                                            pgn_io.write(f"{{{node.comment}}} ")
                                    except Exception:
                                        pgn_io.write(node.move.uci() + " ")
                            
                            result = game.headers.get("Result", "*")
                            if result and str(result) != "*":
                                pgn_io.write(f" {result}")
                            
                            pgn_io.write("\n\n")
                            content += pgn_io.getvalue()
                        
                        if content.strip():
                            data += content.encode("utf-8")
                            
            except FileNotFoundError:
                continue
            
            except Exception:
                continue

        # Truncate the file first to ensure clean state (handles case where data is empty)
        self.lock_file()
        try:
            with open(self.filename, "wb") as file:
                if data:
                    file.write(data)
                else:
                    # Explicitly truncate to ensure clean empty state
                    file.truncate(0)
        finally:
            self.release_file()

    def lock_file(self):
        if self.lock:
            self.lock.acquire()

    def release_file(self):
        if self.lock:
            self.lock.release()
