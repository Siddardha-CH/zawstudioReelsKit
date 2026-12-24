`reels webhook serve` refuses a port outside 0 to 65535 with a clear message instead of a traceback, and `--port 0` prints the real port the server listens on.
