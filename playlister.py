# ============================================================
# PLAYLISTER
# Standalone MARKLEFT-compatible playlist player
#
# ZIP structure:
#
#   album.zip
#   ├── 1.mp3
#   ├── 2.mp3
#   ├── 3.mp3
#   └── meta.h39
#
# meta.h39:
#
#   |====================|
#   |MY AWESOME ALBUM    |
#   |AUTHOR=human39      |
#   |--------------------|
#   |Album description   |
#
#   [footer]
#   [mlfver=1.3.0]
#   [songs=3]
#   [runtime=12:45]
#
#   [eof]
#
# Dependencies:
#   pip install pygame mutagen
#
# Playlist database:
#
#   playlists.json
#
# Database format:
#
#   {
#       "playlists": [
#           {
#               "name": "My Playlist",
#               "path": "C:/Music/my_playlist.zip"
#           }
#       ]
#   }
#
# ============================================================

import os
import random
import re
import sys
import time
import json
import zipfile
import tempfile

import pygame
from mutagen.mp3 import MP3


# ============================================================
# WINDOWS / UNIX KEYBOARD SUPPORT
# ============================================================

if os.name == "nt":
    import msvcrt
else:
    import select
    import termios
    import tty


# ============================================================
# CONSTANTS
# ============================================================

HEADER_START = "|====================|"
HEADER_END = "|--------------------|"
FOOTER_MARKER = "[footer]"
EOF_MARKER = "[eof]"

INNER_WIDTH = 20
FULL_WIDTH = 22

SCREEN_WIDTH = 60

DATABASE_FILE = "playlists.json"

REPEAT_OFF = "off"
REPEAT_PLAYLIST = "playlist"
REPEAT_TRACK = "track"


# ============================================================
# TERMINAL
# ============================================================

def enable_ansi():
    """
    Enable ANSI escape codes on Windows where possible.
    """

    if os.name != "nt":
        return

    try:

        import ctypes

        kernel32 = ctypes.windll.kernel32

        handle = kernel32.GetStdHandle(-11)

        mode = ctypes.c_uint32()

        if kernel32.GetConsoleMode(
            handle,
            ctypes.byref(mode)
        ):

            ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004

            kernel32.SetConsoleMode(
                handle,
                mode.value
                | ENABLE_VIRTUAL_TERMINAL_PROCESSING
            )

    except Exception:
        pass


def clear_screen():
    """
    Clear the terminal.
    """

    print(
        "\033[2J\033[H",
        end="",
        flush=True
    )


def move_home():
    """
    Move cursor to the top-left without clearing.
    """

    print(
        "\033[H",
        end="",
        flush=True
    )


def hide_cursor():

    print(
        "\033[?25l",
        end="",
        flush=True
    )


def show_cursor():

    print(
        "\033[?25h",
        end="",
        flush=True
    )


# ============================================================
# KEYBOARD
# ============================================================

_unix_old_terminal = None


def setup_keyboard():

    global _unix_old_terminal

    if os.name != "nt":

        _unix_old_terminal = termios.tcgetattr(
            sys.stdin
        )

        tty.setcbreak(
            sys.stdin.fileno()
        )


def restore_keyboard():

    global _unix_old_terminal

    if (
        os.name != "nt"
        and _unix_old_terminal is not None
    ):

        termios.tcsetattr(
            sys.stdin,
            termios.TCSADRAIN,
            _unix_old_terminal
        )

        _unix_old_terminal = None


def get_key():
    """
    Return one key immediately.

    Returns None when no key is available.
    """

    if os.name == "nt":

        if not msvcrt.kbhit():
            return None

        key = msvcrt.getwch()

        # Windows special keys arrive as two characters.
        if key in ("\x00", "\xe0"):

            if msvcrt.kbhit():
                msvcrt.getwch()

            return None

        return key

    else:

        readable, _, _ = select.select(
            [sys.stdin],
            [],
            [],
            0
        )

        if readable:
            return sys.stdin.read(1)

        return None


# ============================================================
# GENERAL HELPERS
# ============================================================

def pause():

    restore_keyboard()

    try:

        input(
            "\nPress Enter to continue..."
        )

    finally:

        setup_keyboard()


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


def make_ticker(
    elapsed,
    duration,
    width=40
):
    """
    Create the playback ticker.

    Example:

    00:29 -----------|---------------- 04:16
    """

    elapsed_text = format_time(
        elapsed
    )

    if (
        duration is None
        or duration <= 0
    ):

        return (
            f"{elapsed_text} "
            + "-" * width
            + " unknown length"
        )

    duration_text = format_time(
        duration
    )

    position = int(
        (elapsed / duration)
        * width
    )

    position = max(
        0,
        min(
            width - 1,
            position
        )
    )

    bar = (
        "-"
        * position
        + "|"
        + "-"
        * (
            width
            - position
            - 1
        )
    )

    return (
        f"{elapsed_text} "
        f"{bar} "
        f"{duration_text}"
    )


def terminal_line(text=""):
    """
    Pad a line so old terminal content does not remain.
    """

    text = str(text)

    if len(text) < SCREEN_WIDTH:

        text += (
            " "
            * (
                SCREEN_WIDTH
                - len(text)
            )
        )

    return text[:SCREEN_WIDTH]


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
# ALBUM INFO
# ============================================================

def draw_album_info(
    metadata,
    tracks
):

    clear_screen()

    title = metadata["title"]
    author = metadata["author"]

    body = metadata["body"]
    footer = metadata["footer"]

    print("=" * SCREEN_WIDTH)

    print(
        title.center(
            SCREEN_WIDTH
        )
    )

    print("=" * SCREEN_WIDTH)

    print()

    print(
        terminal_line(
            f"Author : {author}"
        )
    )

    print(
        terminal_line(
            f"Tracks : {len(tracks)}"
        )
    )

    runtime = footer.get(
        "runtime"
    )

    if runtime:

        print(
            terminal_line(
                f"Runtime: {runtime}"
            )
        )

    print()

    if body:

        print(
            terminal_line(
                "DESCRIPTION"
            )
        )

        print(
            terminal_line(
                "-" * 50
            )
        )

        for line in body:

            print(
                terminal_line(line)
            )

    warnings = validate_album_metadata(
        metadata,
        tracks
    )

    if warnings:

        print()

        print(
            terminal_line(
                "WARNINGS"
            )
        )

        print(
            terminal_line(
                "-" * 50
            )
        )

        for warning in warnings:

            print(
                terminal_line(
                    "! " + warning
                )
            )

    print()

    print(
        terminal_line(
            "Press B or Enter to return."
        )
    )


