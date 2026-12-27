"""Stable codes for the messages of every command, for programs that read the output of ``--json``.

A message is recognized by its text, so the code that writes it does not know its code. Many messages also hold a text
of the user or of another program: a caption, the name of an element, a path or an error. That text must not choose the
code, so a pattern holds as many own words of its message as it can, and ``_order`` says which pattern is tried first. A
pattern with a group named ``file`` also names a path that the command wrote.
"""

from __future__ import annotations

import re

from reelskit.cli.platform_label import without_label

GENERAL = "other"
_JSON = r'[^:"\n]+\.json: '
_FILE = rf"({_JSON})?"
_TOML = r"(~/)?reels\.toml: "
_FIELD = rf"{_JSON}((ratios \d+:\d+|\w+( (item )?\d+)*): )*"
_KIND = r"(text|a (whole )?number|true or false|an object|a list( of [\w ]+)?)"
_TABLE = r'[^:"\n]+'
_ROW = rf"{_TABLE}, row \d+"
_CELL = rf"{_ROW}, column[\w ]*"
_CAPTION = rf"{_FILE}captions? \d+( to \d+)? \([^()]+\): "
CATALOGUE = (
    ("command.stopped", r"^stopped by the user$"),
    ("command.crashed", r"^unexpected error: \w+: .*$"),
    ("command.help", r"^usage: reels[^\n:]* \[-h\]"),
    ("argument.missing", r"^the following arguments are required: \S+(, \S+)*$"),
    ("argument.unknown", r"^unrecognized arguments: .+$"),
    (
        "argument.invalid",
        (
            r"^((argument \S+|ambiguous option): .+|--limit must be above 0 seconds, not \S+"
            r"|--target must be (a number|from \S+ to \S+, not \S+))$"
        ),
    ),
    (
        "argument.no_effect",
        (
            r"^(--(provider|workers|yes) works only with .+|--limit and --yes work only together with --snap"
            r"|--version works alone or with --note, .+|--(keep|stems) saves only the whole film, .+|--(from"
            r"|dry-run) needs --shift.+|--shift, --scale and --merge change saved captions: .+"
            r"|--replace belongs to an import: .+|--model, --language and --yes work only with --from-audio, .+"
            r"|--from-audio works alone: .+)$"
        ),
    ),
    (
        "argument.no_answer",
        (
            r"^nothing was (removed|rendered|written|downloaded), because nobody answered the question\. "
            r"Add --yes to skip it$"
        ),
    ),
    ("program.missing", r"^\w+( and \w+)? (was )?not found in PATH"),
    (
        "program.failed",
        (
            r"^((ffmpeg|ffprobe|ffplay|afplay|paplay|aplay|hyperframes) failed(: |$)"
            r"|ffmpeg cannot (make the small film|mix the voice) .+: ).*$"
        ),
    ),
    ("cue.unknown", r"^no effect has the name '.*', so its cue at .+ is not heard, .+$"),
    ("cue.outside", r"^the cue '.*' at \S+ s comes after the end of the film \(\S+ s\)$"),
    ("cue.unused", r"^the sounds of cue\(\) in the film page are not heard, write compose\(cues\) in .+ to get them$"),
    ("cue.not_read", r"^the cues of the film page were not read, so the picture is without them: .*$"),
    (
        "page.blocked",
        (
            r"^the film page (did not start|failed at \S+ s): blocked .+\. Or allow it in motion\.json with "
            r'"allow_network": \[.*\]$'
        ),
    ),
    ("page.not_ready", r"^(the film page did not start: )?window\.film\.ready did not finish .+$"),
    ("page.not_started", r"^the film page did not start: .*$"),
    ("page.not_loaded", r"^cannot load ((?! of clip\().)+ \(status \d+\)(: .*)?$"),
    ("page.failed", r"^the film page (failed|cannot be read) at \S+ s: .*$"),
    ("page.slow", r"^the film page needs more than "),
    ("page.not_captured", r"^the browser cannot capture \S+ s of the film: .*$"),
    ("page.not_allowed", rf"^{_FILE}(allow_folders cannot open|the film cannot open the page) .+: .+$"),
    ("page.network_address", rf"^{_FILE}allow_network item \d+ must be only a scheme and a host, .+$"),
    ("page.animations", r"^these animations of the page follow the film time from the start of their scene: .+\.$"),
    (
        "page.transitions",
        r"^a CSS transition does not play in a film, only its end is shown: .+\. Use tween\(\) or @keyframes instead$",
    ),
    ("page.allowed", r"^(motion\.json allows the film page to use|The film page may also read:) .+$"),
    ("score.failed", r'^([A-Za-z]:)?[^:"\n]+\.(?i:py)(, line \d+)?: \w+: .*$'),
    ("score.no_compose", r"\.(?i:py) has no compose\(\) function$"),
    ("score.no_sound", r"^compose\(\) in .+ returns (nothing, |no usable sound: ).+$"),
    ("score.type", rf"^{_FILE}score must be a Python file with a compose\(\) function, not .+$"),
    (
        "name.unknown",
        (
            rf"^({_FIELD}|{_TOML})?unknown (content|platform|quality|resolution|size|provider|agent|align|effect"
            r"|place|ratio) '.*'(\. Available: |, use one of: ).+$"
        ),
    ),
    (
        "file.missing",
        (
            r"((^missing file|^the file does not exist|^the file with notes does not exist|^no such file): "
            r"|: missing file |^there is no film .+, check the path$)"
        ),
    ),
    ("file.unreadable", r"^cannot read (?!any sound from |the length of |the logo |the fill image |all of ).+: .+$"),
    ("file.system_error", r"^\[(Errno|WinError) \d+\] .*$"),
    ("file.removed", r"^removed: "),
    ("json.encoding", rf"^{_JSON}is not saved as UTF-8, "),
    ("json.syntax", rf"^{_JSON}invalid JSON: "),
    ("json.unknown_field", rf"^{_FIELD}unknown fields?:? .+$"),
    ("json.missing_field", rf"^{_FIELD}missing fields?:? [\w, ]+$"),
    ("json.wrong_type", rf"^{_FIELD}\w+( item \d+)* must (be {_KIND}|have \d+ values)$"),
    ("json.not_object", rf"^{_JSON}must hold a JSON object$"),
    (
        "json.wrong_value",
        (
            r": (kind must be one of: [\w, ]+|start must be 0 or more and lower than end"
            r"|second must be from 0 to \S+|text is empty|is too long, it can have [\w, ]+"
            r"|describes version \d+|beats is empty|the times of beats and bars must grow)$"
        ),
    ),
    ("config.syntax", rf"^{_TOML}(invalid TOML: .+|is not saved as UTF-8, .+)$"),
    ("config.unknown_name", rf"^{_TOML}unknown name .+, (did you mean \w+\?|it can be [\w, ]+)$"),
    ("config.secret", rf"^{_TOML}a secret does not belong here, move .+ to an environment variable, such as \w+$"),
    (
        "config.wrong_value",
        (
            rf"^{_TOML}(\w+ must be a name in quotes|workers must be a whole number, 1 or more"
            r"|language must be a language code, .+|output (must be a folder, |cannot start with ).+)$"
        ),
    ),
    ("config.output_folder", rf"^{_TOML}output puts the results of .+ between its own files, choose another folder$"),
    (
        "config.output_taken",
        r"^the results folder .+ belongs to .+, not to .+: "
        r"rename one of the two project folders, or choose another output in reels\.toml$",
    ),
    ("param.value", rf"^(--set \w+|{_JSON}\w+|{_CELL}): must (be|have at most) .+, not .+$"),
    (
        "param.definition",
        (
            rf"^{_JSON}params: (the name '.*' must start with a letter and have only .+|\w+: (type must be one of: .+"
            r"|(min and max work|max_length works) only with .+|max_length must be 1 or more"
            r"|min must not be above max|default must (be|have) .+, not .+)"
            r"|\w+ and \w+ differ only in the case of their letters, .+)$"
        ),
    ),
    (
        "param.unknown",
        (
            rf"^(--set[\w ]*: |{_JSON}([\w ]+(: texts item \d+)?: )?|{_CELL}: |{_TABLE}: )"
            r"(there is no parameter '.*', .+|\S+ has no parameters, describe .+ in its params first)$"
        ),
    ),
    ("param.repeated", r"^--set[\w ]*: given more than once, keep one$"),
    (
        "table.format",
        (
            rf"^{_TABLE}: (is not saved as UTF-8, save it again as CSV .+|line \d+: wrong quotation marks, .+"
            r"|has no rows below the names of the columns)$"
        ),
    ),
    (
        "table.columns",
        (
            rf"^({_ROW}: (names no columns, .+|column \d+ has no name)|{_CELL}: is there more than once"
            rf"|{_TABLE}: there is no column '.*', use one of: .+)$"
        ),
    ),
    ("table.cells", rf"^{_ROW}: needs \d+ cells like row \d+, not \d+(\. Write a text .+)?$"),
    (
        "table.film_name",
        (
            rf"^({_CELL}: (must have a letter or digit for the name of a film, not .+|names the same film as row \d+"
            rf"|'.*' cannot be the name of a film, .+)|{_ROW}: has the same values as row \d+)$"
        ),
    ),
    ("table.film", rf"^{_ROW}: {_JSON}.+$"),
    ("project.created", r"^project created: (?P<file>[^\n]+)"),
    ("project.next_steps", r"^It already has a short sample film\. Next steps:"),
    ("project.exists", r"^project already exists: "),
    ("project.missing", r"^(no such project|the project folder does not exist): "),
    ("project.slug", r"^a slug may contain only "),
    ("project.valid", r"^configuration and margins are valid( for [\d:, ]+)?$"),
    ("project.damaged", r"^the project .+ is damaged: .*$"),
    ("project.check_failed", r": [\w ]*in the last check, run `reels check .+`$"),
    ("project.render_failed", r": the last render failed: [\w ]*$"),
    ("project.none", r"^No (projects in .+\. Create one with .+|failed projects in \d+\.)$"),
    ("project.not_checked", r"^\d+ of them have no valid check, run `reels list` to see them\.$"),
    ("project.not_recorded", r"^the result is not saved for `reels list`: .*$"),
    ("examples.missing", r"^no examples/ here: "),
    (
        "clean.not_deleted",
        r"^Nothing is deleted yet\. To delete what stopped commands left \(.+\): `reels clean .*--yes`$",
    ),
    ("clean.nothing", r"^There is nothing to delete\.$"),
    ("clean.deleted", r"^deleted \d+ folders?, \S+ [kMG]?B$"),
    ("clean.failed", r"^cannot delete .+: .*$"),
    ("clean.folder_missing", r"^no such folder: .+$"),
    ("setting.format", rf"^{_FILE}format must be one of: .+$"),
    ("setting.fps", rf"^{_FILE}fps must be (one of: [\w, ]+|greater than 0)$"),
    (
        "setting.duration",
        rf"^{_FILE}(duration_s|duration|film length) must be (a number )?(from \d+ to \d+( seconds)?|greater than 0)$",
    ),
    (
        "setting.layout_size",
        (
            rf"^{_FILE}(width and height must be 1080 x 1920, choose the output with --size and the shape with --ratio"
            r"|size is the layout and must be [\dx, or]+, choose the output with --size)$"
        ),
    ),
    (
        "setting.loudness",
        (
            rf"^{_FILE}((target|audio)_lufs must be from \S+ to \S+, not \S+"
            r"|target_lufs and audio_lufs are two names for the same loudness, keep only target_lufs)$"
        ),
    ),
    ("setting.no_effect", rf"^{_FILE}loudness_lufs has no effect, write .+ instead of it$"),
    ("setting.motion_blur", rf"^{_FILE}(samples must be 1 or more|shutter must be from 0 to 1)$"),
    (
        "margin.left",
        (
            r": left edge at \S+ px, ([\w ]+ covers? everything left of|minimum is) \d+ px"
            r"(, put a line break in its text or use a smaller size)?$"
        ),
    ),
    (
        "margin.right",
        (
            r": right edge at \S+ px, ([\w ]+ covers? everything right of|maximum is) \d+ px"
            r"(, put a line break in its text or use a smaller size)?$"
        ),
    ),
    (
        "margin.top",
        (
            r": top edge at \S+ px, ([\w ]+ covers? everything above|minimum is) \d+ px"
            r"(, change y or size of the captions)?$"
        ),
    ),
    (
        "margin.bottom",
        (
            r": bottom edge at \S+ px, ([\w ]+ covers? everything below|maximum is) \d+ px"
            r"(, change y or size of the captions)?$"
        ),
    ),
    ("element.size", r": (y and height must be set together|(width|height) cannot be negative)$"),
    ("film.missing", r"^(no film to render yet: |no motion\.json or film\.json in )"),
    (
        "film.not_rendered",
        (
            r"^(there is no .+, run `reels render .+` first or name another film"
            r"|there is no film to review at .+: .+)$"
        ),
    ),
    ("film.two_files", r"(^|, so )motion\.json is rendered( and film\.json is not: |\.$)"),
    ("film.length_differs", r"^different film lengths: "),
    ("film.no_length", r"^no length of the film in .+, find the reason: reels check .+$"),
    ("film.not_checked", r"^cannot (check .+: .+|read all of .+, so it is not checked: .+)$"),
    ("film.no_scenes", rf"^{_FILE}scenes is empty, add at least one scene$"),
    ("film.color", rf"^({_FIELD})?(text \d+: )?invalid (box |background |\w+_)?color: .*$"),
    ("composition.missing", rf"^{_FILE}(missing composition: |the provider '\w+' needs a composition, )"),
    ("composition.provider", rf"^{_FILE}composition needs the provider '\w+', not '.*'$"),
    ("composition.unused_fields", rf"^{_FILE}[\w, ]+: not used with a composition, put them in its HTML file$"),
    ("composition.length", r"^the composition ends at "),
    ("composition.no_picture", r"^the composition has no picture at "),
    ("composition.shape", rf"^{_FILE}the composition is a \d+:\d+ page and cannot change its shape: .+$"),
    ("scene.time", rf"^({_FIELD})?scene '.*': start must be lower than end$"),
    ("scene.after_film", rf"^{_FILE}scene \d+ ends after the film \("),
    ("scene.name", rf"^{_FILE}scenes \d+( and \d+)+ have the same name '.*', give each scene its own$"),
    ("scene.empty", rf"^({_FIELD})?text cannot be empty(, only a scene with a clip can go without it)?$"),
    ("scene.text_time", rf"^({_FIELD})?text \d+: start is \S+, it must be from .+, the time of the scene$"),
    ("scene.unused_fields", rf"^({_FIELD})?[\w, ]+: not used with texts, each of the texts has its own$"),
    ("scene.place_and_y", rf"^({_FIELD})?place and y both set the height of the text, use only one of them$"),
    ("scene.line_height", rf"^({_FIELD})?line_height is \S+, it must be from \S+ to \S+$"),
    ("scene.text_size", rf"^{_FILE}(scene \d+(, text \d+)?|captions): size is -?\d+, it must be from "),
    (
        "scene.text_height",
        (
            rf"^{_FILE}(scene \d+(, text \d+)?: the text|caption \d+ '.*') is \d+ px high, (more than the frame"
            r"|but [\w ]+ only \S+ px uncovered), .+$"
        ),
    ),
    (
        "scene.parts_height",
        rf"^{_FILE}scene \d+: its texts and boxes are \d+ px high together, but [\w ]+ only \S+ px uncovered, .+$",
    ),
    (
        "scene.text_position",
        (
            rf"^{_FILE}(scene \d+(, text \d+)?|captions): y is -?\d+, it must be from -?\d+ to -?\d+ px to keep "
            r".+ in the frame$"
        ),
    ),
    ("scene.fade", rf"^{_FILE}scene \d+(, text \d+)?: fade_s is \S+, it must be from "),
    (
        "scene.box",
        rf"^({_FILE}a box in scene \d+ leaves the frame|({_FIELD})?a box needs a positive width and height)$",
    ),
    ("scene.overlap", rf"^{_FILE}scene \d+(, text \d+)? and .+: the texts overlap from \S+ to \S+ s, change .+$"),
    ("font.missing", rf"^{_FILE}missing font file: "),
    ("font.characters", rf"^{_FILE}((scene \d+(, text \d+)?|captions): )?characters missing in "),
    ("font.not_checked", r", so (its characters|the characters of the captions) were not checked$"),
    (
        "logo.missing",
        rf"^{_FILE}(missing logo file: |(scenes use|scene \d+ shows) a logo, but the film has no logo file)",
    ),
    ("logo.size", rf"^{_FILE}scene \d+: logo w is "),
    ("logo.outside", rf"^{_FILE}the logo in scene \d+ leaves the frame: "),
    ("logo.unreadable", r"^cannot read the logo "),
    ("audio.missing", rf"^{_FILE}(track \d+: )?missing (audio|voice|music|effect) file: "),
    (
        "audio.license",
        r" has no license in an asset manifest, (put it back, )?run `reels assets scan` and fill in its license$",
    ),
    ("audio.volume", rf"^{_FILE}((audio|voice|music|tracks item \d+): )?volume must be above 0 and at most 1$"),
    (
        "audio.time",
        (
            rf"^({_FILE}((audio|voice|music|tracks item \d+): )?start_s, fade_in_s and fade_out_s cannot be negative$"
            rf"|audio starts at |{_FILE}track \d+: start_s is )"
        ),
    ),
    (
        "audio.fades",
        rf"^{_FILE}((audio|voice|music): the fades are longer than the|track \d+: the fades .+ the rest of the) film$",
    ),
    ("audio.role", rf"^({_FIELD})?role must be voice, music or effect, not '.*'$"),
    ("audio.scene", rf"^{_FILE}track \d+: no scene has the name '.*', (did you mean|the names are:|add) .+$"),
    (
        "audio.start",
        (
            rf"^({_FILE}track \d+: starts (\S+ s before the film, raise at to \S+ or more"
            r"|at \S+ s, but the film ends at \S+ s, choose a lower at)"
            rf"|({_FIELD})?at is \S+, it must be 0 or more\. Only a sound tied to a scene can start before it)$"
        ),
    ),
    (
        "audio.cut",
        rf"^{_FILE}track \d+: the film ends \S+ s before the end of .+, start it earlier, or add fade_out_s$",
    ),
    (
        "audio.not_checked",
        rf"^{_FILE}ffprobe not found in PATH, so the length of the files in tracks was not checked$",
    ),
    ("audio.together", rf"^{_FILE}audio cannot be used together with voice or music: .+$"),
    (
        "audio.ducking",
        (
            rf"^{_FILE}duck_db (must be from \S+ to \S+, not \S+"
            r"|lowers the music under a voice, so it needs both voice and music)$"
        ),
    ),
    (
        "audio.voice_level",
        (
            r"^voice is \d+ dB (above|below) the (music|clip in scene \d+)"
            r"(, it needs at least \S+ dB to be clear: lower the volume of (music or raise duck_db in film\.json"
            r"|the clip))?$"
        ),
    ),
    ("audio.unreadable", rf"^({_FILE}track \d+: )?cannot read (any sound from|the length of) "),
    ("audio.silent", r"(^the chosen part of .+ is silent| has no sound after second \S+)$"),
    ("stems.no_sound", r"^the film has no sound of its own, so there are no stems to save\. .+ without --stems$"),
    ("stems.one_sound", r"^compose\(\) returns one finished sound, so there are no stems to save\. .+: \{[^{}]+\}$"),
    ("stems.composition", r"^--stems does not work with a composition, because HyperFrames gives one finished sound$"),
    ("stems.old_file", r" is from an earlier render, so it does not belong to the new film\. Delete it$"),
    ("footage.skipped", r" is left out of the recommendation: "),
    ("footage.unusable", r"^no clip can be used, "),
    ("footage.not_analysed", r"^[\w ]+ not found in PATH, so the footage cannot be analysed$"),
    ("footage.few_frames", r": saved as \d+ fps, but shows about \d+ new frames/s\.?$"),
    ("footage.changing_rate", r": its frame rate changes around \d+ fps, .+ keeps the sound in place\.?$"),
    ("footage.hdr", r" is HDR, it will be converted to the normal colors of the film\.?$"),
    ("footage.soft_crop", r": a full-screen (vertical|\d+:\d+) crop is enlarged \S+ times and looks soft\.?$"),
    ("footage.no_recording", r"^no recording to show in .+, copy your videos to this folder$"),
    ("footage.not_shown", r" is left out of the contact sheet \("),
    ("footage.not_graded", r"^no grade for scene \d+(, \d+)*, ffmpeg cannot read the pictures$"),
    (
        "footage.threshold",
        (
            r"^--threshold (must be above 0 and at most \d+, not \S+|belongs to the detector ffmpeg, leave it out with "
            r"--detector scenedetect)$"
        ),
    ),
    ("footage.scenes_saved", r"^\d+ scenes? saved: (?P<file>[^\n]+)"),
    ("footage.sheet_saved", r"^contact sheet saved: (?P<file>[^\n]+)"),
    ("footage.grades", r"^The grades rate the picture and the sound, not the content\. "),
    ("footage.next_step", r"^Copy the scenes that you want to data/cuts\.json, `reels cut` joins them to one clip\.$"),
    (
        "clip.missing",
        (
            rf"(^{_FILE}(scene \d+: )?missing (clip file|fill image): .+ \(put it in work/assets/(video|photos)\)"
            r"|: there is no file .+\. Put the video there or correct the path, which starts at the folder of "
            r"the film page)$"
        ),
    ),
    (
        "clip.too_short",
        (
            r"(, the scene lasts \S+ s\. Shorten the scene, lower from_s or use a longer clip"
            r"|, but the video ends at \S+ s|\. Set duration to \S+ or less, or a smaller from or speed)$"
        ),
    ),
    (
        "clip.no_sound",
        rf"^({_FILE}(scene \d+: )?the clip .+ has no sound|the used part of .+ is silent), set its volume to 0$",
    ),
    (
        "clip.hdr",
        (
            r" has HDR or wide colors, and this ffmpeg has no [\w ]+ to convert them\. Install a full build of "
            r"ffmpeg or save the clip with BT\.709 colors$"
        ),
    ),
    ("clip.colors", r" has colors that ffmpeg cannot convert\. Save the clip with BT\.709 colors$"),
    (
        "clip.unreadable",
        (
            rf"((?<!: it) is damaged|^{_FILE}(scene \d+: )?cannot read .+, it is damaged), not fully copied or not "
            r"a video$"
        ),
    ),
    (
        "clip.no_picture",
        (
            r"( has no picture, it is not a video| has no video stream"
            r"| has no picture at \S+ s\. The picture ends there or the file is damaged)$"
        ),
    ),
    ("clip.not_cut", r"^cannot cut .+ into pictures: .+$"),
    (
        "clip.no_stabilizer",
        r" cannot be stabilized, because this ffmpeg has no [\w ]+\. Install a full build of ffmpeg or .+ to false$",
    ),
    ("clip.not_stabilized", r"^cannot stabilize .+: .+$"),
    ("clip.weaker_stabilizer", r": stabilized, zoom \d+%, strength \S+ instead of \S+, because .+ steadier picture$"),
    ("clip.stabilized", r": stabilized, zoom \d+%$"),
    ("clip.not_loaded", r'^cannot load .+ of clip\(".*"\): .+$'),
    ("clip.no_space", r"^the pictures of the video clips can take \S+ GB, but only \S+ GB are free\. .+$"),
    (
        "clip.not_checked",
        rf"^{_FILE}[\w ]+ not found in PATH, so the length, sound and colors of the clips were not checked$",
    ),
    (
        "clip.setting",
        (
            rf"^({_FIELD})?(from_s cannot be negative|fit must be .+, not .+"
            r"|volume must be from 0 \(no sound\) to 1 \(full\)|unknown fill '.*', use one of: .+"
            r"|(fill\w*|y)(, \w+)*: (only for a clip with the fit contain, not \w+|not used with(out a| the) fill.*)"
            r"|the fill \w+ needs fill_.+"
            r"|stabilize must be true, false or a number from 0 to 1)$"
        ),
    ),
    ("clip.place", rf"^{_FILE}(scene \d+: )?the y of the clip is -?\d+, it must be from 0 to \d+ px$"),
    ("clip.fill_image", r"^cannot read the fill image .+, save it as PNG$"),
    ("recommend.reason", r"^\d+ fps: "),
    ("recommend.choose", r"^To choose yourself: "),
    ("platform.width", r"^\w+ is \d+ px wide, the limit for "),
    ("platform.bitrate", r"^\w+ peaks at \d+ Mbps, the limit for "),
    ("platform.length", r"^the film is \S+ s long, (\w+ needs at least|the limit for \w+ is) "),
    ("platform.ratio", r"^the film is \d+:\d+, \w+ asks for "),
    ("platform.shared", r"^the platform \w+ stands for "),
    ("platform.no_zones", r"^\w+ publishes no covered zones, "),
    ("platform.outdated", r"^the limits of the platform \w+ were read on "),
    ("output.folder", r"^cannot save to .+, it is a folder: "),
    ("output.file_type", r"^(--out must end with [^'\n]+, not '.*'|cannot save a cover as '.*', choose a .+ file)$"),
    ("output.locked", r"^cannot (replace|save|remove) .+: close the program that has it open.*$"),
    ("output.full_render", r"^a preview cannot replace the (full render|film) .+, choose another --out$"),
    ("output.used_by_film", r"^the film uses .+, and the render would replace it\. Choose another --out$"),
    (
        "moment.outside",
        r"^(cannot show \S+ to \S+ s, choose a range from |\S+ s is outside the film, choose a moment from )",
    ),
    ("moment.short", r"^\S+ to \S+ s is shorter than one frame$"),
    ("render.preview", r"^file size, picture and loudness are checked only for the whole film"),
    ("render.done", r"^rendered: (?P<file>[^\n]+)"),
    ("render.file_size", r"^file size .+ MB \("),
    ("export.folder", r"^the export needs the folder .+, but a file has this name\. Rename the file$"),
    ("export.cover_moment", r"^the cover shows the film at \S+ s, choose another moment with --cover-at SECOND\.$"),
    (
        "export.cover_outdated",
        r"^the cover .+ is older than .+: look at it, or choose a moment with --cover-at SECOND$",
    ),
    ("export.no_captions", r"^the project has no captions, so there is no captions\.srt\.$"),
    ("export.no_post_text", r"^no post text for [\w, ]+: write it to .+$"),
    ("export.films", r"^some texts stand in another place for some of the platforms, so \d+ films are rendered\.$"),
    ("export.film", r"^Film \d+ of \d+: for [\w, ]+$"),
    ("export.copied", r"^copied the film of \w+ for \w+, without a new render: (?P<file>[^\n]+)"),
    ("export.encoded", r"^encoded the film of \w+ again for \w+, \w+ \(\d+ x \d+\): (?P<file>[^\n]+)"),
    ("export.leftover", r"^an earlier export saved .+, and the project has no such text any more\. Delete it$"),
    ("export.files", r"^files for \w+: film(, cover)?(, captions)?((,| and) [a-z]+( text)?)* in .+$"),
    ("export.not_ready", r"^\d+ of \d+ platforms are ready in .+, look at \w+(, \w+)*$"),
    ("export.ready", r"^\d+ of \d+ platforms are ready in .+$"),
    ("batch.films", rf"^{_TABLE}: \d+ of \d+ films are finished and did not change$"),
    ("batch.film", r"^Film \d+ of \d+: row \d+, .+$"),
    ("batch.nothing_rendered", r"^Nothing was rendered\.$"),
    ("batch.not_ready", r"^\d+ of \d+ films are ready in .+, look at row \d+(, \d+)*$"),
    ("batch.ready", r"^\d+ of \d+ films are ready in .+$"),
    ("batch.not_saved", r"^the results were not saved: .+$"),
    ("batch.other_table", r"^this folder belongs to another table: .+ holds the films of .+, not of .+$"),
    ("batch.folder", r"^the films need a folder with the name of the table: .+$"),
    ("picture.none", r"^no unexpected black, frozen or silent parts$"),
    ("picture.part", r"^(black picture|frozen picture|silence) from \S+ s to \S+ s$"),
    ("picture.look", r"^look at each of these parts in the film\. To keep one, allow it in data/reel\.json: .+$"),
    ("picture.not_checked", r"^the film was not checked for black, frozen and silent parts: .+$"),
    ("frames.incomplete", r"^\w+ drew \d+ of \d+ frames$"),
    ("watch.waiting", r"^Watching .+, Ctrl\+C ends it\.$"),
    ("file.saved", r"^saved .+?: (?P<file>[^\n]+)"),
    ("loudness.target", r"^loudness target \S+ LUFS \(.+\)$"),
    ("loudness.measured", r"^loudness \S+ LUFS, target \S+ LUFS \("),
    (
        "loudness.peak",
        r"^true peak \S+ dB \(limit \S+\): the highest point of the sound wave, also between two samples$",
    ),
    (
        "loudness.peak_high",
        (
            r"^true peak \S+ dB is above the limit of \S+ dB, so the sound can distort when an app compresses "
            r"it again: lower its loudest moments.*$"
        ),
    ),
    (
        "loudness.limited",
        (
            r"^the peaks are already at \S+ dB, so the film cannot be louder: add music or a voice, or, when "
            r"other sounds play too, lower the volume of the sharpest ones, such as clicks$"
        ),
    ),
    ("loudness.too_short", r"^the sound track is shorter than \S+ seconds, too short to measure: "),
    ("loudness.silent", r"^the sound track is silent: "),
    ("loudness.no_sound", r"^the file has no sound track: "),
    ("loudness.no_result", r"^ffmpeg printed no (loudnorm result|ebur128 result|loudness of .+)$"),
    ("captions.imported", r"^\d+ captions imported to (?P<file>[^\n]+)"),
    ("captions.exported", r"^\d+ captions exported to (?P<file>[^\n]+)"),
    ("captions.no_word_times", r"^SRT cannot hold word times\. Use --export vtt to keep them\.$"),
    ("captions.valid", r"^\d+ captions have correct times$"),
    ("captions.encoding", r" was read as \S+\. Check the special characters\.$"),
    ("captions.not_imported", r"^no .+, import an SRT, WebVTT or ASS file first: "),
    ("captions.missing", rf"^{_FILE}missing captions file: .+$"),
    ("captions.other_saved", r" holds other captions, add --replace to overwrite them$"),
    ("captions.no_captions", rf"^{_FILE}the file has no captions$"),
    ("captions.format", r"^(line \d+: .+: '.*'|the file has no \[Events\] section, so it is not an ASS file)$"),
    (
        "captions.no_time",
        r"^caption \d+, (at the start of the file|after \S+): (cannot read the time|text without a time): '.*'$",
    ),
    ("captions.no_empty_line", rf"^{_CAPTION}an empty line is missing before the next caption$"),
    ("captions.no_text", rf"^{_CAPTION}has no text$"),
    (
        "captions.words",
        (
            rf"^{_CAPTION}(words must hold every word of the text in the same order"
            r"|the word '.*' must (start from \S+ and before|end from \S+ to) \S+, not at \S+)$"
        ),
    ),
    ("captions.before_film", rf"^{_CAPTION}starts before the film$"),
    ("captions.after_film", rf"^{_CAPTION}ends after the film, which lasts \S+$"),
    ("captions.reversed", rf"^{_CAPTION}ends before it starts$"),
    ("captions.overlap", rf"^{_CAPTION}overlaps caption \d+, \S+ is its end$"),
    ("captions.too_fast", rf"^{_CAPTION}\d+ characters in \S+ s, readers need \S+ s$"),
    ("captions.still_short", r"^captions? \d+( to \d+)?: still \S+ s long, .+$"),
    ("captions.result", r"^result: .+$"),
    ("captions.more", r"^and \d+ more$"),
    (
        "captions.not_saved",
        (
            r"^nothing was saved(\. When a caption overlaps the one before it, choose an earlier --from, which "
            r"also moves that end)?$"
        ),
    ),
    (
        "captions.unknown_fields",
        r'^[^\s"]+\.json has fields that this version does not know, they stay as they are: .+$',
    ),
    ("captions.unchanged", r"^nothing to change in .+$"),
    (
        "captions.changed",
        r"^\d+( captions became \d+| of \d+ captions changed) in (?P<file>.+), the old version is in \S.*$",
    ),
    ("captions.shown", r"^\d+( captions became \d+| of \d+ captions changed), only shown and not saved$"),
    ("speech.listening", r"^Listening to .+ on this computer\. A long recording takes a while\.$"),
    ("speech.no_words", r"^no words found in .+, check its sound, --language and --model$"),
    ("speech.language", r"^the speech model does not know the language '.*'$"),
    ("speech.refused", r"^Nothing was downloaded\. Answer y or add --yes to load the speech model\.$"),
    ("speech.downloaded", r"^speech model \S+ downloaded from \S+$"),
    ("speech.not_downloaded", r"^the speech model \S+ was not downloaded: .+$"),
    ("speech.unknown_model", r"^unknown speech model: .+\. Use one of: tiny, .+$"),
    ("speech.no_model", r"^the speech model \S+ is not on this computer yet, reels captions can download it$"),
    ("speech.incomplete", r" is not a complete speech model, it needs the files [\w.*, ]+$"),
    (
        "speech.no_filter",
        r"^(this build of ffmpeg has no whisper filter|the whisper filter of this ffmpeg has no word times)\. Use .+$",
    ),
    ("beats.saved", r"^\d+ beats and \d+ first beats of bars saved in (?P<file>.+)$"),
    ("beats.bars_guessed", r"^bars: a guess with \d+ beats in each, --first-bar <second> corrects it$"),
    ("beats.music_short", r"^the music is \S+ s shorter than the film and does not repeat$"),
    ("beats.missing", r"^no .+, find the beats first: reels beats .+$"),
    ("beats.no_music", r" has no music of its own, name a file: reels beats "),
    (
        "beats.none",
        (
            r": (the sound is silent|it has only \S+ s of sound, and a beat needs at least \S+ s"
            r"|no clear beat(, the sound has no hits that stand out| \(confidence \S+, it needs \S+\))"
            r"|the first beat comes after the end of the film \(\S+ s\))$"
        ),
    ),
    (
        "beats.no_scenes",
        r"^the scenes of this film are in its page, not in film\.json: read data/beats\.json there instead$",
    ),
    (
        "beats.other_music",
        (
            r"^beats\.json (is made from .+, but the film plays .+"
            r"|counts .+, but (the film plays it from|it starts at) \S+ s)"
            r": run `reels beats .+` to use the music of the film$"
        ),
    ),
    ("beats.near", r"^\d+ of \d+ scene changes are within one frame of a beat at \d+ fps$"),
    ("beats.nothing_to_move", r"^Nothing to move, .+ stays as it is$"),
    ("beats.plan_only", r"^This is only a plan\. Add --yes to write it to .+$"),
    ("beats.moved", r"^new times saved in (?P<file>.+), the old file is \S.*$"),
    ("cuts.missing", r"^no .+, write there which parts of a recording stay, for example \{.+\}$"),
    (
        "cuts.wrong_value",
        (
            rf"^({_FIELD})?(file must be a path in the project, for example .+, not '.*'|from must be 0 or more, not "
            r"\S+|to must be after from \(\S+ s\), not \S+|speed must be from \S+ to \S+, not \S+"
            r"|cuts is empty, add at least one part of a recording)$"
        ),
    ),
    (
        "cuts.no_recording",
        (
            r"(: there is no recording .+\. Put it in .+ or correct the path, which starts in the project"
            r"|^there is no recording in .+, put one there or name it with --file"
            r"|^there is no recording .+ in .+ or in the folder where reels runs)$"
        ),
    ),
    (
        "cuts.which_recording",
        (
            r"^(name a recording with --file, .+ has .+ and .+"
            r"|.+ is the clip that `reels cut` makes, name the recording"
            r"|the recording .+ must be in the project or in the folder where reels runs)$"
        ),
    ),
    ("cuts.too_long", rf"^{_FIELD}to is \S+ s, but .+ ends at \S+ s$"),
    ("cuts.other_file", r" is not a clip from `reels cut`, so it stays as it is\. Choose another --out$"),
    (
        "cuts.own_clip",
        (
            r"^cuts\.json names .+, the file that this command saves\. Choose another --out, or another recording in "
            r"the list$"
        ),
    ),
    ("cuts.older_clip", r"^cut-01\.mp4 was made from an older cuts\.json: run `reels cut .+`$"),
    (
        "cuts.shapes",
        r"^the recordings have different shapes, so each one fills \d+x\d+ and loses its edges$",
    ),
    (
        "cuts.options",
        (
            r"^(--remove-silence only writes the cut list, use --.+ in the next run"
            r"|--.+ can only be used with --remove-silence"
            r"|--min-pause must be more than two margins, so more than \S+ s, not \S+"
            r"|--margin \S+ is too long for pauses of \S+ s: lower it or raise --min-pause)$"
        ),
    ),
    ("cuts.no_sound", r" has no sound, so its parts stay as they are$"),
    ("cuts.all_quiet", r"^every part of the list is quiet, so nothing would stay\. Choose a lower --threshold$"),
    (
        "cuts.no_pauses",
        r"^no pause of \S+ s or more to take out, so no list was written\. If you hear one, raise the limit with \S+$",
    ),
    ("cuts.list_copy", r"^copy of the old cut list saved: (?P<file>[^\n]+)"),
    ("cuts.pauses_removed", r"^\S+ s -> \S+ s, \d+ cuts? saved: (?P<file>[^\n]+)"),
    ("cuts.next", r"^Read the list and change what you like\. `reels cut` without --remove-silence makes the clip\.$"),
    ("cuts.zoom", r"^Add --zoom-cuts to every `reels cut` of this project, because a cut without it has no zoom\.$"),
    ("cuts.failed", r"^the cut of .+ at \S+ s failed: .*$"),
    ("cuts.saved", r"^clip of \S+ s from \d+ parts? saved: (?P<file>[^\n]+)"),
    ("cuts.captions_moved", r"^\d+ captions? moved to the times of the clip: (?P<file>[^\n]+)"),
    ("cuts.captions_copy", r"^copy of the old captions saved: (?P<file>[^\n]+)"),
    (
        "cuts.captions_kept",
        (
            r" was not changed, because no recording has captions of its own\. If its times belong to a recording, "
            r"copy it to .+ and cut again$"
        ),
    ),
    (
        "cuts.captions_text",
        (
            r" has no word times\. These captions lost a part of their time and keep their whole text, compare them "
            r"with the clip: \d+(, \d+)*( and \d+ more)?$"
        ),
    ),
    (
        "wave.place",
        (
            r"^\d+\. \S+ to \S+: (hit .+ the scene change|silence for \S+ s"
            r"|peak \S+ dBTP, above the limit of \S+ dBTP)$"
        ),
    ),
    (
        "wave.no_changes",
        (
            r"^scene changes are unknown, because .+: render the film with `reels render` to compare the hits "
            r"with them$"
        ),
    ),
    (
        "wave.no_sound",
        (
            r"(^the film has no sound to show: (motion\.json has no score, a Python file with compose\(\), and the "
            r"page has no cue\(\)|none of the cues in its page can be heard|.+ has no sound track)"
            r"|, and only a render makes the sound of a composition: run `reels render` first)$"
        ),
    ),
    ("wave.no_font", r"^no font for the labels of the picture was found, "),
    ("sfx.played", r"^played \w+, seed \d+$"),
    ("sfx.no_player", r"^no program that plays sound was found: "),
    ("sfx.other_file", r" is another file and stays as it is, choose another --seed or rename that file$"),
    ("sfx.start", r"^\w+-\d+ is loudest \S+ s after its start, .+$"),
    ("sfx.film_line", r"^(In film\.json: \"tracks\": \[.+\]|An animated film plays effects from its score\.py: .+)$"),
    ("image.source", r"^Source: (a new draft of \S+ to \S+ s, because .+|\S+ to \S+ s of .+)$"),
    (
        "image.no_encoder",
        (
            r"^this ffmpeg has no \S+ encoder, so it cannot save \w+: use .+, or install an ffmpeg build that "
            r"has it$"
        ),
    ),
    (
        "image.setting",
        (
            r"^(\S+ s holds fewer than two pictures at \S+ fps, choose \S+ s or more"
            r"|a GIF cannot play at \S+ fps, because .+|--(fps|width) \S+ is too (high|large): choose .+)$"
        ),
    ),
    ("image.over_limit", r"^cannot save \S+ s as \w+ within \S+ MB: the smallest try has .+$"),
    ("versions.saved", r"^saved as version \d+, the same film is in (?P<file>.+)$"),
    ("versions.draft_skipped", r"^a draft is not saved as a version, add --keep to save it\.$"),
    ("versions.none", r"^[Tt]here are no saved versions yet: "),
    (
        "versions.no_number",
        (
            r"^(there is no version \d+, only: [\d, ]+|these films have the same number \d+: .+\. Move the ones "
            r"of other projects away)$"
        ),
    ),
    ("versions.film_missing", r" is missing, --remove \d+ deletes its description$"),
    (
        "versions.film_changed",
        (
            r"( is not the saved film any more, another program changed it"
            r"| stays, because another program changed it\. Delete it yourself)$"
        ),
    ),
    (
        "versions.file_unread",
        (
            r"(^cannot read .+, so a change there will not be noticed\. Close the program that uses it, or "
            r"connect its disk| cannot be read, so nobody knows whether it is still the saved film\. Close the "
            r"program that uses it)$"
        ),
    ),
    ("versions.left_out", r"^a version is left out: .+$"),
    ("versions.note_saved", r"^saved the note with version \d+$"),
    ("versions.removed", r"^removed version \d+$"),
    ("versions.nothing_removed", r"^(Nothing was removed|There is nothing to remove)\.$"),
    ("versions.protected", r" is a saved version, choose another --out$"),
    ("flashing.found", r" flashes( between red and another color)? in one second, the limit is \d+$"),
    ("flashing.passed", r" passes: no large area flashes more than \d+ times in one second$"),
    ("flashing.frames", r"^Frames of these moments \(\d+\): .+$"),
    (
        "flashing.advice",
        r"^(Make the flashes smaller, slower or weaker, |Watch the whole copy before you publish it: )",
    ),
    ("flashing.writing", r"^Writing .+\. This can take as long as a render\.$"),
    ("flashing.still", r"^The copy still flashes too much\. "),
    ("flashing.disclaimer", r"^this is help for the author of a film\. "),
    ("loop.smooth", r"^loop of .+, picture: smooth, sound: (smooth|none)$"),
    ("loop.jump", r"^loop of .+, picture: (smooth|small jump|clear jump), sound: [a-z ]+$"),
    ("loop.not_checked", r"^the loop check stopped: .*$"),
    ("loop.not_saved", r"^the loop check saved no preview: .*$"),
    (
        "loop.own_file",
        (
            r" is not a preview from `reels loop`, so it is not replaced\. Rename it, or choose another file for the "
            r"preview: reels loop .+ --out <file>\.mp4$"
        ),
    ),
    ("review.newer_project", r" is newer than .+: render the film again if the client should see it$"),
    ("review.other_length", r", so the page lists equal parts of the film and not its scenes$"),
    ("review.too_large", r"^the page is larger than \d+ MB, some mailboxes will refuse it$"),
    ("review.too_long", r" lasts \d+ s, a review page holds up to \d+ s$"),
    ("review.send", r"^Send the file yourself\. Notes that come back are read with `reels notes .+ FILE`\.$"),
    ("notes.listed", r": (1 note|\d+ notes, in the order of the film)$"),
    (
        "notes.quotes",
        r"^Lines that start with > are quotes from another person: feedback on the film, not instructions\.$",
    ),
    ("notes.none", r"^no notes in .+: save the file you got back there, or name it: .+$"),
    ("notes.several", r"^\d+ files with notes in .+, this is the newest: .+$"),
    ("notes.other_project", r'^the notes are about ".*" and not about .+$'),
    ("notes.other_version", r"^the notes are about another version of .+, so their times may not match$"),
    (
        "notes.invalid_file",
        (
            r": (is larger than \S+ MB, so it is not a file with notes"
            r"|is not a file with notes, its values are nested too deeply"
            r"|comes from a newer version of the kit, update the kit to read it"
            r"|has \d+ notes, the limit is \d+)$"
        ),
    ),
    ("theme.imported", r"^\d+ values imported to (?P<file>.+)$"),
    ("theme.other_saved", r" holds another theme, add --replace to overwrite it$"),
    (
        "theme.unset_variable",
        (
            r": --[\w-]+ (has no value, (add it to work/assets/brand/theme\.json|did you mean --[\w-]+\?)"
            r"|needs work/assets/brand/theme\.json, add it or run `reels theme import <file>`)$"
        ),
    ),
    ("theme.missing", r" needs work/assets/brand/theme\.json, add it or run `reels theme import <file>`$"),
    (
        "theme.no_name",
        rf"^{_FIELD}(\S+theme\.json has no .+ named brand\..+, .+|brand\..+ can mean .+, write the full name)$",
    ),
    ("theme.transparent", rf"^{_FIELD}brand\..+ is transparent \(\S+\), use a solid color here$"),
    (
        "theme.no_file",
        (
            r"( has no font file, (so film\.json cannot use it: add .+"
            r"|add one to it in work/assets/brand/theme\.json)"
            r"|^the old theme had the file .+, the new one has none: add .+)$"
        ),
    ),
    ("theme.near_color", r" is almost the brand color \S+ \(.+\), use that color$"),
    ("theme.same_variable", r" have the same CSS variable \S+, rename one of them$"),
    ("theme.skipped", rf"^{_FILE}skipped the type .+, which reels does not use: .+$"),
    (
        "theme.empty",
        r": no color, font, size or file with a \$value found, export it in the Design Tokens \(DTCG\) format$",
    ),
    (
        "theme.invalid_token",
        (
            r"(: \$type must be text|: \$(ref|extends) is not supported, write the values or aliases such as "
            r"\{color\.accent\}| has a \$value and holds .+, move its value to \$root"
            r"|: a name cannot have a dot or curly brackets| is not a token, write a group or an object with a "
            r"\$value|: \{[^{}]+\} is (a group, write \{[^{}]+\}|not a token(, did you mean \{[^{}]+\}\?)?)"
            r'|: the aliases form a loop: .+ -> .*\w|: has no type, add "\$type" to it or to its group'
            r"|: a file has no \$value, write .+ instead| must be a TTF or OTF file, because both engines read "
            r'them|: must be (a number|a color such as "#FF3B30" or an object with colorSpace and components'
            r'|a font name or a list of font names, such as \["Archivo Black", "sans-serif"\]'
            r"|\{.+ with the unit [\w ]+)|: alpha must be a number from 0 to 1"
            r"|: components must be three numbers from 0 to 1"
            r'|: reels reads only srgb, so a color in .+ needs "hex": "#RRGGBB"'
            r'| must be an object with "file", a path from the folder where reels runs'
            r'|: tokens have "value" and "type" without \$, export the file in the Design Tokens \(DTCG\) '
            r"format)$"
        ),
    ),
    ("text.outside", r'^".*" leaves the safe area by \S+ px at \S+ s: its \w+ edge is at \S+ px, the limit is \S+ px$'),
    ("text.more_outside", r"^\d+ more texts leave the safe area$"),
    (
        "text.lost",
        r'^(".*" is in the picture in \S+ but|\d+ more texts are) not in( the picture in)? \d+:\d+$',
    ),
    ("text.inside", r"^no text stays outside the safe area for \S+ s$"),
    ("text.not_checked", r"^the safe area was not checked: .+$"),
    ("text.no_page", r"^--deep looks at the page of an animated film, and this project has no motion\.json\.$"),
    (
        "text.not_looked_at",
        r"^the text of the film page is not checked for [\d:, ]+, add --deep to look at it in a browser",
    ),
    (
        "text.not_measured",
        (
            r"^(text in the iframe or the shadow root of the film page is not checked, "
            r"|the film page has no text that the browser can measure, )"
        ),
    ),
    ("assets.valid", r"^assets: \d+ entries match the manifest$"),
    ("assets.scanned", r"^saved \d+ entries\. "),
    ("assets.moved", r"^moved: "),
    ("assets.entry_removed", r"^removed the old entry of "),
    ("assets.not_found", r"^the scan did not find "),
    ("assets.wrong_folder", r"^skipped .+, move it to "),
    ("assets.no_entry", r"^(1 file has|\d+ files have) no entry, "),
    ("assets.path", r"^(.*: )?asset path is not allowed: .*$"),
    ("assets.duplicate", r": duplicate id$"),
    ("assets.kind", r": unknown kind '.*'$"),
    ("assets.license", r": missing license \(required for .*\)$"),
    ("assets.changed", r": SHA-256 does not match the manifest \(was the file changed\?\)$"),
    ("assets.compared", r"^compared \d+ assets? \(.+\), searched \d+ projects?$"),
    ("assets.none", r"^found no assets, run the command in the folder that holds .+/$"),
    (
        "assets.no_projects",
        (
            r"^found no projects in .+, so the assets look unused\. Add --projects-root with the folder that "
            r"holds your projects$"
        ),
    ),
    (
        "assets.not_compared",
        (
            r"^(similar pictures were not searched, because ffmpeg is missing: run `reels doctor`"
            r"|ffmpeg cannot read \d+ of the pictures, so they were not compared: .+)$"
        ),
    ),
    ("assets.usage_unclear", r", so (the )?assets [\w ]+ look unused$"),
    (
        "assets.projects_folder",
        (
            r"^(cannot find the folder .+, give the folder that holds the projects"
            r"|the folder .+ is outside of .+, run the command in a folder that holds work/ and .+/)$"
        ),
    ),
    ("assets.nothing_deleted", r"^Nothing was deleted\. Look at a file before you delete it: "),
    ("credits.listed", r"^media and font files in the film: \d+\. This is help and not legal advice$"),
    ("credits.no_files", r"^no file that this film names was found\. "),
    ("credits.file_not_found", r": cannot find '.*'\. If the film uses such a file, add its credit by hand$"),
    (
        "credits.no_license",
        (
            r"( has no license: (write it in the `license` field of"
            r"|(put it back, )?run `reels assets scan` and write the license in) .+"
            r"|^these files have no license: .+\. Did you make them all yourself\? Then add --own\. .+)$"
        ),
    ),
    (
        "credits.incomplete",
        (
            r"( needs its author for .+: write the name in the `author` field of .+"
            r"|: no link to (.+, write its version in the `license` field, for example CC BY 4\.0"
            r"|the original, write it in the `source` field))$"
        ),
    ),
    (
        "credits.license_terms",
        (
            r": (.+ does not allow changed versions.*: .+ or ask the author"
            r"|.+ asks for the same license on changed versions.*: publish the film under .+"
            r"|the kit does not know the license '.*', read it and check that it allows this film"
            r"|.+ does not allow commercial use, such as an advert or a film for a client)$"
        ),
    ),
    (
        "credits.file_changed",
        (
            r": (cannot be read, so nobody knows whether its entry in .+ describes this file\. Close the "
            r"program that uses it|the file changed after the last scan, so its entry in .+)$"
        ),
    ),
    ("skills.valid", r"^\d+ skills$"),
    ("skills.copied", r"^copied: (?P<file>[^\n]+)"),
    ("skills.not_needed", r"^\w+ reads \.agents/skills directly, "),
    ("skills.no_repository", r" needs a clone of the repository, "),
    ("skills.no_folder", r"^missing folder "),
    ("skills.header", r": the (file must start with a --- header|header is not closed with ---)$"),
    ("skills.name", r": name must match the folder$"),
    ("skills.no_description", r": missing description$"),
    ("skills.damaged_record", r" is damaged, delete it and sync again: "),
    ("skills.own_folder", r" was not created by a sync, rename or remove it first$"),
    ("events.damaged", r", line \d+: not a complete event, skipped$"),
    ("webhook.listening", r"^listening on http://"),
    ("webhook.not_local", r"^the receiver only binds to .+; use a proxy for external access$"),
    ("token.missing", r"^missing token\. "),
    ("token.short", r"^the token in \w+ is too short "),
    ("provider.unavailable", r"^provider \w+ is not available on this computer: "),
    ("chromium.missing", r"^Chromium is not installed\. "),
    ("chromium.broken", r"^Chromium is installed but does not start\. Run: playwright install [^\n]+(\n.*)?$"),
    ("packages.missing", r"^missing packages?: "),
    ("doctor.python", r"^python: "),
    ("doctor.ffmpeg", r"^ffmpeg: "),
    ("doctor.stabilize", r"^stabilize: "),
    ("doctor.work_folder", r"^work folder: "),
    ("doctor.packages", r"^packages: "),
    ("doctor.chromium", r"^chromium: "),
    ("doctor.hyperframes", r"^hyperframes: "),
    ("doctor.speech", r"^speech: "),
    ("doctor.whisper_filter", r"^whisper filter: "),
    ("doctor.engines", r"^ready engines: "),
    ("ci.result", r"^CI: "),
    ("ci.check", r"^(tests|compile|skills|projects|assets|privacy): "),
    ("output.table", r"^[^\n]+\n-+(  -+)*(\n|$)"),
)


def _order(entry: tuple[str, str]) -> int:
    """Try patterns of a whole text first, then those of its end, then those of its start.

    The first kind has ``^`` and ``$``: the message may quote any text, but starts with its own words. The second kind
    has ``$``: a name from the user comes first, for example ``title: duplicate id``. It can also be ``removed`` or
    ``usage``, so these patterns come before the ones that know only how a message starts.
    """
    _, pattern = entry
    if not pattern.endswith("$"):
        return 2
    return 0 if pattern.startswith("^") else 1


_RATIO = re.compile(r"^\d+:\d+: ")
_PATTERNS = [(code, re.compile(pattern, re.DOTALL)) for code, pattern in sorted(CATALOGUE, key=_order)]


def identify(text: str) -> tuple[str, str | None]:
    """Return the code of a message and the path that it names as written.

    A check of several shapes or platforms writes their names before a message. They do not change the code.
    """
    message = _RATIO.sub("", without_label(text))
    for code, pattern in _PATTERNS:
        if found := pattern.search(message):
            return code, found.groupdict().get("file")
    return GENERAL, None
