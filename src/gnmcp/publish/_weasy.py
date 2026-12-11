"""Child process that turns HTML on stdin into PDF on stdout.

WeasyPrint runs here rather than in the server process because it needs
Pango from Homebrew, which macOS only finds if DYLD_FALLBACK_LIBRARY_PATH is
set when the process starts (see pdf._child_env).
"""
import sys

from weasyprint import HTML
from weasyprint.urls import URLFetcher


def main() -> None:
    html = sys.stdin.buffer.read().decode("utf-8")
    # Only inline data: resources. Nothing is fetched from the network or disk.
    fetcher = URLFetcher(allowed_protocols={"data"})
    sys.stdout.buffer.write(HTML(string=html, url_fetcher=fetcher).write_pdf())


if __name__ == "__main__":
    main()