def album_info_screen(
    metadata,
    tracks
):

    draw_album_info(
        metadata,
        tracks
    )

    while True:

        key = get_key()

        if key is None:

            time.sleep(0.05)
            continue

        key = key.lower()

        if key in (
            "b",
            "\r",
            "\n",
            "q"
        ):

            return


# ============================================================
# TRACK LIST
# ============================================================

def draw_track_list(
    player
):

    clear_screen()

    print("=" * SCREEN_WIDTH)

    print(
        "TRACK LIST".center(
            SCREEN_WIDTH
        )
    )

    print("=" * SCREEN_WIDTH)

    print()

    if player.shuffle and player.shuffle_order:

        display_order = (
            player.shuffle_order
        )

        current_position = (
            player.shuffle_position
        )

    else:

        display_order = list(
            range(
                len(player.tracks)
            )
        )

        current_position = (
            player.current_track
        )

    for position, track_index in enumerate(
        display_order
    ):

        _, filename = player.tracks[
            track_index
        ]

        if position == current_position:

            marker = (
                "  <--- NOW PLAYING"
            )

        else:

            marker = ""

        path = os.path.join(
            player.temp_dir.name,
            filename
        )

        title, _ = get_track_metadata(
            path
        )

        # Keep the filename as a useful fallback when the
        # MP3 has no embedded title.
        display_name = (
            title
            if title != "unknown"
            else filename
        )

        print(
            terminal_line(
                f"{position + 1:03}  "
                f"{display_name}"
                f"{marker}"
            )
        )

    print()

    print(
        terminal_line(
            "Press B or Enter to return."
        )
    )


def track_list_screen(
    player
):

    draw_track_list(
        player
    )

    while True:

        key = get_key()

        if key is None:

            time.sleep(0.05)
            continue

        key = key.lower()

        if key in (
            "b",
            "\r",
            "\n",
            "q"
        ):

            return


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
    """
    Load playlists.json.

    Expected format:

    {
        "playlists": [
            {
                "name": "My Playlist",
                "path": "C:/Music/my_playlist.zip"
            }
        ]
    }

    Invalid entries are ignored.
    """

    if not os.path.isfile(
        DATABASE_FILE
    ):

        return []

    try:

        with open(
            DATABASE_FILE,
            "r",
            encoding="utf-8"
        ) as f:

            data = json.load(f)

    except (
        OSError,
        json.JSONDecodeError
    ):

        return []

    if not isinstance(
        data,
        dict
    ):

        return []

    playlists = data.get(
        "playlists",
        []
    )

    if not isinstance(
        playlists,
        list
    ):

        return []

    valid_playlists = []

    for playlist in playlists:

        if not isinstance(
            playlist,
            dict
        ):

            continue

        name = playlist.get(
            "name"
        )

        path = playlist.get(
            "path"
        )

        if not isinstance(
            name,
            str
        ):

            continue

        if not isinstance(
            path,
            str
        ):

            continue

        valid_playlists.append(
            {
                "name": name,
                "path": normalize_playlist_path(
                    path
                )
            }
        )

    return valid_playlists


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

                if os.path.basename(
                    name
                ).lower() == "meta.h39":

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
# RELOCATE MISSING PLAYLIST
# ============================================================

