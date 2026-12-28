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
import sys
import time
import zipfile
import pygame

from playlisterlib import (
    DATABASE_FILE,
    PlayerState,
    REPEAT_OFF,
    REPEAT_PLAYLIST,
    REPEAT_TRACK,
    add_playlist_to_database,
    format_time,
    get_playlist_title,
    get_track_metadata,
    load_album,
    load_playlist_database,
    normalize_playlist_path,
    playlist_exists,
    remove_playlist_from_database,
    save_playlist_database,
    validate_album_metadata,
)


# ============================================================
# WINDOWS / UNIX KEYBOARD SUPPORT
# ============================================================

if os.name == "nt":
    import msvcrt
else:
    import select
    import termios
    import tty


SCREEN_WIDTH = 60


# ============================================================
# TERMINAL
# ============================================================


def format_track_list(tracks, current_index):
    """Return a readable numbered track list with the current track marked."""

    lines = []

    for index, track in enumerate(tracks):
        marker = "▶" if index == current_index else " "
        number = f"{index + 1:>3}"

        if isinstance(track, dict):
            title = (
                track.get("title")
                or track.get("name")
                or track.get("track")
                or f"Track {index + 1}"
            )
        else:
            title = str(track)

        lines.append(
            f"{marker} {number}. {title}"
        )

    return lines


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
        if _unix_old_terminal is None:
            _unix_old_terminal = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())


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
    """Return one key, "UP", "DOWN", or None if nothing was pressed."""

    if os.name == "nt":
        if not msvcrt.kbhit():
            return None
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):
            return {"H": "UP", "P": "DOWN",
                    "K": "LEFT", "M": "RIGHT"}.get(msvcrt.getwch())
        return key

    fd = sys.stdin.fileno()
    if not select.select([fd], [], [], 0)[0]:
        return None
    key = os.read(fd, 1)
    if key == b"\x1b":
        sequence = b""
        while len(sequence) < 8 and select.select([fd], [], [], 0.02)[0]:
            sequence += os.read(fd, 1)
            if len(sequence) > 1 and 64 <= sequence[-1] <= 126:
                break
        return {b"[A": "UP", b"[B": "DOWN",
                b"OA": "UP", b"OB": "DOWN",
                b"[D": "LEFT", b"[C": "RIGHT",
                b"OD": "LEFT", b"OC": "RIGHT"}.get(sequence)
    return key.decode(errors="ignore") or None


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


def album_info_screen(metadata, tracks, player=None):
    draw_album_info(metadata, tracks)

    while player is None or advance_if_finished(player):
        key = get_key()
        if key is None:
            time.sleep(0.05)
        elif key.lower() in ("b", "q", "\r", "\n"):
            return


# ============================================================
# TRACK LIST
# ============================================================

def draw_track_list(player, selected=0):
    clear_screen()
    print("=" * SCREEN_WIDTH)
    print("TRACK LIST".center(SCREEN_WIDTH))
    print("=" * SCREEN_WIDTH)
    print()

    order = track_order(player)
    start = max(0, min(selected - 7, len(order) - 15))

    for position in range(start, min(start + 15, len(order))):
        index = order[position]
        filename = player.tracks[index][1]
        title, _ = get_track_metadata(
            os.path.join(player.temp_dir.name, filename))
        cursor = ">" if position == selected else " "
        playing = "*" if index == player.current_track else " "
        name = filename if title == "unknown" else title
        print(terminal_line(f"{cursor}{playing} {position + 1:03}  {name}"))

    print()
    print(terminal_line("Up/Down: browse   Enter: play   B: return"))


def track_order(player):
    if player.shuffle and player.shuffle_order:
        return player.shuffle_order
    return list(range(len(player.tracks)))


def advance_if_finished(player):
    """Start the next track if needed. False means the playlist ended."""

    if player.paused or pygame.mixer.music.get_busy():
        return True

    if player.repeat_mode == REPEAT_TRACK:
        success, error = player.repeat_current_track()
    else:
        success, error = player.next_track()

    if success:
        return True
    if error == "END_OF_PLAYLIST":
        return False

    playback_error(player.tracks[player.current_track][1], error)
    return True


def track_list_screen(player):
    order = track_order(player)
    selected = order.index(player.current_track)
    shown = None

    while advance_if_finished(player):
        state = (selected, player.current_track)
        if state != shown:
            draw_track_list(player, selected)
            shown = state

        key = get_key()

        if key is None:
            time.sleep(0.05)
        elif key == "UP":
            selected = max(0, selected - 1)
        elif key == "DOWN":
            selected = min(len(order) - 1, selected + 1)
        elif key in ("\r", "\n"):
            player.current_track = order[selected]
            if player.shuffle:
                player.shuffle_position = selected
            success, error = player.play_current()
            if not success:
                playback_error(player.tracks[player.current_track][1], error)
            return
        elif key.lower() in ("b", "q"):
            return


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

        f"Volume: {player.volume_percent()}%",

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

        "[←/→] Seek 10 seconds",

        "[N] Next track",

        "[B] Previous track",

        "[S] Toggle shuffle",

        "[R] Toggle repeat",

        "[+/-] Volume up / down",

        "[L] Track list",

        "[↑/↓] Browse tracks",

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

                if key in ("up", "down"):
                    key = "l"

                # --------------------------------------------
                # PAUSE
                # --------------------------------------------

                if key in ("left", "right"):

                    success, error = player.seek(
                        -10 if key == "left" else 10
                    )

                    if not success:
                        playback_error(
                            tracks[player.current_track][1],
                            error
                        )

                    render_player(player, force=True)

                elif key == "p":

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

                    if not success and error != "END_OF_PLAYLIST":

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
                # VOLUME UP
                # --------------------------------------------

                elif key in ("+", "="):

                    player.change_volume(
                        0.05
                    )

                    render_player(
                        player,
                        force=True
                    )

                # --------------------------------------------
                # VOLUME DOWN
                # --------------------------------------------

                elif key in ("-", "_"):

                    player.change_volume(
                        -0.05
                    )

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
                        tracks, player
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
