"""Демонстрация RC2 или RC3 в локальном браузере."""

import webbrowser

from werkzeug.serving import make_server

import argparse


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rc3", action="store_true")
    args = parser.parse_args()
    from app.defense import create_manager
    version = "RC3" if args.rc3 else "RC2"
    with make_server("127.0.0.1", 0, create_manager(args.rc3), threaded=True) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Подбор замен {version} · {url}\nДля остановки нажмите Ctrl+C.", flush=True)
        webbrowser.open_new_tab(url)
        server.serve_forever()


if __name__ == "__main__":
    main()
