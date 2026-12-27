# Completion of the reels command for bash. Two lines set it up:
#   reels completion bash > ~/.reels-completion.bash
#   echo 'source ~/.reels-completion.bash' >> ~/.bashrc
# Repeat the first line after an update of the kit.

_reels_table=(
@TABLE@
)

_reels_knows() {
    local line
    for line in "${_reels_table[@]}"; do
        [[ $line == "$1"* ]] && return 0
    done
    return 1
}

_reels_add_projects() {
    local folder path quote=yes
    compopt -o filenames 2>/dev/null && quote=''
    for folder in work/projects/*/; do
        path=${folder%/}
        [[ -d $folder ]] && [[ $path == "$1"* || ${path##*/} == "$1"* ]] || continue
        [[ -n $quote ]] && printf -v path %q "$path"
        COMPREPLY+=("$path")
    done
}

_reels_add() {
    local line value
    for line in "${_reels_table[@]}"; do
        [[ $line == "$1|"* ]] || continue
        value=${line#*|}
        value=${value%%|*}
        case $value in
            '<project>') _reels_add_projects "$2" ;;
            '<path>') files=yes ;;
            '<'*) ;;
            -*) [[ $3 == options && $value == "$2"* ]] && COMPREPLY+=("$value") ;;
            *) [[ $3 != options && $value == "$2"* ]] && COMPREPLY+=("$value") ;;
        esac
    done
}

_reels() {
    local current=$2 place=reels option='' files='' glue='' word
    local -i position=1
    for word in "${COMP_WORDS[@]:1:COMP_CWORD-1}"; do
        if [[ $word == [:=] || -n $glue ]]; then
            [[ $glue == = ]] && option=''
            [[ -z $glue ]] && glue=$word || glue=''
            continue
        fi
        if [[ -n $option ]]; then
            if ! _reels_knows "$place $option|<many>"; then
                option=''
                continue
            fi
            [[ $word == -* ]] || continue
            option=''
        fi
        if [[ $word == -* ]]; then
            _reels_knows "$place $word|" && option=$word
        elif _reels_knows "$place|$word|"; then
            place="$place $word"
        else
            position+=1
        fi
    done
    COMPREPLY=()
    if [[ $current == -* ]]; then
        _reels_add "$place" "$current" options
    elif [[ -n $option ]]; then
        _reels_add "$place $option" "$current"
    else
        _reels_add "$place" "$current"
        _reels_add "$place $position" "$current"
        [[ -z $current && -z $files && ${#COMPREPLY[@]} -eq 0 ]] && _reels_add "$place" '' options
    fi
    [[ -n $files ]] || compopt +o default 2>/dev/null
    return 0
}

complete -o default -F _reels reels
