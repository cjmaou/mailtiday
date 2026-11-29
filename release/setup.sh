#!/bin/sh
set -eu
directory=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
chmod u+x "$directory/mailtiday"
"$directory/mailtiday" --smoke-test
exec "$directory/mailtiday" --install
