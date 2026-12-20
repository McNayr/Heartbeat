"""Read-only data sources. Each module exposes a small class with no side effects
on the stores it reads (SQLite is opened with ``mode=ro`` URIs, files are only read)."""
