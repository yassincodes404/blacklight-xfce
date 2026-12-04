# Galinia's native Bash prompt: no subprocesses on each prompt.
[[ $- == *i* ]] || return 0
if [[ -v PROMPT_COMMAND && ${PROMPT_COMMAND@a} == *r* ]]; then return 0; fi
_galinia_prompt() {
    local result=$? mark='\[\e[38;2;196;181;253m\]❯' status=''
    if (( result )); then
        status=" \\[\\e[38;2;243;139;168m\\][$result]"
        mark='\[\e[38;2;243;139;168m\]❯'
    fi
    PS1='\[\e[38;2;137;180;250m\]\w'"$status"'\[\e[0m\]\n'"$mark"'\[\e[0m\] '
    return "$result"
}
PROMPT_DIRTRIM=${PROMPT_DIRTRIM:-3}
case " ${PROMPT_COMMAND[*]-} " in
    *' _galinia_prompt '*) ;;
    *) PROMPT_COMMAND=(_galinia_prompt "${PROMPT_COMMAND[@]}") ;;
esac