def relocate_playlist_screen():
    """
    Relocate one missing playlist without moving or deleting
    the actual ZIP file.

    Only the stored path in playlists.json is changed.
    """

    playlists = load_playlist_database()

    clear_screen()

    print("=" * SCREEN_WIDTH)

    print(
        "RELOCATE PLAYLIST".center(
            SCREEN_WIDTH
        )
    )

    print("=" * SCREEN_WIDTH)
    print()

    if not playlists:

        print(
            terminal_line(
                "No playlists are stored in the library."
            )
        )

        print()
        print(
            terminal_line(
                "Press B or Enter to return."
            )
        )

        while True:

            key = get_key()

            if key is None:
                time.sleep(0.05)
                continue

            if key.lower() in (
                "b",
                "q",
                "\r",
                "\n"
            ):
                return

    # --------------------------------------------------------
    # SHOW PLAYLISTS
    # --------------------------------------------------------

    for index, playlist in enumerate(playlists):

        if os.path.isfile(playlist["path"]):
            status = "OK"
        else:
            status = "MISSING"

        print(
            terminal_line(
                f"{index + 1:03}. "
                f"{playlist['name']} "
                f"[{status}]"
            )
        )

    print()

    print(
        terminal_line(
            "Enter the number of the missing playlist."
        )
    )

    print(
        terminal_line(
            "Press B to cancel."
        )
    )

    print()

    number_buffer = ""

    while True:

        key = get_key()

        if key is None:
            time.sleep(0.05)
            continue

        if key.lower() in (
            "b",
            "q"
        ):
            return

        if key.isdigit():

            number_buffer += key

            print(
                "\r"
                + terminal_line(
                    "Select: " + number_buffer
                ),
                end="",
                flush=True
            )

            continue

        if key not in ("\r", "\n"):
            continue

        if not number_buffer:
            continue

        try:
            number = int(number_buffer)
        except ValueError:
            number_buffer = ""
            continue

        index = number - 1

        if index < 0 or index >= len(playlists):

            print()
            print(
                terminal_line(
                    "Invalid playlist number."
                )
            )
            time.sleep(1)
            return relocate_playlist_screen()

        playlist = playlists[index]

        if os.path.isfile(playlist["path"]):

            clear_screen()

            print("=" * SCREEN_WIDTH)

            print(
                "PLAYLIST IS NOT MISSING".center(
                    SCREEN_WIDTH
                )
            )

            print("=" * SCREEN_WIDTH)
            print()

            print(
                terminal_line(
                    f"Playlist: {playlist['name']}"
                )
            )

            print()

            print(
                terminal_line(
                    "That playlist's stored ZIP still exists."
                )
            )

            print()
            print(
                terminal_line(
                    "Relocation is only for missing files."
                )
            )

            print()
            print(
                terminal_line(
                    "Press B or Enter to return."
                )
            )

            while True:

                confirm = get_key()

                if confirm is None:
                    time.sleep(0.05)
                    continue

                if confirm.lower() in (
                    "b",
                    "q",
                    "\r",
                    "\n"
                ):
                    return

        old_path = playlist["path"]

        clear_screen()

        print("=" * SCREEN_WIDTH)

        print(
            "RELOCATE PLAYLIST".center(
                SCREEN_WIDTH
            )
        )

        print("=" * SCREEN_WIDTH)
        print()

        print(
            terminal_line(
                f"Playlist: {playlist['name']}"
            )
        )

        print(
            terminal_line(
                f"Old path: {old_path}"
            )
        )

        print()

        print(
            terminal_line(
                "Enter the new ZIP file path."
            )
        )

        restore_keyboard()

        try:
            new_path = input("> ").strip().strip('"')
        finally:
            setup_keyboard()

        if not new_path:
            return

        new_path = normalize_playlist_path(
            new_path
        )

        # ----------------------------------------------------
        # VALIDATE NEW PATH
        # ----------------------------------------------------

        if not os.path.isfile(new_path):

            clear_screen()

            print("=" * SCREEN_WIDTH)
            print(
                "RELOCATION FAILED".center(
                    SCREEN_WIDTH
                )
            )
            print("=" * SCREEN_WIDTH)
            print()

            print(
                terminal_line(
                    "That file does not exist."
                )
            )

            print()
            print(
                terminal_line(
                    "The library was not changed."
                )
            )

            print()
            print(
                terminal_line(
                    "Press B or Enter to return."
                )
            )

            while True:

                confirm = get_key()

                if confirm is None:
                    time.sleep(0.05)
                    continue

                if confirm.lower() in (
                    "b",
                    "q",
                    "\r",
                    "\n"
                ):
                    return

        if not zipfile.is_zipfile(new_path):

            clear_screen()

            print("=" * SCREEN_WIDTH)
            print(
                "RELOCATION FAILED".center(
                    SCREEN_WIDTH
                )
            )
            print("=" * SCREEN_WIDTH)
            print()

            print(
                terminal_line(
                    "The selected file is not a valid ZIP archive."
                )
            )

            print()
            print(
                terminal_line(
                    "The library was not changed."
                )
            )

            print()
            print(
                terminal_line(
                    "Press B or Enter to return."
                )
            )

            while True:

                confirm = get_key()

                if confirm is None:
                    time.sleep(0.05)
                    continue

                if confirm.lower() in (
                    "b",
                    "q",
                    "\r",
                    "\n"
                ):
                    return

        # ----------------------------------------------------
        # VERIFY PLAYLIST METADATA
        # ----------------------------------------------------

        new_title, error = get_playlist_title(
            new_path
        )

        if new_title is None:

            clear_screen()

            print("=" * SCREEN_WIDTH)
            print(
                "RELOCATION FAILED".center(
                    SCREEN_WIDTH
                )
            )
            print("=" * SCREEN_WIDTH)
            print()

            print(
                terminal_line(
                    f"Could not validate the playlist: {error}"
                )
            )

            print()
            print(
                terminal_line(
                    "The library was not changed."
                )
            )

            print()
            print(
                terminal_line(
                    "Press B or Enter to return."
                )
            )

            while True:

                confirm = get_key()

                if confirm is None:
                    time.sleep(0.05)
                    continue

                if confirm.lower() in (
                    "b",
                    "q",
                    "\r",
                    "\n"
                ):
                    return

        if new_title.strip() != playlist["name"].strip():

            clear_screen()

            print("=" * SCREEN_WIDTH)
            print(
                "RELOCATION FAILED".center(
                    SCREEN_WIDTH
                )
            )
            print("=" * SCREEN_WIDTH)
            print()

            print(
                terminal_line(
                    "The selected ZIP belongs to a different playlist."
                )
            )

            print()

            print(
                terminal_line(
                    f"Expected: {playlist['name']}"
                )
            )

            print(
                terminal_line(
                    f"Found:    {new_title}"
                )
            )

            print()
            print(
                terminal_line(
                    "The library was not changed."
                )
            )

            print()
            print(
                terminal_line(
                    "Press B or Enter to return."
                )
            )

            while True:

                confirm = get_key()

                if confirm is None:
                    time.sleep(0.05)
                    continue

                if confirm.lower() in (
                    "b",
                    "q",
                    "\r",
                    "\n"
                ):
                    return

        # ----------------------------------------------------
        # UPDATE DATABASE ONLY
        # ----------------------------------------------------

        old_database_path = playlist["path"]
        playlist["path"] = new_path

        if not save_playlist_database(
            playlists
        ):

            playlist["path"] = old_database_path

            clear_screen()

            print("=" * SCREEN_WIDTH)
            print(
                "RELOCATION FAILED".center(
                    SCREEN_WIDTH
                )
            )
            print("=" * SCREEN_WIDTH)
            print()

            print(
                terminal_line(
                    "Could not save playlists.json."
                )
            )

            print()
            print(
                terminal_line(
                    "The library was not changed."
                )
            )

            print()
            print(
                terminal_line(
                    "The ZIP file was not moved or deleted."
                )
            )

            print()
            print(
                terminal_line(
                    "Press B or Enter to return."
                )
            )

            while True:

                confirm = get_key()

                if confirm is None:
                    time.sleep(0.05)
                    continue

                if confirm.lower() in (
                    "b",
                    "q",
                    "\r",
                    "\n"
                ):
                    return

        clear_screen()

        print("=" * SCREEN_WIDTH)
        print(
            "PLAYLIST RELOCATED".center(
                SCREEN_WIDTH
            )
        )
        print("=" * SCREEN_WIDTH)
        print()

        print(
            terminal_line(
                f"Playlist: {playlist['name']}"
            )
        )

        print()

        print(
            terminal_line(
                f"Old path: {old_path}"
            )
        )

        print(
            terminal_line(
                f"New path: {new_path}"
            )
        )

        print()

        print(
            terminal_line(
                "The library entry was updated."
            )
        )

        print(
            terminal_line(
                "The ZIP file was not moved or deleted."
            )
        )

        print()

        print(
            terminal_line(
                "Press B or Enter to return."
            )
        )

        while True:

            confirm = get_key()

            if confirm is None:
                time.sleep(0.05)
                continue

            if confirm.lower() in (
                "b",
                "q",
                "\r",
                "\n"
            ):
                return


