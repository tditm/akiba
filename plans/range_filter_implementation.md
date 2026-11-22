# Range Filter Implementation Plan

## Problem Statement

The user wants to implement range filtering for PGN sources so that only games within the specified round/board range are included in the combined `games.pgn` file. Previous work was done in `local/range/` folder but the logic didn't work correctly. The goal is to implement this feature without breaking existing functionality.

## Analysis of Previous Work (local/range/)

### What Was Implemented Correctly

1. **UI Components** (`views/filter_dialog.py`, `views/dialog_view.py`)
   - Filter dialog with per-source checkboxes and spinboxes
   - Source info display showing available round ranges
   - Clean separation between enabled/disabled filters

2. **Data Model** (`models/filters.py`)
   - `RoundRange` dataclass with proper `is_game_in_range()` method
   - `SourceRangeInfo` for displaying source metadata
   - `parse_round_string()` helper function

3. **Worker Logic** (`models/workers.py:MakePgn`)
   - Modified `MakePgn` class accepts `filters` parameter
   - Iterates through games and applies filter check
   - Only includes games that pass the filter

### What Didn't Work (Root Cause Analysis)

The main issue was likely in **filter-source mapping**:

1. In [`local/range/controllers.py:948`](local/range/controllers.py:948), `MakePgn` tries to match filters by `source_id`:
   ```python
   for f in self.filters:
       if hasattr(f, 'source_id') and getattr(f, 'source_id', -1) == filepath_index:
   ```

2. The problem: `filepath_index` is the index in the `filepaths` list, but sources can be invalid/empty, causing a mismatch between source position and file position.

3. Additionally, the filter was being applied per-filepath, but the mapping between sources and filepaths isn't 1:1 when some sources are invalid.

## Proposed Solution

### Architecture Overview

```mermaid
flowchart TD
    A[User Opens Sources Dialog] --> B[Click Apply]
    B --> C{Fetch Range Info}
    C --> D[Display Source Ranges]
    D --> E[User Clicks Filters Button]
    E --> F[RangeFilterDialog Shows]
    F --> G[User Configures Filters]
    G --> H[Save to sources.json]
    H --> I[MakePgn Worker Loads Filters]
    I --> J{For Each Source File}
    J --> K[Load Filter for This Source]
    K --> L{Game in Range?}
    L -->|Yes| M[Include Game]
    L -->|No| N[Skip Game]
    M --> O[Write to games.pgn]
```

### Key Design Decisions

1. **Filter Identification**: Use source index (position in sources list) as the stable identifier, NOT filepath index. This ensures filters persist correctly even if some sources become invalid.

2. **Minimal Changes**: Only modify the `MakePgn` class to accept and apply filters. All other scanning/analysis logic remains unchanged.

3. **Backward Compatibility**: When no filters are configured (or filter is disabled), all games are included - same behavior as before.

4. **Persistence**: Store filter configuration in `sources.json` alongside source configuration.

## Implementation Steps

### Step 1: Create Filter Data Model (`src/models/filters.py`)

Create new file with:
- `parse_round_string()` function to parse "2.15" format
- `RoundRange` dataclass with `is_game_in_range()` method
- `SourceRangeInfo` dataclass for displaying source metadata

### Step 2: Modify MakePgn Worker (`src/models/workers.py`)

Update the [`MakePgn`](src/models/workers.py:689) class:

```python
def __init__(self, filepaths: List[str], stop_event: Event = None, lock: Lock = None, filters: List[Any] = None):
    # ... existing code ...
    self.filters = filters or []

def make_pgn(self):
    """Merges PGN files with optional range filtering."""
    import io
    from src.models.filters import RoundRange
    
    for filepath_index, filepath in enumerate(self.filepaths):
        # Find filter for this source by matching index
        active_filter = None
        for f in self.filters:
            if getattr(f, 'source_id', -1) == filepath_index and getattr(f, 'enabled', False):
                active_filter = f
                break
        
        with open(filepath, "r") as in_file:
            while True:
                game = read_game(in_file)
                if not game:
                    break
                
                # Apply filter check
                if active_filter:
                    round_str = game.headers.get("Round", "")
                    if not active_filter.is_game_in_range(round_str):
                        continue  # Skip this game
                
                # Serialize and add to output
                # ... existing serialization code ...
```

### Step 3: Add SourceDialogController (`src/controllers.py`)

Add new class after `ChessClaimController`:

