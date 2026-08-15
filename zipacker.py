# MP3 ZIP PACKER
#
# Converts a ZIP containing MP3 files into a playlist ZIP:
#
# input.zip
# ├── Track One.mp3
# ├── Track Two.mp3
# └── Track Three.mp3
#
# becomes:
#
# output.zip
# ├── 1.mp3
# ├── 2.mp3
# ├── 3.mp3
# └── meta.h39
#
# No external dependencies.


import os
import zipfile
import tempfile


# ============================================================
# MARKLEFT CONSTANTS
# ============================================================

HEADER_START = "|====================|"
HEADER_END = "|--------------------|"
FOOTER_MARKER = "[footer]"
EOF_MARKER = "[eof]"


# ============================================================
# TERMINAL HELPERS
# ============================================================

def clear_screen():
    os.system("cls" if os.name == "nt" else "clear")


def pause():
    input("\nPress Enter to continue...")


# ============================================================
# FIND MP3 FILES
# ============================================================

def find_mp3_files(folder):
    """
    Find MP3 files in the extracted ZIP.

    Files are sorted alphabetically, case-insensitively.
    """

    files = []

    for filename in os.listdir(folder):

        path = os.path.join(folder, filename)

        if not os.path.isfile(path):
            continue

        if filename.lower().endswith(".mp3"):
            files.append(filename)

    files.sort(key=str.lower)

    return files


# ============================================================
# SAFE ZIP EXTRACTION
# ============================================================

def safe_extract(archive, destination):
    """
    Extract ZIP contents safely.

    Prevents files from escaping the extraction directory
    through paths such as ../../something.
    """

    destination = os.path.abspath(destination)

    for member in archive.infolist():

        member_path = os.path.abspath(
            os.path.join(destination, member.filename)
        )

        if not member_path.startswith(destination + os.sep):
            raise ValueError(
                f"Unsafe ZIP path: {member.filename}"
            )

    archive.extractall(destination)


# ============================================================
# CREATE META.H39
# ============================================================

def make_meta(song_count, title, author):
    """
    Create a valid MARKLEFT metadata file.
    """

    # MARKLEFT uses a fixed-width 20-character header field.
    # Keep user input inside the field rather than changing the
    # structure of meta.h39.
    title = str(title).strip()
    author = str(author).strip()

    title = title[:20]
    author = author[:14]

    return (
        f"{HEADER_START}\n"
        f"|{title:<20}|\n"
        f"|AUTHOR={author:<14}|\n"
        f"{HEADER_END}\n"
        f"\n"
        f"{FOOTER_MARKER}\n"
        f"[mlfver=1.3.0]\n"
        f"[songs={song_count}]\n"
        f"\n"
        f"{EOF_MARKER}\n"
    )


# ============================================================
# CREATE OUTPUT ZIP
# ============================================================

def create_output_zip(output_path, source_folder, mp3_files, title, author):
    """
    Create the normalized playlist ZIP.
    """

    with zipfile.ZipFile(
        output_path,
        "w",
        compression=zipfile.ZIP_DEFLATED
    ) as archive:

        # ----------------------------------------------------
        # MP3 FILES
        # ----------------------------------------------------

        for index, filename in enumerate(mp3_files, 1):

            source_path = os.path.join(
                source_folder,
                filename
            )

            archive.write(
                source_path,
                arcname=f"{index}.mp3"
            )

        # ----------------------------------------------------
        # META.H39
        # ----------------------------------------------------

        meta = make_meta(
            len(mp3_files),
            title,
            author
        )

        archive.writestr(
            "meta.h39",
            meta
        )


# ============================================================
# CONVERSION
# ============================================================

