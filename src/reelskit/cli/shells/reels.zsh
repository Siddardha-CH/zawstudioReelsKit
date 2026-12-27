# Completion of the reels command for zsh. Two lines set it up:
#   reels completion zsh > ~/.reels-completion.zsh
#   echo 'source ~/.reels-completion.zsh' >> ~/.zshrc
# Repeat the first line after an update of the kit.

typeset -ga _reels_table
_reels_table=(
@TABLE@
)

_reels_knows() {
    (( ${_reels_table[(I)${(b)1}*]} ))
}

_reels_projects() {
    local -a projects
    projects=(work/projects/*(N/:t))
    if compset -P 'work/projects/'; then
        compadd -a projects
    else
        compadd -P work/projects/ -a projects
    fi
}

_reels_add() {
    local line value help
    local -a found
    local -i project=0 files=0
    for line in ${(M)_reels_table:#${(b)1}\|*}; do
        value=${${line#*\|}%%\|*}
        help=${line#*\|*\|}
        help=${help:+:$help}
        case $value in
            '<project>') project=1 ;;
            '<path>') files=1 ;;
            '<'*) ;;
            -*) [[ $2 == options ]] && found+=("$value$help") ;;
            *) [[ $2 != options ]] && found+=("${value//:/\\:}$help") ;;
        esac
    done
    (( ${#found} )) && _describe reels found && return 0
    (( project )) && _reels_projects && return 0
    (( files )) && _files
}

_reels() {
    emulate -L zsh -o extended_glob
    local place=reels option= word
    local -i position=1
    for word in "${(@)words[2,CURRENT-1]}"; do
        if [[ -n $option ]]; then
            if ! _reels_knows "$place $option|<many>"; then
                option=
                continue
            fi
            [[ $word == -* ]] || continue
            option=
        fi
        if [[ $word == -* ]]; then
            _reels_knows "$place $word|" && option=$word
        elif _reels_knows "$place|$word|"; then
            place+=" $word"
        else
            position+=1
        fi
    done
    if [[ $PREFIX == -* ]]; then
        _reels_add "$place" options
    elif [[ -n $option ]]; then
        _reels_add "$place $option"
    else
        _reels_add "$place" && return 0
        _reels_add "$place $position" && return 0
        [[ -z $PREFIX ]] && _reels_add "$place" options
    fi
}

whence compdef > /dev/null || { autoload -Uz compinit && compinit }
compdef _reels reels
