# Component freshness (diagnostic-only)

Run python3 modules/module_121_parlament/freshness.py from a full checkout.
Discover all tracked module_* directories under modules/ at HEAD; ignore untracked directories. The first eight have explicit base priorities; other modules are unclassified (P3 pending map review). This covers this repository's module inventory, not separate repositories, external services or submodules. Missing or shallow history is unknown, never zero. Failed inventory emits an explicit warning.
Initial thresholds: code age 30 days, successful verification age 7 days. Old stable code can be current if functional evidence is fresh and postdates its last change. Recent commits do not prove functionality. Age alone never triggers a patch.
The existing Parliament TODO planner receives stable warning IDs in base-priority order, with no automated action or new queue. Trusted runtime evidence and NEURO dispatch remain to be integrated. CI runs unit tests with synthetic repositories and uses the exact public commit without submodule checkout or credentials, because a pre-existing gitlink lacks a .gitmodules entry. The underlying gitlink is not modified.
