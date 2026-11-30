
import os
import re
import json
import shutil
import subprocess
from pathlib import Path


ALIASES = {
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "chrome": "google chrome",
    "whatsapp": "whatsapp",
    "explorer": "file explorer",
    "my computer": "file explorer",
    "this pc": "file explorer",
    "settings": "windows settings",
    "paint": "microsoft paint",
    "calculator": "calculator",
}

# Safe, predefined Windows applications.
BUILT_IN_APPS = {
    "file explorer": ("exe", "explorer.exe"),
    "notepad": ("exe", "notepad.exe"),
    "calculator": ("exe", "calc.exe"),
    "command prompt": ("exe", "cmd.exe"),
    "powershell": ("exe", "powershell.exe"),
    "task manager": ("exe", "taskmgr.exe"),
    "control panel": ("exe", "control.exe"),
    "windows settings": ("uri", "ms-settings:"),
    "microsoft paint": ("exe", "mspaint.exe"),
}


def normalize_name(name):
    return re.sub(
        r"[^a-z0-9]+",
        " ",
        str(name).casefold()
    ).strip()


def get_shortcut_roots():
    roots = []

    for variable in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(variable)

        if base:
            root = (
                Path(base)
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs"
            )

            if root.is_dir():
                roots.append(root)

    return roots


def find_application(app_name):
    query = normalize_name(app_name)

    if not query:
        return None

    query = ALIASES.get(query, query)

    shortcuts = []

    for root in get_shortcut_roots():
        try:
            shortcuts.extend(root.rglob("*.lnk"))
        except OSError:
            continue

    exact = [
        path for path in shortcuts
        if normalize_name(path.stem) == query
    ]

    if len(exact) == 1:
        return exact[0]

    if exact:
        return None

    partial = [
        path for path in shortcuts
        if query in normalize_name(path.stem)
    ]

    return partial[0] if len(partial) == 1 else None


def get_installed_store_apps():
    """Retrieve registered Windows applications using Get-StartApps."""

    command = (
        "Get-StartApps | "
        "Select-Object Name, AppID | "
        "ConvertTo-Json -Compress"
    )

    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                command
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(
                subprocess,
                "CREATE_NO_WINDOW",
                0
            )
        )

        if result.returncode != 0 or not result.stdout.strip():
            return []

        apps = json.loads(result.stdout)

        if isinstance(apps, dict):
            apps = [apps]

        return apps if isinstance(apps, list) else []

    except (
        subprocess.TimeoutExpired,
        subprocess.SubprocessError,
        OSError,
        json.JSONDecodeError
    ):
        return []


def find_store_app(app_name):
    query = normalize_name(app_name)
    query = ALIASES.get(query, query)

    apps = get_installed_store_apps()

    exact = [
        app for app in apps
        if normalize_name(app.get("Name", "")) == query
        and app.get("AppID")
    ]

    if len(exact) == 1:
        return exact[0]

    if exact:
        return None

    partial = [
        app for app in apps
        if query in normalize_name(app.get("Name", ""))
        and app.get("AppID")
    ]

    return partial[0] if len(partial) == 1 else None


def launch_application(app_name):
    query = normalize_name(app_name)

    if not query:
        return {
            "success": False,
            "message": "Please specify an application."
        }

    query = ALIASES.get(query, query)

    # 1. Handle predefined Windows applications.
    if query in BUILT_IN_APPS:
        app_type, target = BUILT_IN_APPS[query]

        try:
            if app_type == "uri":
                os.startfile(target)
            else:
                executable = shutil.which(target)

                if not executable:
                    return {
                        "success": False,
                        "message": f"{target} isn't available on this PC."
                    }

                subprocess.Popen([executable])

            return {
                "success": True,
                "message": f"Opening {app_name.title()}."
            }

        except OSError as error:
            return {
                "success": False,
                "message": f"Couldn't launch {app_name}: {error}"
            }

    # 2. Search Start Menu shortcuts.
    shortcut = find_application(query)

    if shortcut is not None:
        try:
            os.startfile(str(shortcut))

            return {
                "success": True,
                "message": f"Opening {shortcut.stem}."
            }

        except OSError as error:
            return {
                "success": False,
                "message": f"Couldn't launch {app_name}: {error}"
            }

    # 3. Search registered Microsoft Store applications.
    store_app = find_store_app(query)

    if store_app is not None:
        try:
            app_id = store_app["AppID"]

            subprocess.Popen([
                "explorer.exe",
                f"shell:AppsFolder\\{app_id}"
            ])

            return {
                "success": True,
                "message": f"Opening {store_app['Name']}."
            }

        except OSError as error:
            return {
                "success": False,
                "message": f"Couldn't launch {app_name}: {error}"
            }

    return {
        "success": False,
        "message": (
            f"I couldn't find {app_name}. "
            "Make sure it's installed on this PC."
        )
    }