def convert_zip(input_path, output_path, title, author):

    # --------------------------------------------------------
    # INPUT VALIDATION
    # --------------------------------------------------------

    if not os.path.isfile(input_path):

        print("ERROR: Input file does not exist.")
        return False

    if not zipfile.is_zipfile(input_path):

        print("ERROR: Input file is not a valid ZIP.")
        return False

    # --------------------------------------------------------
    # TEMPORARY EXTRACTION DIRECTORY
    # --------------------------------------------------------

    temp_dir = tempfile.TemporaryDirectory()

    try:

        # ----------------------------------------------------
        # EXTRACT
        # ----------------------------------------------------

        print("\nExtracting ZIP...")

        with zipfile.ZipFile(
            input_path,
            "r"
        ) as archive:

            safe_extract(
                archive,
                temp_dir.name
            )

        # ----------------------------------------------------
        # FIND MP3 FILES
        # ----------------------------------------------------

        mp3_files = find_mp3_files(
            temp_dir.name
        )

        if not mp3_files:

            print("\nERROR: No MP3 files found.")
            return False

        print(
            f"\nFound {len(mp3_files)} MP3 file"
            f"{'' if len(mp3_files) == 1 else 's'}."
        )

        # ----------------------------------------------------
        # RENAME PREVIEW
        # ----------------------------------------------------

        print("\nRename plan:")
        print("-" * 60)

        for index, filename in enumerate(mp3_files, 1):

            print(
                f"{filename}"
                f"  ->  "
                f"{index}.mp3"
            )

        print("-" * 60)

        # ----------------------------------------------------
        # CREATE OUTPUT
        # ----------------------------------------------------

        print("\nCreating playlist ZIP...")

        create_output_zip(
            output_path,
            temp_dir.name,
            mp3_files,
            title,
            author
        )

        print("\nSuccessfully created:")
        print(output_path)

        return True

    except zipfile.BadZipFile:

        print("ERROR: Corrupt ZIP archive.")
        return False

    except Exception as error:

        print("ERROR:", error)
        return False

    finally:

        temp_dir.cleanup()


# ============================================================
# MAIN MENU
# ============================================================

def main():

    while True:

        clear_screen()

        print("=" * 60)
        print("                    MP3 ZIP PACKER")
        print("=" * 60)
        print()
        print("Converts a ZIP of MP3 files into a")
        print("numbered playlist ZIP with meta.h39.")
        print()
        print("1. Convert ZIP")
        print("2. Exit")
        print()

        choice = input("> ").strip()

        # ----------------------------------------------------
        # CONVERT
        # ----------------------------------------------------

        if choice == "1":

            clear_screen()

            print("=" * 60)
            print("                    MP3 ZIP PACKER")
            print("=" * 60)
            print()

            input_path = input(
                "Input ZIP: "
            ).strip().strip('"')

            if not input_path:

                print("\nNo input file specified.")
                pause()
                continue

            # ------------------------------------------------
            # PLAYLIST METADATA
            # ------------------------------------------------

            print()

            title = input(
                "Playlist title: "
            ).strip()

            if not title:
                print("\nNo playlist title specified.")
                pause()
                continue

            author = input(
                "Author: "
            ).strip()

            if not author:
                print("\nNo author specified.")
                pause()
                continue

            # ------------------------------------------------
            # DEFAULT OUTPUT NAME
            # ------------------------------------------------

            base = os.path.splitext(
                os.path.basename(input_path)
            )[0]

            default_output = (
                base + "_playlist.zip"
            )

            print()

            output_path = input(
                f"Output ZIP [{default_output}]: "
            ).strip().strip('"')

            if not output_path:
                output_path = default_output

            if not output_path.lower().endswith(".zip"):
                output_path += ".zip"

            # ------------------------------------------------
            # PREVENT INPUT == OUTPUT
            # ------------------------------------------------

            if (
                os.path.abspath(input_path)
                == os.path.abspath(output_path)
            ):

                print(
                    "\nERROR: Output cannot be "
                    "the same as the input."
                )

                pause()
                continue

            # ------------------------------------------------
            # EXISTING OUTPUT
            # ------------------------------------------------

            if os.path.exists(output_path):

                print()

                answer = input(
                    "Output already exists. "
                    "Overwrite? [y/N]: "
                ).strip().lower()

                if answer != "y":

                    print("Cancelled.")
                    pause()
                    continue

            # ------------------------------------------------
            # CONVERT
            # ------------------------------------------------

            success = convert_zip(
                input_path,
                output_path,
                title,
                author
            )

            if success:
                print("\nDone.")

            pause()

        # ----------------------------------------------------
        # EXIT
        # ----------------------------------------------------

        elif choice == "2":

            clear_screen()
            print("Goodbye.")
            break

        else:

            print("\nInvalid option.")
            pause()


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()