# ============================================================
# CHOOSE PLAYLIST FROM DATABASE
# ============================================================

def choose_playlist_from_database():
    """
    Show playlists stored in playlists.json.

    Returns a playlist dictionary,
    or None when returning.
    """

    playlists = (
        load_playlist_database()
    )

    clear_screen()

    print("=" * SCREEN_WIDTH)

    print(
        "PLAYLIST DATABASE".center(
            SCREEN_WIDTH
        )
    )

    print("=" * SCREEN_WIDTH)

    print()

    if not playlists:

        print(
            terminal_line(
                "No playlists are stored "
                "in the database."
            )
        )

        print()

        print(
            terminal_line(
                f"Database: {DATABASE_FILE}"
            )
        )

        print()

        print(
            terminal_line(
                "Press B or Enter to return."
            )
        )

        while True:

            key = get_key()

            if key is None:

                time.sleep(0.05)
                continue

            if key.lower() in (
                "b",
                "\r",
                "\n",
                "q"
            ):

                return None

    # --------------------------------------------------------
    # LIBRARY SUMMARY
    # --------------------------------------------------------

    missing_count = sum(
        1
        for playlist in playlists
        if not os.path.isfile(playlist["path"])
    )

    available_count = (
        len(playlists) - missing_count
    )

    print(
        terminal_line(
            f"Playlists: {len(playlists)}  "
            f"Available: {available_count}  "
            f"Missing: {missing_count}"
        )
    )

    print()

    # --------------------------------------------------------
    # DISPLAY DATABASE
    # --------------------------------------------------------

    for index, playlist in enumerate(
        playlists
    ):

        path = playlist["path"]

        if os.path.isfile(path):

            status = "OK"

        else:

            status = "MISSING"

        print(
            terminal_line(
                f"{index + 1:03}. "
                f"{playlist['name']} "
                f"[{status}]"
            )
        )

        # A missing path is the useful extra information here.
        # For healthy entries, keep the library list compact.
        if status == "MISSING":

            print(
                terminal_line(
                    f"     {path}"
                )
            )

    print()

    if missing_count:

        print(
            terminal_line(
                "R = relocate a missing playlist"
            )
        )

    print(
        terminal_line(
            "Enter playlist number to play."
        )
    )

    print(
        terminal_line(
            "Press R to relocate a missing playlist."
        )
    )

    print(
        terminal_line(
            "Press B to return."
        )
    )

    print()

    # --------------------------------------------------------
    # MULTI-DIGIT INPUT
    # --------------------------------------------------------

    number_buffer = ""

    while True:

        key = get_key()

        if key is None:

            time.sleep(0.05)
            continue

        # ----------------------------------------------------
        # BACK
        # ----------------------------------------------------

        if key.lower() in (
            "b",
            "q"
        ):

            return None

        # ----------------------------------------------------
        # RELOCATE
        # ----------------------------------------------------

        if key.lower() == "r":

            relocate_playlist_screen()
            return choose_playlist_from_database()

        # ----------------------------------------------------
        # DIGIT
        # ----------------------------------------------------

        if key.isdigit():

            number_buffer += key

            print(
                "\r"
                + terminal_line(
                    "Select: "
                    + number_buffer
                ),
                end="",
                flush=True
            )

            continue

        # ----------------------------------------------------
        # ENTER
        # ----------------------------------------------------

        if key in (
            "\r",
            "\n"
        ):

            if not number_buffer:

                continue

            try:

                number = int(
                    number_buffer
                )

            except ValueError:

                number_buffer = ""
                continue

            index = number - 1

            if (
                index < 0
                or index >= len(playlists)
            ):

                print()

                print(
                    terminal_line(
                        "Invalid playlist number."
                    )
                )

                time.sleep(1)

                return choose_playlist_from_database()

            return playlists[index]


# ============================================================
# REMOVE PLAYLIST
# ============================================================

