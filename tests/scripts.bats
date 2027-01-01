#!/usr/bin/env bats

setup() {
  repo="$BATS_TEST_DIRNAME/.."
  export HOME="$BATS_TEST_TMPDIR/home with space"
  unset XDG_CONFIG_HOME
  mkdir -p "$HOME/.config/netbotz-dashboard" "$HOME/data/snapshots" "$BATS_TEST_TMPDIR/bin"
  printf '#!/bin/sh\nexit 0\n' > "$BATS_TEST_TMPDIR/bin/systemctl"
  chmod +x "$BATS_TEST_TMPDIR/bin/systemctl"
  export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
  echo 'DATA_DIR=~/data' > "$HOME/.config/netbotz-dashboard/config.env"
  touch "$HOME/data/history.sqlite3" "$HOME/data/snapshots/1-a.jpg" "$HOME/data/mine.txt"
}

@test "every script has help and rejects unknown options" {
  for script in install uninstall healthcheck; do
    run "$repo/$script.sh" --help
    [ "$status" -eq 0 ]
    run "$repo/$script.sh" --nope
    [ "$status" -eq 2 ]
  done
}

@test "uninstall keeps data by default" {
  run "$repo/uninstall.sh"
  [ "$status" -eq 0 ]
  [ -e "$HOME/data/history.sqlite3" ]
  [ -e "$HOME/.config/netbotz-dashboard/config.env" ]
}

@test "purge removes only what the dashboard made" {
  run "$repo/uninstall.sh" --purge-data
  [ "$status" -eq 0 ]
  [ ! -e "$HOME/data/history.sqlite3" ]
  [ ! -e "$HOME/data/snapshots" ]
  [ -e "$HOME/data/mine.txt" ]
  [ ! -e "$HOME/.config/netbotz-dashboard" ]
}

@test "purge removes the data of every unit and nothing else" {
  mkdir -p "$HOME/data/devices/attic/snapshots" "$HOME/data/devices/shed"
  touch "$HOME/data/devices/attic/history.sqlite3" "$HOME/data/devices/shed/mine.txt"
  run "$repo/uninstall.sh" --purge-data
  [ "$status" -eq 0 ]
  [ ! -e "$HOME/data/devices/attic" ]
  [ -e "$HOME/data/devices/shed/mine.txt" ]
}

@test "install refuses bad and reserved device ids before doing anything" {
  for id in main overview ../x Attic "a b" ""; do
    run "$repo/install.sh" --add-device "$id"
    [ "$status" -eq 2 ]
  done
  run "$repo/install.sh" --add-device
  [ "$status" -eq 2 ]
  [ ! -e "$HOME/.local/lib/netbotz-dashboard" ]
}

@test "healthcheck fails clearly when not installed" {
  rm -r "$HOME/.config/netbotz-dashboard"
  run "$repo/healthcheck.sh"
  [ "$status" -eq 1 ]
  [[ "$output" == *"not installed"* ]]
}

# A copy of the repo whose setup step is real, with stubs for what it starts.
copy_repo() {
  copy="$BATS_TEST_TMPDIR/copy"
  mkdir -p "$copy"
  cp -r "$repo"/{netbotz_dashboard,systemd,install.sh,lib.sh,.env-template,.env-device-template,dashboard.conf-example} "$copy/"
  printf '#!/bin/sh\nexit 0\n' > "$copy/healthcheck.sh"
  printf '#!/bin/sh\necho yes\n' > "$BATS_TEST_TMPDIR/bin/loginctl"
  chmod +x "$copy/healthcheck.sh" "$BATS_TEST_TMPDIR/bin/loginctl"
  sed -e 's/^NETBOTZ_HOST=.*/NETBOTZ_HOST=127.0.0.1/' -e 's/^NETBOTZ_TLS=.*/NETBOTZ_TLS=false/' \
    -e 's/^NETBOTZ_USER=.*/NETBOTZ_USER=u/' -e 's/^NETBOTZ_PASSWORD=.*/NETBOTZ_PASSWORD=p/' \
    "$copy/.env-template" > "$copy/.env"
  mkdir "$copy/devices"
  sed -e 's/^NETBOTZ_HOST=.*/NETBOTZ_HOST=127.0.0.2/' -e 's/^NETBOTZ_TLS=.*/NETBOTZ_TLS=false/' \
    -e 's/^NETBOTZ_USER=.*/NETBOTZ_USER=u/' -e 's/^NETBOTZ_PASSWORD=.*/NETBOTZ_PASSWORD=p/' \
    "$copy/.env-device-template" > "$copy/devices/attic.env"
  deployed="$HOME/.config/netbotz-dashboard"
}

@test "install deploys every unit, and a removed one disappears but keeps its page" {
  copy_repo
  run "$copy/install.sh" < /dev/null
  [ "$status" -eq 0 ]
  [ -e "$deployed/devices/attic.env" ]
  echo "# mine" > "$deployed/dashboard-attic.conf"
  echo "# mine" > "$deployed/dashboard.conf"
  run "$copy/install.sh" --remove-device attic < /dev/null
  [ "$status" -eq 0 ]
  [ ! -e "$deployed/devices/attic.env" ]
  [ -e "$deployed/dashboard-attic.conf" ]
  [ "$(cat "$deployed/dashboard.conf")" = "# mine" ]
  [ -e "$HOME/data/history.sqlite3" ]
}

