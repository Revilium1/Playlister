"""Playlister library: MARKLEFT, albums, database, player state."""

import os
import random
import re
import time
import json
import zipfile
import tempfile
import pygame
from mutagen.mp3 import MP3


# ============================================================
# CONSTANTS
# ============================================================

HEADER_START = "|====================|"


HEADER_END = "|--------------------|"


FOOTER_MARKER = "[footer]"


EOF_MARKER = "[eof]"


INNER_WIDTH = 20


FULL_WIDTH = 22


DATABASE_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "playlists.json")


REPEAT_OFF = "off"


REPEAT_PLAYLIST = "playlist"


REPEAT_TRACK = "track"


def format_time(seconds):
    """
    Convert seconds to MM:SS or H:MM:SS.
    """

    if seconds is None:
        return "unknown"

    seconds = max(
        0,
        int(seconds)
    )

    hours = seconds // 3600

    minutes = (
        seconds % 3600
    ) // 60

    secs = seconds % 60

    if hours:

        return (
            f"{hours}:"
            f"{minutes:02}:"
            f"{secs:02}"
        )

    return (
        f"{minutes:02}:"
        f"{secs:02}"
    )


# ============================================================
# MARKLEFT VALIDATION
# ============================================================

def validate_line(line):

    if len(line) != FULL_WIDTH:
        return False

    if line[0] != "|" or line[-1] != "|":
        return False

    try:

        line.encode("ascii")

    except UnicodeEncodeError:

        return False

    return True


def validate_markleft(path):

    try:

        with open(
            path,
            "rb"
        ) as f:

            raw = f.read()

    except FileNotFoundError:

        return False, "File not found"

    try:

        text = raw.decode("ascii")

    except UnicodeDecodeError:

        return False, "File is not ASCII"

    lines = text.splitlines()

    if len(lines) < 5:

        return False, "File too short"

    if lines[-1] != EOF_MARKER:

        return False, "Missing [eof]"

    if lines[-2].strip() != "":

        return False, (
            "Missing blank line before [eof]"
        )

    if lines[0] != HEADER_START:

        return False, (
            "Missing header start"
        )

    try:

        header_end = lines.index(
            HEADER_END
        )

    except ValueError:

        return False, (
            "Missing header end"
        )

    if header_end < 3:

        return False, (
            "Header must include TITLE "
            "and AUTHOR"
        )

    if not validate_line(lines[1]):

        return False, (
            "Invalid TITLE line"
        )

    if not validate_line(lines[2]):

        return False, (
            "Invalid AUTHOR line"
        )

    title = (
        lines[1][1:-1]
        .rstrip()
    )

    author = (
        lines[2][1:-1]
        .rstrip()
    )

    if not title:

        return False, "Missing TITLE"

    if not author.startswith(
        "AUTHOR="
    ):

        return False, (
            "Missing AUTHOR line"
        )

    in_footer = False

    for line in lines[1:-2]:

        if line == HEADER_END:
            continue

        if line.strip() == "":
            continue

        if line == FOOTER_MARKER:

            in_footer = True
            continue

        if not in_footer:

            if not validate_line(line):

                return False, (
                    f"Invalid line: {line}"
                )

            content = line[1:-1]

            if (
                content.rstrip().endswith(">")
                and content[-1] != ">"
            ):

                return False, (
                    "Continuation '>' must be "
                    f"last character: {line}"
                )

        else:

            if not (
                line.startswith("[")
                and line.endswith("]")
            ):

                return False, (
                    f"Invalid footer line: {line}"
                )

    return True, "Valid MARKLEFT file"


# ============================================================
# MARKLEFT PARSER
# ============================================================