def remove_playlist_screen():

    playlists = load_playlist_database()

    clear_screen()

    print("=" * SCREEN_WIDTH)

    print(
        "REMOVE PLAYLIST".center(
            SCREEN_WIDTH
        )
    )

    print("=" * SCREEN_WIDTH)

    print()

    if not playlists:

        print(
            terminal_line(
                "No playlists are stored "
                "in the database."
            )
        )

        print()

        print(
            terminal_line(
                "Nothing to remove."
            )
        )

        print()

        print(
            terminal_line(
                "Press B or Enter to return."
            )
        )

        while True:

            key = get_key()

            if key is None:

                time.sleep(0.05)
                continue

            if key.lower() in (
                "b",
                "\r",
                "\n",
                "q"
            ):

                return

    # --------------------------------------------------------
    # DISPLAY PLAYLISTS
    # --------------------------------------------------------

    for index, playlist in enumerate(
        playlists
    ):

        print(
            terminal_line(
                f"{index + 1:03}. "
                f"{playlist['name']}"
            )
        )

    print()

    print(
        terminal_line(
            "Enter playlist number to remove."
        )
    )

    print(
        terminal_line(
            "Press B to return."
        )
    )

    print()

    number_buffer = ""

    while True:

        key = get_key()

        if key is None:

            time.sleep(0.05)
            continue

        # ----------------------------------------------------
        # BACK
        # ----------------------------------------------------

        if key.lower() in (
            "b",
            "q"
        ):

            return

        # ----------------------------------------------------
        # DIGIT
        # ----------------------------------------------------

        if key.isdigit():

            number_buffer += key

            print(
                "\r"
                + terminal_line(
                    "Select: "
                    + number_buffer
                ),
                end="",
                flush=True
            )

            continue

        # ----------------------------------------------------
        # ENTER
        # ----------------------------------------------------

        if key in (
            "\r",
            "\n"
        ):

            if not number_buffer:

                continue

            try:

                number = int(
                    number_buffer
                )

            except ValueError:

                number_buffer = ""
                continue

            index = number - 1

            if (
                index < 0
                or index >= len(playlists)
            ):

                print()

                print(
                    terminal_line(
                        "Invalid playlist number."
                    )
                )

                time.sleep(1)

                return remove_playlist_screen()

            playlist = playlists[index]

            # ------------------------------------------------
            # CONFIRMATION
            # ------------------------------------------------

            clear_screen()

            print("=" * SCREEN_WIDTH)

            print(
                "REMOVE PLAYLIST".center(
                    SCREEN_WIDTH
                )
            )

            print("=" * SCREEN_WIDTH)

            print()

            print(
                terminal_line(
                    f"Playlist: {playlist['name']}"
                )
            )

            print(
                terminal_line(
                    f"Path: {playlist['path']}"
                )
            )

            print()

            print(
                terminal_line(
                    "This only removes the playlist"
                )
            )

            print(
                terminal_line(
                    "from the Playlister library."
                )
            )

            print(
                terminal_line(
                    "The ZIP file will NOT be deleted."
                )
            )

            print()

            print(
                terminal_line(
                    "Remove it? [Y/N]"
                )
            )

            while True:

                confirm = get_key()

                if confirm is None:

                    time.sleep(0.05)
                    continue

                confirm = confirm.lower()

                if confirm == "y":

                    success, result = (
                        remove_playlist_from_database(
                            index
                        )
                    )

                    clear_screen()

                    print("=" * SCREEN_WIDTH)

                    if success:

                        print(
                            "PLAYLIST REMOVED".center(
                                SCREEN_WIDTH
                            )
                        )

                    else:

                        print(
                            "REMOVE FAILED".center(
                                SCREEN_WIDTH
                            )
                        )

                    print("=" * SCREEN_WIDTH)

                    print()

                    if success:

                        print(
                            terminal_line(
                                f"Removed: "
                                f"{result['name']}"
                            )
                        )

                        print()

                        print(
                            terminal_line(
                                "The ZIP file was not deleted."
                            )
                        )

                    else:

                        print(
                            terminal_line(
                                result
                            )
                        )

                    print()

                    print(
                        terminal_line(
                            "Press B or Enter to return."
                        )
                    )

                    while True:

                        key = get_key()

                        if key is None:

                            time.sleep(0.05)
                            continue

                        if key.lower() in (
                            "b",
                            "\r",
                            "\n",
                            "q"
                        ):

                            return

                elif confirm == "n":

                    return


# ============================================================
# SCAN FOLDER FOR PLAYLIST ZIPS
# ============================================================

def scan_folder_screen():
    """
    Scan one folder for playlist ZIP files.

    Only ZIP files directly inside the selected folder are scanned.
    Subfolders are intentionally not scanned yet.

    Valid playlists are identified from meta.h39 and added to the
    library using the same duplicate/path rules as Open playlist ZIP.
    Invalid ZIPs are skipped and reported. No files are moved, renamed,
    deleted, or modified by the scan.
    """

    restore_keyboard()

    try:
        folder_path = input(
            "\nFolder path to scan: "
        ).strip().strip('"')
    finally:
        setup_keyboard()

    if not folder_path:
        return

    folder_path = os.path.abspath(
        os.path.expanduser(folder_path)
    )

    clear_screen()

    print("=" * SCREEN_WIDTH)
    print(
        "SCAN FOLDER".center(
            SCREEN_WIDTH
        )
    )
    print("=" * SCREEN_WIDTH)
    print()

    if not os.path.isdir(folder_path):
        print(
            terminal_line(
                "That folder does not exist."
            )
        )
        print()
        pause()
        return

    print(
        terminal_line(
            f"Folder: {folder_path}"
        )
    )
    print()
    print(
        terminal_line(
            "Scanning ZIP files in this folder..."
        )
    )

    try:
        entries = list(
            os.scandir(folder_path)
        )
    except OSError as error:
        print()
        print(
            terminal_line(
                f"Could not read folder: {error}"
            )
        )
        print()
        pause()
        return

    zip_paths = []

    for entry in entries:
        try:
            if (
                entry.is_file()
                and entry.name.lower().endswith(".zip")
            ):
                zip_paths.append(
                    os.path.abspath(entry.path)
                )
        except OSError:
            continue

    zip_paths.sort(
        key=lambda path: os.path.basename(path).lower()
    )

    if not zip_paths:
        clear_screen()
        print("=" * SCREEN_WIDTH)
        print(
            "SCAN FOLDER".center(
                SCREEN_WIDTH
            )
        )
        print("=" * SCREEN_WIDTH)
        print()
        print(
            terminal_line(
                "No ZIP files were found in this folder."
            )
        )
        print()
        pause()
        return

    playlists = load_playlist_database()

    existing_paths = {
        os.path.normcase(
            normalize_playlist_path(
                playlist["path"]
            )
        )
        for playlist in playlists
    }

    added = []
    skipped = []

    for zip_path in zip_paths:
        normalized = normalize_playlist_path(
            zip_path
        )
        key = os.path.normcase(normalized)

        if key in existing_paths:
            skipped.append(
                (
                    os.path.basename(zip_path),
                    "Already in library."
                )
            )
            continue

        title, error = get_playlist_title(
            normalized
        )

        if title is None:
            skipped.append(
                (
                    os.path.basename(zip_path),
                    error or "Invalid playlist."
                )
            )
            continue

        title = str(title).strip()

        if not title:
            skipped.append(
                (
                    os.path.basename(zip_path),
                    "Playlist has no usable title."
                )
            )
            continue

        playlists.append(
            {
                "name": title,
                "path": normalized
            }
        )

        existing_paths.add(key)
        added.append(
            (title, normalized)
        )

    if added:
        if not save_playlist_database(
            playlists
        ):
            # Nothing in the original database was written because
            # save_playlist_database uses an atomic temporary file.
            # Report the failure rather than claiming anything was saved.
            saved = False
        else:
            saved = True
    else:
        saved = True

    clear_screen()

    print("=" * SCREEN_WIDTH)
    print(
        "SCAN FOLDER RESULTS".center(
            SCREEN_WIDTH
        )
    )
    print("=" * SCREEN_WIDTH)
    print()

    print(
        terminal_line(
            f"Folder: {folder_path}"
        )
    )
    print(
        terminal_line(
            f"ZIP files found: {len(zip_paths)}"
        )
    )
    print()

    if not saved:
        print(
            terminal_line(
                "ERROR: Could not save playlists.json."
            )
        )
        print(
            terminal_line(
                "No library changes were saved."
            )
        )
        print()

    elif added:
        print(
            terminal_line(
                f"Added: {len(added)}"
            )
        )

        for title, path in added:
            print(
                terminal_line(
                    f"+ {title}"
                )
            )

    else:
        print(
            terminal_line(
                "No new playlists were added."
            )
        )

    if skipped:
        print()
        print(
            terminal_line(
                f"Skipped: {len(skipped)}"
            )
        )

        for filename, reason in skipped:
            print(
                terminal_line(
                    f"- {filename}: {reason}"
                )
            )

    print()
    pause()


