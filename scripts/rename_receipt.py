from __future__ import annotations
import argparse
import re
from pathlib import Path


def rename_vendor_files(
    directory: str | Path, dry_run: bool = True, pattern: str = r"^GEN-(?P<vendor>.+)_(?P<date>\d{8})\.json$"
) -> None:
    """
    Renames files matching 'GEN-<vendor>_yyyymmdd.json' to 'yyyymmdd_<vendor>.json'.

    :param directory: Directory containing the files to rename.
    :param dry_run: If True, prints changes without modifying files.
    :param pattern: Regex pattern to match and capture vendor and date components.
    """
    target_dir = Path(directory)

    if not target_dir.exists() or not target_dir.is_dir():
        print(f"Error: Directory '{target_dir}' does not exist or is not a directory.")
        return

    regex = re.compile(pattern)
    matched_count = 0
    renamed_count = 0

    mode_prefix = "[DRY-RUN]" if dry_run else "[ACTION]"
    print(f"--- Starting file rename process in '{target_dir.resolve()}' ({mode_prefix}) ---")

    for file_path in target_dir.iterdir():
        if not file_path.is_file():
            continue

        match = regex.match(file_path.name)
        if match:
            matched_count += 1
            vendor = match.group("vendor")
            date_str = match.group("date")

            new_name = f"{date_str}_{vendor}.json"
            new_file_path = file_path.parent / new_name

            if new_file_path.exists():
                print(f"  [SKIP] Target '{new_name}' already exists for file '{file_path.name}'")
                continue

            print(f"  {mode_prefix} {file_path.name} -> {new_name}")

            if not dry_run:
                try:
                    file_path.rename(new_file_path)
                    renamed_count += 1
                except OSError as e:
                    print(f"  [ERROR] Failed to rename '{file_path.name}': {e}")
            else:
                renamed_count += 1

    print("\n--- Summary ---")
    print(f"Files matched: {matched_count}")
    if dry_run:
        print(f"Files that would be renamed: {renamed_count}")
        print("\nRun with '--execute' (or set dry_run=False) to apply these changes.")
    else:
        print(f"Files successfully renamed: {renamed_count}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Rename GEN-<vendor>_yyyymmdd.json files to yyyymmdd_<vendor>.json."
    )
    parser.add_argument(
        "directory",
        nargs="?",
        default=".",
        help="Path to target directory (default: current directory)",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Perform the actual renaming (default is dry-run mode)",
    )

    args = parser.parse_args()
    rename_vendor_files(directory=args.directory, dry_run=not args.execute)