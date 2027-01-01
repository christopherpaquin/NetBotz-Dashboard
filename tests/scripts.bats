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

@test "healthcheck fails clearly when not installed" {
  rm -r "$HOME/.config/netbotz-dashboard"
  run "$repo/healthcheck.sh"
  [ "$status" -eq 1 ]
  [[ "$output" == *"not installed"* ]]
}