# ============================================================
# OPEN DATABASE PLAYLIST
# ============================================================

def open_playlist_from_database():

    playlist = (
        choose_playlist_from_database()
    )

    if playlist is None:

        return

    name = playlist["name"]
    zip_path = playlist["path"]

    # --------------------------------------------------------
    # CHECK PATH
    # --------------------------------------------------------

    if not os.path.isfile(
        zip_path
    ):

        clear_screen()

        print("=" * SCREEN_WIDTH)

        print(
            "PLAYLIST NOT FOUND".center(
                SCREEN_WIDTH
            )
        )

        print("=" * SCREEN_WIDTH)

        print()

        print(
            terminal_line(
                f"Playlist: {name}"
            )
        )

        print(
            terminal_line(
                f"Path: {zip_path}"
            )
        )

        print()

        print(
            terminal_line(
                "The playlist is still in "
                "the database,"
            )
        )

        print(
            terminal_line(
                "but its ZIP file could "
                "not be found."
            )
        )

        print()

        print(
            terminal_line(
                "Press R to relocate this playlist."
            )
        )

        print(
            terminal_line(
                "Press B or Enter to return."
            )
        )

        while True:

            key = get_key()

            if key is None:

                time.sleep(0.05)
                continue

            if key.lower() == "r":

                relocate_playlist_screen()
                return

            if key.lower() in (
                "b",
                "\r",
                "\n",
                "q"
            ):

                return

    # --------------------------------------------------------
    # LOAD ALBUM
    # --------------------------------------------------------

    result = load_album(
        zip_path
    )

    if result is None:

        pause()

        return

    temp_dir, metadata, tracks = result

    try:

        warnings = (
            validate_album_metadata(
                metadata,
                tracks
            )
        )

        clear_screen()

        print("=" * SCREEN_WIDTH)

        print(
            metadata["title"].center(
                SCREEN_WIDTH
            )
        )

        print("=" * SCREEN_WIDTH)

        print()

        print(
            terminal_line(
                f"Database entry: {name}"
            )
        )

        print(
            terminal_line(
                f"Author : "
                f"{metadata['author']}"
            )
        )

        print(
            terminal_line(
                f"Tracks : {len(tracks)}"
            )
        )

        runtime = (
            metadata["footer"].get(
                "runtime"
            )
        )

        if runtime:

            print(
                terminal_line(
                    f"Runtime: {runtime}"
                )
            )

        if warnings:

            print()

            print(
                terminal_line(
                    "WARNING:"
                )
            )

            for warning in warnings:

                print(
                    terminal_line(
                        "! " + warning
                    )
                )

        print()

        print(
            terminal_line(
                "Press Enter to start playback."
            )
        )

        print(
            terminal_line(
                "Press Q to cancel."
            )
        )

        while True:

            key = get_key()

            if key is None:

                time.sleep(0.05)
                continue

            if key in (
                "\r",
                "\n"
            ):

                break

            if key.lower() == "q":

                return

        play_album(
            temp_dir,
            metadata,
            tracks
        )

    finally:

        temp_dir.cleanup()


# ============================================================
# OPEN PLAYLIST ZIP
# ============================================================