def parse_markleft(path):

    valid, message = validate_markleft(
        path
    )

    if not valid:

        return None, message

    with open(
        path,
        "r",
        encoding="ascii"
    ) as f:

        lines = f.read().splitlines()

    title = ""
    author = ""

    body = []

    footer = {}

    in_header = False
    in_body = False
    in_footer = False

    body_buffer = ""

    for line in lines:

        if line == HEADER_START:

            in_header = True
            continue

        if line == HEADER_END:

            in_header = False
            in_body = True
            continue

        if line == FOOTER_MARKER:

            in_body = False
            in_footer = True

            if body_buffer:

                body.append(
                    body_buffer
                )

                body_buffer = ""

            continue

        if line == EOF_MARKER:
            break

        if line == "":
            continue

        if in_header:

            content = (
                line[1:-1]
                .rstrip()
            )

            if content.startswith(
                "AUTHOR="
            ):

                author = content[
                    len("AUTHOR="):
                ]

            else:

                title = content

        elif in_body:

            content = (
                line[1:-1]
                .rstrip()
            )

            if content.startswith("#"):
                continue

            if content.endswith(">"):

                body_buffer += (
                    content[:-1]
                )

            else:

                body_buffer += content

                body.append(
                    body_buffer
                )

                body_buffer = ""

        elif in_footer:

            if (
                line.startswith("[")
                and line.endswith("]")
            ):

                content = line[1:-1]

                if "=" in content:

                    key, value = (
                        content.split(
                            "=",
                            1
                        )
                    )

                    footer[
                        key.lower()
                    ] = value

                else:

                    footer[
                        content.lower()
                    ] = True

    return {
        "title": title,
        "author": author,
        "body": body,
        "footer": footer
    }, None


# ============================================================
# MP3 DISCOVERY
# ============================================================

def find_tracks(folder):

    tracks = []

    for filename in os.listdir(folder):

        match = re.fullmatch(
            r"(\d+)\.mp3",
            filename,
            re.IGNORECASE
        )

        if not match:
            continue

        number = int(
            match.group(1)
        )

        tracks.append(
            (
                number,
                filename
            )
        )

    tracks.sort(
        key=lambda item: item[0]
    )

    return tracks


# ============================================================
# ALBUM LOADING
# ============================================================

def load_album(zip_path):

    if not os.path.isfile(
        zip_path
    ):

        print(
            "ERROR: File not found."
        )

        return None

    if not zipfile.is_zipfile(
        zip_path
    ):

        print(
            "ERROR: File is not a valid ZIP archive."
        )

        return None

    temp_dir = (
        tempfile.TemporaryDirectory()
    )

    try:

        with zipfile.ZipFile(
            zip_path,
            "r"
        ) as archive:

            archive.extractall(
                temp_dir.name
            )

    except Exception as error:

        temp_dir.cleanup()

        print(
            "ERROR: Could not extract ZIP."
        )

        print(error)

        return None

    # --------------------------------------------------------
    # META.H39
    # --------------------------------------------------------

    meta_path = os.path.join(
        temp_dir.name,
        "meta.h39"
    )

    if not os.path.isfile(
        meta_path
    ):

        temp_dir.cleanup()

        print(
            "ERROR: ZIP is missing meta.h39."
        )

        return None

    metadata, error = parse_markleft(
        meta_path
    )

    if metadata is None:

        temp_dir.cleanup()

        print(
            "ERROR: Invalid meta.h39."
        )

        print(error)

        return None

    # --------------------------------------------------------
    # TRACKS
    # --------------------------------------------------------

    tracks = find_tracks(
        temp_dir.name
    )

    if not tracks:

        temp_dir.cleanup()

        print(
            "ERROR: No numbered MP3 files found."
        )

        return None

    return (
        temp_dir,
        metadata,
        tracks
    )


# ============================================================
# TRACK TITLE
# ============================================================

