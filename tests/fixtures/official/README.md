Synthetic FIXTURE pages that only mimic the *markup structure* of the official lifecycle sources
(kubernetes.io/releases, ubuntu.com/about/release-cycle, Red Hat lifecycle API, docs.rockylinux.org/releases,
learn.microsoft.com lifecycle). All versions and dates are FICTIONAL (9.x / 2099 etc.) — not EOS facts,
and no third-party page content is copied. Real pages are checked only by the opt-in live test
(MAKENNA_LIVE_SOURCES=1 pytest tests/integration/test_official_sources_live.py).