@test "a broken unit blocks deployment but can be removed" {
  copy_repo
  echo "SNMP_VERSION=9" >> "$copy/devices/attic.env"
  run "$copy/install.sh" < /dev/null
  [ "$status" -ne 0 ]
  [ ! -e "$HOME/.local/lib/netbotz-dashboard" ]
  run "$copy/install.sh" --remove-device attic < /dev/null
  [ "$status" -eq 0 ]
  [ -e "$HOME/.local/lib/netbotz-dashboard/netbotz_dashboard/server.py" ]
}

@test "a unit that cannot be added leaves nothing behind" {
  copy_repo
  run "$copy/install.sh" --add-device shed < /dev/null
  [ "$status" -ne 0 ]
  [ ! -e "$copy/devices/shed.env" ]
  [ -e "$copy/devices/attic.env" ]
}

@test "set-password is stored and deployed" {
  copy_repo
  run "$copy/install.sh" --set-password <<< "correct horse"
  [ "$status" -eq 0 ]
  grep -qx 'DASHBOARD_PASSWORD=correct horse' "$deployed/config.env"
  [[ "$output" != *"correct horse"* ]]
}

release() { printf '%s\n' "$@" > "$BATS_TEST_TMPDIR/os-release"; }
fix() { bash -c '. "$1/lib.sh"; shift; install_command "$@"' _ "$repo" "$BATS_TEST_TMPDIR/os-release" "$@"; }

@test "the right install command is given for each system" {
  release 'ID=ubuntu' 'ID_LIKE=debian' 'VERSION_ID="26.04"'
  [ "$(fix python openssl)" = "sudo apt-get install -y python3 openssl" ]
  release 'ID=debian' 'VERSION_ID="12"'
  [ "$(fix openssl)" = "sudo apt-get install -y openssl" ]
  release 'ID=fedora' 'VERSION_ID=43'
  [ "$(fix python)" = "sudo dnf install -y python3" ]
  release 'ID="rhel"' 'ID_LIKE="fedora"' 'VERSION_ID="9.6"'
  [ "$(fix python openssl)" = "sudo dnf install -y python3 openssl" ]
  release 'ID="almalinux"' 'ID_LIKE="rhel centos fedora"' 'VERSION_ID="8.10"'
  [ "$(fix python)" = "sudo dnf install -y python3.11" ]
  release 'ID=arch'
  run fix python
  [ "$status" -ne 0 ]
}

# A PATH with the usual tools but no Python or OpenSSL except what is added.
bare_path() {
  bare="$BATS_TEST_TMPDIR/bare"
  mkdir -p "$bare"
  for tool in bash cat dirname basename env id grep mkdir cp chmod rm mv sed install mktemp hostname sudo loginctl; do
    ln -sf "$(command -v "$tool" || echo /bin/true)" "$bare/$tool"
  done
  ln -sf "$BATS_TEST_TMPDIR/bin/systemctl" "$bare/systemctl"
}

@test "missing programs are named and nothing is installed without a yes" {
  copy_repo
  bare_path
  rm "$bare/sudo"
  printf '#!/bin/sh\ntouch "%s/sudo-was-run"\n' "$BATS_TEST_TMPDIR" > "$bare/sudo"
  chmod +x "$bare/sudo"
  run env PATH="$bare" "$bare/bash" "$copy/install.sh" < /dev/null
  [ "$status" -eq 3 ]
  [[ "$output" == *"Missing: python openssl"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/sudo-was-run" ]
  [ ! -e "$HOME/.local/lib/netbotz-dashboard" ]
}

@test "a newer Python is used everywhere when python3 is too old" {
  copy_repo
  bare_path
  printf '#!/bin/sh\nexit 1\n' > "$bare/python3"
  printf '#!/bin/sh\nexec "%s" "$@"\n' "$(command -v python3)" > "$bare/python3.11"
  chmod +x "$bare/python3" "$bare/python3.11"
  ln -s "$(command -v openssl)" "$bare/openssl"
  run env PATH="$bare" "$bare/bash" "$copy/install.sh" < /dev/null
  [ "$status" -eq 0 ]
  grep -qF "ExecStart=\"$bare/python3.11\" " "$HOME/.config/systemd/user/netbotz-dashboard.service"
}

@test "set-admin-password must differ from the dashboard password" {
  copy_repo
  run "$copy/install.sh" --set-password <<< "first password"
  [ "$status" -eq 0 ]
  run "$copy/install.sh" --set-admin-password <<< "first password"
  [ "$status" -ne 0 ]
  run "$copy/install.sh" --set-admin-password <<< "second password"
  [ "$status" -eq 0 ]
  grep -qx 'ADMIN_PASSWORD=second password' "$deployed/config.env"
}
