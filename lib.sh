#!/usr/bin/env bash
# Shared by install.sh and healthcheck.sh.

# Prints a Python that is new enough, or fails. RHEL 8 and similar systems keep
# an old python3 and offer newer ones under names such as python3.11.
find_python() {
  local name
  for name in python3 python3.1{9,8,7,6,5,4,3,2,1,0} python3.9; do
    if "$name" -c 'import sqlite3, ssl, sys; sys.exit(sys.version_info < (3, 9))' 2> /dev/null; then
      command -v "$name"
      return
    fi
  done
  return 1
}

# Prints the command that installs the missing programs on this system: $1 is
# the os-release file, the rest are "python" or "openssl".
install_command() {
  local release="$1" family packages=() program
  shift
  # shellcheck source=/dev/null
  family="$(. "$release" 2> /dev/null && echo " ${ID:-} ${ID_LIKE:-} ${ID:-}:${VERSION_ID%%.*} ")"
  for program in "$@"; do
    if [[ "$program" == python ]]; then
      program=python3
      # The python3 package of these is too old.
      [[ ! "$family" =~ \ (rhel|centos|almalinux|rocky|ol):8\  ]] || program=python3.11
    fi
    packages+=("$program")
  done
  case "$family" in
    *" debian "* | *" ubuntu "*) echo "sudo apt-get install -y ${packages[*]}" ;;
    *" fedora "* | *" rhel "* | *" centos "*) echo "sudo dnf install -y ${packages[*]}" ;;
    *) return 1 ;;
  esac
}
