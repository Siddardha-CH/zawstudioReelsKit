`reels check` refuses an `audio_lufs` that ffmpeg cannot make, so it must be from -70 to -5. Before, the check passed and the render stopped with a raw ffmpeg error.
