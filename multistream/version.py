"""Single source of truth for the app version.

Bump this before building a new installer (e.g. "3.0.1" for a fix, "3.1.0" for a
feature, "4.0.0" for a big release). build_exe.bat reads it for the exe's
file properties and the Setup file name; the app shows it in the footer.
"""

APP_VERSION_NUMBER = "3.0.0"
