# Roadmap

Active work. Each line links a plan in [`plans/`](plans/). Add a plan under **Now** / **Next**
when you start it; `close-out` moves it to the [shipped log](plans/archive/ROADMAP.md) when it's
done.

## Now

_Actively building. Link the active plan._

- Lost panel updates: `booxctl bench drops` shows 0-3 of 20 full-content changes never reaching the panel (screen-quality skill). Likely the owner's "white screen until the power key".
- E-ink tuning on the running system (no plan file. Facts: `docs/runbooks/eink-interface.md`): Chrome reading on Omni and HN, ghosting policy. Design: [e-ink AOSP](plans/2026-11-08-eink-aosp-design.md)

## Next

_Decided, not started. A spec may exist; the plan doesn't yet._


## Later

_Ideas worth keeping, not yet committed to._

- Opaque app-drawer panel: Launcher3 draws it `#C6C6C6` and no resource overlay reaches it (8 tokens tried, see the runbook). Options: a launcher with an opaque drawer, or a code patch.
- Virtual A/B for on-device system updates (research, see the OTA design)

---

Shipped → [`plans/archive/ROADMAP.md`](plans/archive/ROADMAP.md)