def open_album():

    restore_keyboard()

    try:

        zip_path = input(
            "\nZIP file path: "
        ).strip().strip('"')

    finally:

        setup_keyboard()

    if not zip_path:

        return

    zip_path = normalize_playlist_path(
        zip_path
    )

    # --------------------------------------------------------
    # LOAD ALBUM
    # --------------------------------------------------------

    result = load_album(
        zip_path
    )

    if result is None:

        pause()

        return

    temp_dir, metadata, tracks = result

    try:

        warnings = (
            validate_album_metadata(
                metadata,
                tracks
            )
        )

        # ----------------------------------------------------
        # PLAYLIST PREVIEW
        # ----------------------------------------------------

        clear_screen()

        print("=" * SCREEN_WIDTH)

        print(
            metadata["title"].center(
                SCREEN_WIDTH
            )
        )

        print("=" * SCREEN_WIDTH)

        print()

        print(
            terminal_line(
                f"Author : "
                f"{metadata['author']}"
            )
        )

        print(
            terminal_line(
                f"Tracks : {len(tracks)}"
            )
        )

        runtime = (
            metadata["footer"].get(
                "runtime"
            )
        )

        if runtime:

            print(
                terminal_line(
                    f"Runtime: {runtime}"
                )
            )

        if warnings:

            print()

            print(
                terminal_line(
                    "WARNING:"
                )
            )

            for warning in warnings:

                print(
                    terminal_line(
                        "! " + warning
                    )
                )

        already_saved = playlist_exists(
            zip_path
        )

        print()

        if already_saved:

            print(
                terminal_line(
                    "This playlist is already "
                    "in the library."
                )
            )

            print()

            print(
                terminal_line(
                    "[P] Play"
                )
            )

            print(
                terminal_line(
                    "[B] Cancel"
                )
            )

        else:

            print(
                terminal_line(
                    "[S] Save to library and play"
                )
            )

            print(
                terminal_line(
                    "[P] Play without saving"
                )
            )

            print(
                terminal_line(
                    "[B] Cancel"
                )
            )

        while True:

            key = get_key()

            if key is None:

                time.sleep(0.05)
                continue

            key = key.lower()

            # ------------------------------------------------
            # CANCEL
            # ------------------------------------------------

            if key == "b":

                return

            # ------------------------------------------------
            # PLAY WITHOUT SAVING
            # ------------------------------------------------

            if key == "p":

                break

            # ------------------------------------------------
            # SAVE AND PLAY
            # ------------------------------------------------

            if (
                key == "s"
                and not already_saved
            ):

                success, message = (
                    add_playlist_to_database(
                        zip_path,
                        metadata["title"]
                    )
                )

                clear_screen()

                print("=" * SCREEN_WIDTH)

                if success:

                    print(
                        "PLAYLIST SAVED".center(
                            SCREEN_WIDTH
                        )
                    )

                else:

                    print(
                        "COULD NOT SAVE PLAYLIST".center(
                            SCREEN_WIDTH
                        )
                    )

                print("=" * SCREEN_WIDTH)

                print()

                print(
                    terminal_line(
                        message
                    )
                )

                print()

                if not success:

                    print(
                        terminal_line(
                            "Playback will not be started."
                        )
                    )

                    print()

                    print(
                        terminal_line(
                            "Press B or Enter to return."
                        )
                    )

                    while True:

                        confirm = get_key()

                        if confirm is None:

                            time.sleep(0.05)
                            continue

                        if confirm.lower() in (
                            "b",
                            "\r",
                            "\n",
                            "q"
                        ):

                            return

                break

    finally:

        # Playback needs the temporary directory to
        # remain alive, so cleanup happens after play_album.
        pass

    try:

        play_album(
            temp_dir,
            metadata,
            tracks
        )

    finally:

        temp_dir.cleanup()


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

        if self.shuffle and self.shuffle_order:

            self.shuffle_position += 1

            if (
                self.shuffle_position
                >= len(self.shuffle_order)
            ):

                if self.repeat_mode == REPEAT_PLAYLIST:
                    self.shuffle_position = 0
                else:
                    return False, "END_OF_PLAYLIST"

            self.current_track = (
                self.shuffle_order[
                    self.shuffle_position
                ]
            )

        else:

            self.current_track += 1

            if (
                self.current_track
                >= len(self.tracks)
            ):

                if self.repeat_mode == REPEAT_PLAYLIST:
                    self.current_track = 0
                else:
                    return False, "END_OF_PLAYLIST"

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


# ============================================================
# PLAYER DISPLAY
# ============================================================

def render_player(
    player,
    force=False
):

    elapsed = player.get_elapsed()

    current_second = int(
        elapsed
    )

    if (
        not force
        and current_second
        == player.last_render_second
    ):

        return

    player.last_render_second = (
        current_second
    )

    move_home()

    title = player.metadata[
        "title"
    ]

    status = (
        "PAUSED"
        if player.paused
        else "PLAYING"
    )

    lines = [

        "=" * SCREEN_WIDTH,

        title.center(
            SCREEN_WIDTH
        ),

        "=" * SCREEN_WIDTH,

        "",

        (
            f"[{player.current_track + 1}/"
            f"{len(player.tracks)}]"
            f"  {player.track_title}"
        ),

        f"Artists: {player.track_artist}",

        f"Status: {status}",

        (
            "Shuffle: ON"
            if player.shuffle
            else "Shuffle: OFF"
        ),

        (
            "Repeat: OFF"
            if player.repeat_mode == REPEAT_OFF
            else (
                "Repeat: PLAYLIST"
                if player.repeat_mode == REPEAT_PLAYLIST
                else "Repeat: TRACK"
            )
        ),

        "",

        make_ticker(
            elapsed,
            player.duration,
            38
        ),

        "",

        "[P] Pause / Resume",

        "[N] Next track",

        "[B] Previous track",

        "[S] Toggle shuffle",

        "[R] Toggle repeat",

        "[L] Track list",

        "[I] Album information",

        "[Q] Quit player",

        "",
    ]

    for line in lines:

        print(
            terminal_line(line)
        )

    # Clear everything below the player.
    print(
        "\033[J",
        end="",
        flush=True
    )


# ============================================================
# PLAYBACK ERROR
# ============================================================

def playback_error(
    filename,
    error
):

    clear_screen()

    print("=" * SCREEN_WIDTH)

    print(
        "PLAYBACK ERROR".center(
            SCREEN_WIDTH
        )
    )

    print("=" * SCREEN_WIDTH)

    print()

    print(
        terminal_line(
            f"Track: {filename}"
        )
    )

    print()

    print(
        terminal_line(
            str(error)
        )
    )

    print()

    print(
        terminal_line(
            "Press any key to continue."
        )
    )

    while get_key() is None:

        time.sleep(0.05)


