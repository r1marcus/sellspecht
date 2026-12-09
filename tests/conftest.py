# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from sellspecht.db.store import Store, make_engine


@pytest.fixture
def engine():
    return make_engine("sqlite://")


@pytest.fixture
def store(engine):
    s = Store(engine, "w1")
    s.init_schema()
    s.register_signal_codes({"stelle_service": "Service-Stelle", "insolvenz": "Insolvenz"})
    return s


@pytest.fixture(autouse=True)
def _no_ip_pinning(request, monkeypatch):
    """respx-Routen nutzen Hostnamen; das IP-Pinning wird separat getestet (Marker 'pinning')."""
    if request.node.get_closest_marker("pinning") is None:
        monkeypatch.setattr("sellspecht.http._pinned", lambda url, ip: url)
