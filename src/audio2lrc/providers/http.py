"""HTTP details shared by the lyrics providers."""

from audio2lrc import __version__

# Some lyrics APIs ask clients to identify themselves.  Only the app name and
# version are sent: nothing about the user or their library.
USER_AGENT = f"audio2lrc/{__version__}"