# ============================================================
# PLAYER
# ============================================================

def play_album(
    temp_dir,
    metadata,
    tracks
):

    pygame.mixer.init()

    player = PlayerState(
        temp_dir,
        metadata,
        tracks
    )

    setup_keyboard()
    hide_cursor()

    try:

        # ----------------------------------------------------
        # FIRST TRACK
        # ----------------------------------------------------

        success, error = (
            player.play_current()
        )

        if not success:

            _, filename = tracks[
                player.current_track
            ]

            playback_error(
                filename,
                error
            )

            return

        render_player(
            player,
            force=True
        )

        # ----------------------------------------------------
        # EVENT LOOP
        # ----------------------------------------------------

        running = True

        while running:

            # ------------------------------------------------
            # AUTOMATIC NEXT TRACK
            # ------------------------------------------------

            if (
                not player.paused
                and not pygame.mixer.music.get_busy()
            ):

                if player.repeat_mode == REPEAT_TRACK:

                    success, error = (
                        player.repeat_current_track()
                    )

                else:

                    success, error = (
                        player.next_track()
                    )

                if not success:

                    if error == "END_OF_PLAYLIST":

                        running = False
                        continue

                    _, filename = tracks[
                        player.current_track
                    ]

                    playback_error(
                        filename,
                        error
                    )

                    continue

                render_player(
                    player,
                    force=True
                )

                continue

            # ------------------------------------------------
            # PLAYER DISPLAY
            # ------------------------------------------------

            render_player(
                player
            )

            # ------------------------------------------------
            # KEYBOARD
            # ------------------------------------------------

            key = get_key()

            if key is not None:

                key = key.lower()

                # --------------------------------------------
                # PAUSE
                # --------------------------------------------

                if key == "p":

                    player.toggle_pause()

                    render_player(
                        player,
                        force=True
                    )

                # --------------------------------------------
                # NEXT
                # --------------------------------------------

                elif key == "n":

                    success, error = (
                        player.next_track()
                    )

                    if not success:

                        _, filename = tracks[
                            player.current_track
                        ]

                        playback_error(
                            filename,
                            error
                        )

                    render_player(
                        player,
                        force=True
                    )

                # --------------------------------------------
                # PREVIOUS
                # --------------------------------------------

                elif key == "b":

                    success, error = (
                        player.previous_track()
                    )

                    if not success:

                        _, filename = tracks[
                            player.current_track
                        ]

                        playback_error(
                            filename,
                            error
                        )

                    render_player(
                        player,
                        force=True
                    )

                # --------------------------------------------
                # SHUFFLE
                # --------------------------------------------

                elif key == "s":

                    player.toggle_shuffle()

                    render_player(
                        player,
                        force=True
                    )

                # --------------------------------------------
                # REPEAT
                # --------------------------------------------

                elif key == "r":

                    player.toggle_repeat()

                    render_player(
                        player,
                        force=True
                    )

                # --------------------------------------------
                # TRACK LIST
                # --------------------------------------------

                elif key == "l":

                    # Playback intentionally continues.
                    track_list_screen(
                        player
                    )

                    render_player(
                        player,
                        force=True
                    )

                # --------------------------------------------
                # ALBUM INFO
                # --------------------------------------------

                elif key == "i":

                    # Playback intentionally continues.
                    album_info_screen(
                        metadata,
                        tracks
                    )

                    render_player(
                        player,
                        force=True
                    )

                # --------------------------------------------
                # QUIT
                # --------------------------------------------

                elif key == "q":

                    running = False

            time.sleep(0.03)

    finally:

        show_cursor()
        restore_keyboard()

        pygame.mixer.music.stop()
        pygame.mixer.quit()


# ============================================================
# MAIN MENU
# ============================================================

def main():

    enable_ansi()

    setup_keyboard()
    hide_cursor()

    try:

        while True:

            clear_screen()

            print("=" * SCREEN_WIDTH)

            print(
                "PLAYLISTER".center(
                    SCREEN_WIDTH
                )
            )

            print("=" * SCREEN_WIDTH)

            print()

            print(
                terminal_line(
                    "1. Choose playlist"
                )
            )

            print(
                terminal_line(
                    "2. Open playlist ZIP"
                )
            )

            print(
                terminal_line(
                    "3. Remove playlist"
                )
            )

            print(
                terminal_line(
                    "4. Scan folder for playlists"
                )
            )

            print(
                terminal_line(
                    "5. Exit"
                )
            )

            print()

            print(
                terminal_line(">"),
                end="",
                flush=True
            )

            choice = None

            while choice is None:

                key = get_key()

                if key is None:

                    time.sleep(0.05)
                    continue

                if key in (
                    "\r",
                    "\n"
                ):

                    continue

                choice = key

            # ------------------------------------------------
            # DATABASE
            # ------------------------------------------------

            if choice == "1":

                open_playlist_from_database()

            # ------------------------------------------------
            # OPEN ZIP
            # ------------------------------------------------

            elif choice == "2":

                open_album()

            # ------------------------------------------------
            # REMOVE FROM DATABASE
            # ------------------------------------------------

            elif choice == "3":

                remove_playlist_screen()

            # ------------------------------------------------
            # SCAN FOLDER
            # ------------------------------------------------

            elif choice == "4":

                scan_folder_screen()

            # ------------------------------------------------
            # EXIT
            # ------------------------------------------------

            elif choice == "5":

                clear_screen()

                print(
                    "Goodbye."
                )

                break

    finally:

        show_cursor()
        restore_keyboard()


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":

    try:

        main()

    except KeyboardInterrupt:

        show_cursor()
        restore_keyboard()

        try:

            pygame.mixer.quit()

        except Exception:

            pass

        print(
            "\nGoodbye."
        )
