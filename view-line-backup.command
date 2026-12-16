#!/bin/zsh
cd -- "${0:A:h}" || exit 1
umask 077
if [[ -x .venv/bin/python ]]; then
  exec .venv/bin/python app.py view "$@"
fi
exec python3 app.py view "$@"
