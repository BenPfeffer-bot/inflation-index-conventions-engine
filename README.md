# inflation-index-conventions-engine

Open-source plumbing for inflation markets: reference index computation, index ratios,
lag and interpolation conventions, and publication calendars for inflation-linked bonds
and zero-coupon inflation swaps.

- C++20 core, pure and deterministic (no network, no market data).
- Python bindings (pybind11, scikit-build-core) as the main user-facing API.
- Every convention is cited to an official source; anything unverified is marked `UNVERIFIED`.
- Golden tests against officially published reference indices and index ratios.

Out of scope: pricing, curve building, market quotes.

Status: design phase, see `SPEC.md`.

License: Apache-2.0.
