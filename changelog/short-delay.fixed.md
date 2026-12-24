`delay()` refuses a delay shorter than one sample with a clear `ValueError` instead of a NumPy error, and a `sidechain()` hit before zero lowers the start of the music with the rest of its curve.
