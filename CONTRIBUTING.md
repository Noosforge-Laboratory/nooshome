# Contributing

1. `./nooshome.sh demo` opens a made-up home on http://127.0.0.1:8786. Nothing real is touched.
2. `./run-tests.sh` must pass on Python 3.12 or newer. `NOOSHOME_DOCKER_TEST=1` adds tests with temporary containers.
3. Python uses the standard library only. The interface is plain JavaScript with no build step.
4. Every text needs Vietnamese and English: `L("vi", "en")` in Python, `t("vi", "en")` in JavaScript.
5. Anything that changes a machine needs a preview, a right, and an audit entry.

Never include real addresses, host names, logs or secrets in tests, issues or screenshots. Contributions are licensed under Apache-2.0.
