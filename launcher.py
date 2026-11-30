"""
launcher.py — Start BarBoard with Waitress and auto-open browser.
Pattern mirrors the POS launcher.
"""

import sys
import os
import socket
import threading
import time
import webbrowser


def _read_port(default=5050):
    # // PORT env var, falls back to the default if unset or invalid //
    try:
        port = int(os.environ.get("PORT", "").strip() or default)
    except ValueError:
        return default
    return port if 1 <= port <= 65535 else default


PORT = _read_port()
HOST = "0.0.0.0"   # listen on all interfaces — reachable from any device on the LAN
URL  = f"http://127.0.0.1:{PORT}"   # browser still opens localhost on the host machine


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return HOST


def open_browser():
    time.sleep(1.5)
    webbrowser.open(URL)


def show_error(msg):
    """Show a native error dialog on Windows; fall back to stderr on other OS."""
    print(f"[ERROR] {msg}", file=sys.stderr)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                str(msg),
                "BarBoard — Startup Error",
                0x10,  # MB_ICONERROR
            )
        except Exception:
            pass


def check_dependencies():
    """
    Verify required packages are importable before attempting to start the server.
    Returns a list of missing package names (empty = all good).
    Only runs this check when NOT frozen (exe bundles everything itself).
    """
    if getattr(sys, "frozen", False):
        # //PyInstaller exe — all deps are bundled; skip pip-level check//
        return []

    required = {
        "flask":      "Flask",
        "waitress":   "waitress",
        "flask_wtf":  "Flask-WTF",
        "werkzeug":   "Werkzeug",
    }
    missing = []
    for module, pkg_name in required.items():
        try:
            __import__(module)
        except ImportError:
            missing.append(pkg_name)
    return missing


def main():
    # // `BarBoard.exe --reset-password` is a recovery command, not a server start //
    if "--reset-password" in sys.argv:
        import cli
        sys.exit(cli.main(sys.argv[1:]))

    # //When frozen: chdir to the exe's folder (not _MEIPASS which is a temp dir)//
    # //When dev: chdir to the script's folder//
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(os.path.abspath(sys.executable)))
    else:
        os.chdir(os.path.dirname(os.path.abspath(__file__)))

    # //Check dependencies upfront so the error message is clear and helpful//
    missing = check_dependencies()
    if missing:
        pkg_list = ", ".join(missing)
        show_error(
            f"Missing required packages: {pkg_list}\n\n"
            "Run:  pip install -r requirements.txt\n\n"
            "If you just installed them, make sure you are using\n"
            "the same Python environment where BarBoard is installed."
        )
        sys.exit(1)

    try:
        from app import app
        from database import DB_PATH, stray_db_warning
        from waitress import serve

        local_ip = get_local_ip()
        print("=" * 56)
        print("  BarBoard — Bar Staff Scheduling & Time Clock")
        print("=" * 56)
        print(f"  Local:    {URL}")
        print(f"  Network:  http://{local_ip}:{PORT}")
        print(f"  Data:     {DB_PATH}")
        if stray_db_warning():
            print(f"  WARNING:  {stray_db_warning()}")
        print("  Press Ctrl+C to stop the server.")
        print("=" * 56)

        # Open browser after short delay
        t = threading.Thread(target=open_browser, daemon=True)
        t.start()

        serve(app, host=HOST, port=PORT, threads=8)

    except OSError as exc:
        if "address already in use" in str(exc).lower() or exc.errno in (98, 10048, 10013):
            msg = (
                f"Port {PORT} is already in use.\n\n"
                "BarBoard may already be running.\n"
                f"Try opening: {URL}\n\n"
                "To use a different port, set the PORT environment variable."
            )
        else:
            msg = f"Failed to start server:\n{exc}"
        show_error(msg)
        sys.exit(1)

    except ImportError as exc:
        show_error(
            f"Missing dependency: {exc}\n\n"
            "Run:  pip install -r requirements.txt"
        )
        sys.exit(1)

    except Exception as exc:
        show_error(f"Unexpected error:\n{exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
