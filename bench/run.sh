#!/bin/sh
set -eu
hirsel=$1
package_dir=$(cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d "${TMPDIR:-/tmp}/h3-bench.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
mkdir "$scratch/h3" "$scratch/bench"
cp "$package_dir/hirsel.hdata" "$package_dir/"*.hirsel "$scratch/h3/"
cp "$package_dir/bench/"*.hirsel "$package_dir/bench/hirsel.hdata" "$scratch/bench/"
printf '%s\n' 'pkg_v1.Workspace(members: ["h3", "bench"])' > "$scratch/hirsel.hdata"
if [ -n "${PACKAGE_STORE:-}" ]; then
    ln -s "$PACKAGE_STORE" "$scratch/packages"
    set -- --package-store packages
else
    set --
fi
cd "$scratch"
"$hirsel" lock . "$@"
"$hirsel" build bench --frozen "$@" --release --grant Stdout -o h3-bench
./h3-bench
