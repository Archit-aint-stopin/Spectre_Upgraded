
import os
import re
import sys
from pathlib import Path


ALIASES = {
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "chrome": "google chrome",
}


def normalize_name(name: str) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        " ",
        str(name).casefold()
    ).strip()


def get_start_menu_paths():
    roots = []

    appdata = os.environ.get("APPDATA")
    programdata = os.environ.get("PROGRAMDATA")

    if appdata:
        roots.append(
            Path(appdata)
            / "Microsoft/Windows/Start Menu/Programs"
        )

    if programdata:
        roots.append(
            Path(programdata)
            / "Microsoft/Windows/Start Menu/Programs"
        )

    return [root for root in roots if root.is_dir()]


def find_application(app_name: str):
    if sys.platform != "win32":
        return None

    query = normalize_name(app_name)

    if not query:
        return None

    query = ALIASES.get(query, query)

    shortcuts = []

    for root in get_start_menu_paths():
        try:
            shortcuts.extend(root.rglob("*.lnk"))
        except OSError:
            continue

    # Exact match first.
    exact = [
        shortcut for shortcut in shortcuts
        if normalize_name(shortcut.stem) == query
    ]

    if len(exact) == 1:
        return exact[0]

    if len(exact) > 1:
        return None

    # Only accept a unique partial match.
    partial = [
        shortcut for shortcut in shortcuts
        if query in normalize_name(shortcut.stem)
    ]

    if len(partial) == 1:
        return partial[0]

    return None


def launch_application(app_name: str):
    if sys.platform != "win32":
        return {
            "success": False,
            "message": "Application launching is supported on Windows only."
        }

    shortcut = find_application(app_name)

    if shortcut is None:
        return {
            "success": False,
            "message": (
                f"I couldn't find a unique Start Menu shortcut "
                f"for '{app_name}'."
            )
        }

    try:
        os.startfile(str(shortcut))

        return {
            "success": True,
            "message": f"Successfully launched {shortcut.stem}.",
            "application": shortcut.stem
        }

    except OSError as error:
        return {
            "success": False,
            "message": f"Windows couldn't launch the application: {error}"
        }
