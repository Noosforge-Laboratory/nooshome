#!/bin/bash
# All tests, in parallel. NOOSHOME_DOCKER_TEST=1 also uses temporary containers of its own.
cd "$(dirname "$(readlink -f "$0")")/tests" || exit 1; r=0; T=$(mktemp -d)
A="core access network traffic portal_page portal.Files portal.Lines $(sed -n "/^class Run/,\$s/^    def \(test_[a-z_]*\).*/portal.Run.\1/p" test_portal.py | xargs) $(sed -n "/^class Term/,/^class Working/s/^    def \(test_[a-z_]*\).*/term.Term.\1/p" test_term.py | xargs) term.Working helper.RealDocker.test_restart_stop_logs helper.RealDocker.test_stack_update_rolls_back helper.Fixture helper.AgentLink helper.Lan helper.Live helper.Automation"
for t in $A; do (python3 -W ignore -m unittest test_$t > "$T/$t" 2>&1; echo $? > "$T/$t.rc") & done; wait
for t in $A; do echo "$t: $(grep -E "^(OK|FAILED)" "$T/$t") ($(grep -o 'Ran [0-9]* tests' "$T/$t"))"; [ "$(cat "$T/$t.rc")" = 0 ] || { cat "$T/$t"; r=1; }; done; rm -rf "$T"; exit $r