def get_track_metadata(path):
    """
    Read the MP3's embedded title and artist metadata.

    Missing metadata is displayed as "unknown".
    Broken/unreadable metadata is also treated as unknown.
    """

    try:

        audio = MP3(
            path
        )

        if audio.tags is None:
            return (
                "unknown",
                "unknown"
            )

        title_tag = audio.tags.get(
            "TIT2"
        )

        artist_tag = audio.tags.get(
            "TPE1"
        )

        title = (
            str(title_tag).strip()
            if title_tag is not None
            else ""
        )

        artist = (
            str(artist_tag).strip()
            if artist_tag is not None
            else ""
        )

        if not title:
            title = "unknown"

        if not artist:
            artist = "unknown"

        return (
            title,
            artist
        )

    except Exception:
        return (
            "unknown",
            "unknown"
        )


# ============================================================
# TRACK DURATION
# ============================================================

def get_track_duration(path):

    try:

        sound = pygame.mixer.Sound(
            path
        )

        duration = sound.get_length()

        del sound

        if duration > 0:

            return duration

    except pygame.error:

        pass

    return None


# ============================================================
# METADATA VALIDATION
# ============================================================

def validate_album_metadata(
    metadata,
    tracks
):

    warnings = []

    footer = metadata["footer"]

    songs = footer.get(
        "songs"
    )

    if songs is not None:

        try:

            expected = int(songs)

            if expected != len(tracks):

                warnings.append(
                    f"meta.h39 says "
                    f"{expected} songs, "
                    f"but the ZIP contains "
                    f"{len(tracks)} MP3 files."
                )

        except ValueError:

            warnings.append(
                "[songs=...] is not a "
                "valid number."
            )

    return warnings


# ============================================================
# PLAYLIST DATABASE
# ============================================================

def normalize_playlist_path(path):
    """
    Convert a playlist path to an absolute,
    normalized path.

    The database stores absolute paths so
    Playlister does not depend on the directory
    it was launched from.
    """

    return os.path.abspath(
        os.path.expanduser(
            path
        )
    )


