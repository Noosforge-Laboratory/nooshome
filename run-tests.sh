#!/bin/bash
# All tests, in parallel. NOOSHOME_DOCKER_TEST=1 also uses temporary containers of its own.
cd "$(dirname "$(readlink -f "$0")")/tests" || exit 1; r=0; T=$(mktemp -d)
A="cloudflare bot.Cloudflare bot.Handing bot.Charts bot.Door bot.Acting bot.Talking bot.Keeping bot.ByItself bot.Alerts bot.Desk bot.Speed bot.Wire tokens core access network uptime maintenance notify wake disks traffic portal_page portal.Files portal.Lines $(sed -n "/^class Run/,\$s/^    def \(test_[a-z_]*\).*/portal.Run.\1/p" test_portal.py | xargs) $(sed -n "/^class Term/,/^class Working/s/^    def \(test_[a-z_]*\).*/term.Term.\1/p" test_term.py | xargs) term.Working helper.RealDocker.test_restart_stop_logs helper.RealDocker.test_stack_update_rolls_back helper.Fixture helper.AgentLink helper.Lan helper.Live helper.Automation"
# Many tests start Python again and again, and some Python images come without compiled files: keep them in a folder of our own.
export PYTHONPYCACHEPREFIX=$T/pyc; unset PYTHONDONTWRITEBYTECODE
# At most 3 per processor. A container may be allowed fewer processors than it can see, and too many at once make the timed tests fail.
N=$(nproc); { read -r q p < /sys/fs/cgroup/cpu.max; } 2>/dev/null && [ "$q" != max ] && [ $(((q + p - 1) / p)) -lt "$N" ] && N=$(((q + p - 1) / p))
printf '%s\n' $A | T=$T xargs -P $((N * 3)) -I{} sh -c 'python3 -W ignore -m unittest test_{} > "$T/{}" 2>&1; echo $? > "$T/{}.rc"'
for t in $A; do echo "$t: $(grep -E "^(OK|FAILED)" "$T/$t") ($(grep -o 'Ran [0-9]* tests' "$T/$t"))"; [ "$(cat "$T/$t.rc")" = 0 ] || { cat "$T/$t"; r=1; }; done; rm -rf "$T"; exit $r