```python
class SourceDialogController:
    def __init__(self):
        self.filters = []  # List of RoundRange objects
        self.sources_range_info = []  # Cached range info
        
    def load_filters_from_sources_json(self) -> List[RoundRange]:
        """Load filters from sources.json."""
        # Read sources.json and reconstruct RoundRange objects
        
    def save_sources(self, filters=None):
        """Save sources with filter data to sources.json."""
        # Include filter fields in JSON output
```

### Step 4: Update Controller Worker Startup (`src/controllers.py`)

Modify [`ChessClaimController.start_make_png_worker()`](src/controllers.py:872):

```python
def start_make_png_worker(self, lock: Lock) -> None:
    filepaths = self.sources_dialog.get_filepath_list()
    
    # Load filters from sources.json
    filters = self.sources_dialog.load_filters_from_sources_json()
    
    # Run synchronously first
    make_pgn_sync = MakePgn(filepaths, None, lock, filters)
    make_pgn_sync.make_pgn()
    
    # Then start background worker
    self.make_pgn_worker = MakePgn(filepaths, self.stop_event, lock, filters)
    self.make_pgn_worker.start()
```

### Step 5: Create Filter Dialog UI (`src/views/filter_dialog.py`)

Create `RangeFilterDialog` class that:
- Shows source range information
- Provides checkboxes to enable/disable filtering per source
- Provides spinboxes for min/max round and board
- Returns list of configured `RoundRange` objects

### Step 6: Update Sources Dialog (`src/views/dialog_view.py`)

Add "Filters" button to [`AddSourceDialog`](src/views/dialog_view.py:14):

```python
def set_gui(self):
    # ... existing code ...
    
    # Add Filters button
    filters_button = QPushButton("Filters")
    filters_button.clicked.connect(self.controller.on_filters_button_clicked)
    # Add to layout
```

### Step 7: Wire Everything Together (`src/controllers.py`)

Add methods to `SourceDialogController`:
- `on_filters_button_clicked()` - Opens filter dialog
- `on_apply_button_clicked()` - Fetches range info and caches it
- Integration with main controller via `sources_dialog` reference

## Data Flow Diagram

```mermaid
sequenceDiagram
    participant User
    participant SourcesDialog as Sources Dialog
    participant FilterDialog as Filter Dialog
    participant Controller as SourceDialogController
    participant MakePgn as MakePgn Worker
    participant Storage as sources.json
    
    User->>SourcesDialog: Click Apply
    SourcesDialog->>Controller: on_apply_button_clicked()
    Controller->>Controller: Fetch range info for each source
    Controller->>Storage: Save sources (without filters)
    
    User->>SourcesDialog: Click Filters
    SourcesDialog->>FilterDialog: Show with range info
    FilterDialog->>User: Configure filters
    User->>FilterDialog: OK
    FilterDialog->>Controller: Return filters list
    Controller->>Storage: Save sources WITH filters
    
    Note over MakePgn,Storage: Later - Start scanning
    MakePgn->>Storage: Load filters from sources.json
    MakePgn->>MakePgn: For each source file
    alt Filter enabled for this source
        MakePgn->>MakePgn: Check if game in range
        alt Game in range
            MakePgn->>MakePgn: Include game
        else Game out of range
            MakePgn->>MakePgn: Skip game
        end
    else No filter
        MakePgn->>MakePgn: Include all games
    end
```

## Files to Modify/Create

| File | Action | Description |
|------|--------|-------------|
| `src/models/filters.py` | Create | New module with RoundRange and helper functions |
| `src/models/workers.py` | Modify | Update MakePgn class to accept and apply filters |
| `src/controllers.py` | Modify | Add SourceDialogController class and update worker startup |
| `src/views/filter_dialog.py` | Create | Filter configuration dialog UI |
| `src/views/dialog_view.py` | Modify | Add Filters button to AddSourceDialog |

## Testing Checklist

- [ ] No filters configured → All games included (backward compatibility)
- [ ] Filter disabled for source → All games from that source included
- [ ] Filter enabled with min/max → Only games in range included
- [ ] Multiple sources with different filters → Each filtered independently
- [ ] Save/Reload → Filters persist correctly across restarts
- [ ] Add/remove sources → Filters re-indexed correctly

## Risk Mitigation

1. **Backward Compatibility**: When `filters` is empty or filter is disabled, behavior is identical to before - all games included.

2. **Minimal Changes**: Only the `MakePgn` class is modified for filtering logic. The `Scan` worker and all analysis code remain unchanged.

3. **Stable Identification**: Using source index (not filepath index) ensures filters stay with their sources even if some become invalid.

4. **Graceful Degradation**: If filter loading fails, fall back to empty filters (include all games).
