# Completion of the reels command for fish. Two lines set it up:
#   mkdir -p ~/.config/fish/completions
#   reels completion fish > ~/.config/fish/completions/reels.fish
# Repeat the second line after an update of the kit.

set -g __reels_table \
@TABLE@

function __reels_projects --argument-names current
    set -l folders work/projects/*/
    set -l start (string escape --style=regex -- $current)
    string trim --right --chars=/ -- $folders | string match --regex -- "^(?:work/projects/)?$start.*|^$start.*"
end

function __reels_values --argument-names place current
    set -l lines (string replace --filter --regex -- "^$place\|" '' $__reels_table)
    string match --invert --regex -- '^[-<]' $lines | string replace '|' \t
    contains -- '<project>|' $lines; and __reels_projects $current; and return
    contains -- '<path>|' $lines; and __fish_complete_path $current
end

function __reels_options --argument-names place
    string replace --filter --regex -- "^$place\|(-[^|]*)\|" '$1'\t $__reels_table
end

function __reels_knows
    string match --quiet --regex -- "^"(string escape --style=regex -- "$argv|") $__reels_table
end

function __reels_complete
    set -l place reels
    set -l option
    set -l position 1
    set -l current (commandline --current-token | string collect)
    for word in (commandline --tokenize --cut-at-cursor --current-process)[2..-1]
        if set -q option[1]
            if not __reels_knows "$place $option|<many>"
                set option
                continue
            end
            string match --quiet -- '-*' $word; or continue
            set option
        end
        if string match --quiet -- '-*' $word
            __reels_knows "$place $word"; and set option $word
        else if __reels_knows "$place|$word"
            set place "$place $word"
        else
            set position (math $position + 1)
        end
    end
    if string match --quiet -- '-*' $current
        __reels_options $place
        return
    end
    if set -q option[1]
        __reels_values "$place $option" $current
        return
    end
    set -l found (__reels_values $place $current; __reels_values "$place $position" $current)
    if not set -q found[1]; and test -z "$current"
        set found (__reels_options $place)
    end
    set -q found[1]; and printf '%s\n' $found
end

complete --command reels --no-files --arguments '(__reels_complete)'