def load_playlist_database():
    """Load playlists.json. A damaged file is set aside, not overwritten."""

    if not os.path.isfile(DATABASE_FILE):
        return []

    try:
        with open(DATABASE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        playlists = data["playlists"]
        if not isinstance(playlists, list):
            raise ValueError("playlists is not a list")
    except OSError:
        raise
    except (ValueError, KeyError, TypeError):
        backup = f"{DATABASE_FILE}.corrupt-{int(time.time())}"
        os.replace(DATABASE_FILE, backup)
        print(f"Library file was damaged. Saved as: {backup}")
        time.sleep(3)
        return []

    return [
        {"name": p["name"], "path": normalize_playlist_path(p["path"])}
        for p in playlists
        if isinstance(p, dict)
        and isinstance(p.get("name"), str)
        and isinstance(p.get("path"), str)
    ]


def save_playlist_database(
    playlists
):
    """
    Save playlists.json.

    The file is written through a temporary file
    first so an interrupted write is less likely
    to destroy the existing database.
    """

    data = {
        "playlists": playlists
    }

    temp_path = (
        DATABASE_FILE
        + ".tmp"
    )

    try:

        with open(
            temp_path,
            "w",
            encoding="utf-8"
        ) as f:

            json.dump(
                data,
                f,
                indent=4
            )

            f.write("\n")

        os.replace(
            temp_path,
            DATABASE_FILE
        )

        return True

    except OSError:

        try:

            if os.path.isfile(
                temp_path
            ):

                os.remove(
                    temp_path
                )

        except OSError:
            pass

        return False


def playlist_exists(path):
    """
    Check whether a ZIP is already stored
    in the playlist database.
    """

    normalized = normalize_playlist_path(
        path
    )

    playlists = load_playlist_database()

    for playlist in playlists:

        if os.path.normcase(
            playlist["path"]
        ) == os.path.normcase(
            normalized
        ):

            return True

    return False


def get_playlist_title(zip_path):
    """
    Read meta.h39 directly from a ZIP and return
    its MARKLEFT title.

    This is used when adding a playlist to the
    database, so the database name comes from
    the playlist metadata rather than from the
    ZIP filename.
    """

    if not os.path.isfile(
        zip_path
    ):

        return None, "File not found."

    if not zipfile.is_zipfile(
        zip_path
    ):

        return None, (
            "File is not a valid ZIP archive."
        )

    try:

        with zipfile.ZipFile(
            zip_path,
            "r"
        ) as archive:

            meta_name = None

            for name in archive.namelist():

                if name == "meta.h39":

                    meta_name = name
                    break

            if meta_name is None:

                return None, (
                    "ZIP is missing meta.h39."
                )

            raw = archive.read(
                meta_name
            )

    except Exception as error:

        return None, (
            f"Could not read ZIP: {error}"
        )

    try:

        text = raw.decode(
            "ascii"
        )

    except UnicodeDecodeError:

        return None, (
            "meta.h39 is not ASCII."
        )

    # --------------------------------------------------------
    # Parse metadata from memory.
    #
    # We use a temporary file so the normal MARKLEFT
    # validator/parser remains the single source of truth.
    # --------------------------------------------------------

    temp_dir = tempfile.TemporaryDirectory()

    try:

        meta_path = os.path.join(
            temp_dir.name,
            "meta.h39"
        )

        with open(
            meta_path,
            "w",
            encoding="ascii"
        ) as f:

            f.write(text)

        metadata, error = parse_markleft(
            meta_path
        )

        if metadata is None:

            return None, error

        title = metadata.get(
            "title",
            ""
        ).strip()

        if not title:

            return None, (
                "meta.h39 does not contain a title."
            )

        return title, None

    finally:

        temp_dir.cleanup()


def add_playlist_to_database(
    path,
    name=None
):
    """
    Add a playlist ZIP to playlists.json.

    If name is not supplied, the title is read
    from meta.h39.

    Returns:

        True, message

    or:

        False, message
    """

    path = normalize_playlist_path(
        path
    )

    playlists = load_playlist_database()

    # --------------------------------------------------------
    # DUPLICATE CHECK
    # --------------------------------------------------------

    for playlist in playlists:

        if os.path.normcase(
            playlist["path"]
        ) == os.path.normcase(
            path
        ):

            return False, (
                "This playlist is already "
                "in the library."
            )

    # --------------------------------------------------------
    # DETERMINE NAME FROM METADATA
    # --------------------------------------------------------

    if name is None:

        name, error = get_playlist_title(
            path
        )

        if name is None:

            return False, error

    name = str(name).strip()

    if not name:

        return False, (
            "Playlist has no usable title."
        )

    playlists.append(
        {
            "name": name,
            "path": path
        }
    )

    if not save_playlist_database(
        playlists
    ):

        return False, (
            "Could not save playlists.json."
        )

    return True, (
        f"Added '{name}' to the library."
    )


def remove_playlist_from_database(
    index
):
    """
    Remove one playlist from the database.

    IMPORTANT:
    This only removes the database entry.
    It NEVER deletes the ZIP file.
    """

    playlists = load_playlist_database()

    if (
        index < 0
        or index >= len(playlists)
    ):

        return False, (
            "Invalid playlist number."
        )

    removed = playlists.pop(
        index
    )

    if not save_playlist_database(
        playlists
    ):

        return False, (
            "Could not save playlists.json."
        )

    return True, removed


# ============================================================
# PLAYER STATE
# ============================================================

class PlayerState:

    def __init__(
        self,
        temp_dir,
        metadata,
        tracks
    ):

        self.temp_dir = temp_dir
        self.metadata = metadata
        self.tracks = tracks

        self.current_track = 0

        self.shuffle = False

        # When shuffle is enabled, this contains the actual
        # playback order as track indexes into self.tracks.
        self.shuffle_order = []

        self.shuffle_position = 0

        # Tracks that have actually been played in the current
        # shuffle session. The current track is included.
        # Previous uses this history instead of guessing from the
        # normal track numbering.
        self.shuffle_history = []
        self.shuffle_history_position = 0

        # Repeat mode:
        #   OFF       = stop when the playlist reaches its end
        #   PLAYLIST  = start the playlist over
        #   TRACK     = repeat the current track
        self.repeat_mode = REPEAT_OFF

        # Volume is stored as 0.0-1.0 for pygame.
        self.volume = 1.0
        pygame.mixer.music.set_volume(self.volume)

        self.paused = False

        self.duration = None

        self.track_title = "unknown"

        self.track_artist = "unknown"

        self.elapsed_before_pause = 0.0

        self.play_started_at = None

        self.last_render_second = -1

    # --------------------------------------------------------
    # CURRENT PATH
    # --------------------------------------------------------

    def current_path(self):

        _, filename = self.tracks[
            self.current_track
        ]

        return os.path.join(
            self.temp_dir.name,
            filename
        )

    # --------------------------------------------------------
    # CURRENT ELAPSED
    # --------------------------------------------------------

    def get_elapsed(self):

        if self.play_started_at is None:

            return self.elapsed_before_pause

        if self.paused:

            return self.elapsed_before_pause

        elapsed = (
            self.elapsed_before_pause
            + (
                time.monotonic()
                - self.play_started_at
            )
        )

        if self.duration is not None:

            elapsed = min(
                elapsed,
                self.duration
            )

        return elapsed

    # --------------------------------------------------------
    # RECORD SHUFFLE HISTORY
    # --------------------------------------------------------

    def record_shuffle_history(self):

        if not self.shuffle:
            return

        # If the user went backwards and then starts another track,
        # discard the abandoned future just like normal player history.
        if (
            self.shuffle_history
            and self.shuffle_history_position
            < len(self.shuffle_history) - 1
        ):

            self.shuffle_history = (
                self.shuffle_history[
                    :self.shuffle_history_position + 1
                ]
            )

        if (
            not self.shuffle_history
            or self.shuffle_history[-1] != self.current_track
        ):

            self.shuffle_history.append(
                self.current_track
            )

        self.shuffle_history_position = (
            len(self.shuffle_history) - 1
        )

    # --------------------------------------------------------
    # PLAY CURRENT
    # --------------------------------------------------------

    def play_current(self, record_history=True):

        path = self.current_path()

        try:

            pygame.mixer.music.load(
                path
            )

            pygame.mixer.music.play()

        except pygame.error as error:

            return False, str(error)

        self.duration = (
            get_track_duration(path)
        )

        (
            self.track_title,
            self.track_artist
        ) = get_track_metadata(
            path
        )

        self.elapsed_before_pause = 0.0

        self.play_started_at = (
            time.monotonic()
        )

        self.paused = False

        self.last_render_second = -1

        if record_history:
            self.record_shuffle_history()

        return True, None

    # --------------------------------------------------------
    # VOLUME
    # --------------------------------------------------------

    def set_volume(self, value):
        """Set volume, clamped to pygame's 0.0-1.0 range."""

        self.volume = max(
            0.0,
            min(
                1.0,
                float(value)
            )
        )

        pygame.mixer.music.set_volume(
            self.volume
        )

    def change_volume(self, amount):
        """Raise or lower volume by a normalized amount."""

        self.set_volume(
            self.volume + amount
        )

    def volume_percent(self):
        return int(
            round(
                self.volume * 100
            )
        )

    # --------------------------------------------------------
    # PAUSE
    # --------------------------------------------------------

    def pause(self):

        if self.paused:
            return

        self.elapsed_before_pause = (
            self.get_elapsed()
        )

        pygame.mixer.music.pause()

        self.paused = True

        self.play_started_at = None

    # --------------------------------------------------------
    # RESUME
    # --------------------------------------------------------

    def resume(self):

        if not self.paused:
            return

        pygame.mixer.music.unpause()

        self.play_started_at = (
            time.monotonic()
        )

        self.paused = False

    # --------------------------------------------------------
    # TOGGLE
    # --------------------------------------------------------

    def toggle_pause(self):

        if self.paused:

            self.resume()

        else:

            self.pause()

    # --------------------------------------------------------
    # SHUFFLE
    # --------------------------------------------------------

    def build_shuffle_order(self):

        self.shuffle_order = list(
            range(
                len(self.tracks)
            )
        )

        random.shuffle(
            self.shuffle_order
        )

        # Start the shuffled order at the currently playing
        # track, so enabling shuffle doesn't immediately jump.
        if self.shuffle_order:

            current_index = (
                self.shuffle_order.index(
                    self.current_track
                )
            )

            self.shuffle_order = (
                self.shuffle_order[
                    current_index:
                ]
                + self.shuffle_order[
                    :current_index
                ]
            )

        self.shuffle_position = 0

    def toggle_shuffle(self):

        self.shuffle = not self.shuffle

        if self.shuffle:

            self.build_shuffle_order()

            # Start a fresh history session with the track already
            # playing. No track is replayed just because shuffle was
            # enabled.
            self.shuffle_history = [
                self.current_track
            ]

            self.shuffle_history_position = 0

        else:

            self.shuffle_order = []

            self.shuffle_position = 0

            self.shuffle_history = []

            self.shuffle_history_position = 0

        return self.shuffle

    # --------------------------------------------------------
    # REPEAT
    # --------------------------------------------------------

    def toggle_repeat(self):

        modes = (
            REPEAT_OFF,
            REPEAT_PLAYLIST,
            REPEAT_TRACK
        )

        current_index = modes.index(
            self.repeat_mode
        )

        self.repeat_mode = modes[
            (current_index + 1) % len(modes)
        ]

        return self.repeat_mode

    def repeat_current_track(self):

        return self.play_current()

    # --------------------------------------------------------
    # NEXT
    # --------------------------------------------------------

    def next_track(self):
        # After going back in shuffle mode, move forward through history first.
        if (self.shuffle
                and self.shuffle_history_position < len(self.shuffle_history) - 1):
            self.shuffle_history_position += 1
            self.current_track = self.shuffle_history[self.shuffle_history_position]
            return self.play_current(record_history=False)

        shuffled = self.shuffle and self.shuffle_order
        position = (self.shuffle_position if shuffled else self.current_track) + 1

        if position >= len(self.tracks):
            if self.repeat_mode != REPEAT_PLAYLIST:
                return False, "END_OF_PLAYLIST"
            position = 0

        if shuffled:
            self.shuffle_position = position
            self.current_track = self.shuffle_order[position]
        else:
            self.current_track = position

        return self.play_current()

    # --------------------------------------------------------
    # PREVIOUS
    # --------------------------------------------------------

    def previous_track(self):

        if self.shuffle and self.shuffle_history:

            if self.shuffle_history_position > 0:

                self.shuffle_history_position -= 1

                self.current_track = (
                    self.shuffle_history[
                        self.shuffle_history_position
                    ]
                )

                return self.play_current(
                    record_history=False
                )

            # Already at the beginning of shuffle history. Restart
            # the current track rather than inventing another history
            # entry or jumping to a numbered predecessor.
            return self.play_current(
                record_history=False
            )

        self.current_track -= 1

        if self.current_track < 0:

            self.current_track = (
                len(self.tracks) - 1
            )

        return self.play_current()

    def seek(self, offset):
        """Jump forwards or backwards by offset seconds."""

        target = self.get_elapsed() + offset

        if self.duration is not None:
            target = min(target, self.duration - 1)

        target = max(0.0, target)

        try:
            pygame.mixer.music.play(start=target)
        except pygame.error as error:
            return False, str(error)

        self.elapsed_before_pause = target

        if self.paused:
            pygame.mixer.music.pause()
            self.play_started_at = None
        else:
            self.play_started_at = time.monotonic()

        return True, None
