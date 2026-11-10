# Ecosystem consolidation (Music Grabber side)

The plans, ADRs, roadmap and the owner's decisions live in BPM Tagger's
`docs/plans/ecosystem/` (public, so they describe Music Grabber by capability only).
`decisions.md` there is the authority. This folder holds what must stay private:

- [inventory-private.md](inventory-private.md): Music Grabber file references for the audit.

Decided on 2026-11-10: two repos stay; the private ecosystem layer (compose bundle, gateway
config, contract tests) lives in this repo under `ecosystem/`; BPM Tagger is the identity
provider; events are a pull feed with a cursor (the "no webhooks" decision stands).
