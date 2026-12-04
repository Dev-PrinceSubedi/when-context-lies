"""Fetch raw NWS text products from the Iowa Environmental Mesonet (IEM) archive.

Why raw products: IEM's VTEC event database stores the *latest* state of each
warning, so reading issue/expire times from it leaks information from the future.
We instead download every original product (TOR, SVR, SVS) and replay them in
issue order (see replay.py).

Endpoint used: IEM AFOS retrieve service
    https://mesonet.agron.iastate.edu/cgi-bin/afos/retrieve.py
with parameters pil, sdate, edate, limit, fmt=text.
If the endpoint or its parameters change, download the products manually from
https://mesonet.agron.iastate.edu/wx/afos/ and save each day's text as
<cache_dir>/<PIL>_<sdate>_<edate>.txt -- the parser only needs the raw text.
"""

from __future__ import annotations

import time
from pathlib import Path

import requests

AFOS_URL = "https://mesonet.agron.iastate.edu/cgi-bin/afos/retrieve.py"
USER_AGENT = "gate1-feasibility/0.1 (student research; contact in README)"


def cache_path(cache_dir: Path, pil: str, sdate: str, edate: str) -> Path:
    return Path(cache_dir) / f"{pil}_{sdate}_{edate}.txt"


def fetch_pil(pil: str, sdate: str, edate: str, cache_dir: Path,
              refresh: bool = False, timeout: int = 60) -> str:
    """Return raw text for every product with this AWIPS PIL between sdate and edate (UTC dates).

    Results are cached on disk so a rerun never needs the network and the exact
    input used for the report is preserved for verification.
    """
    path = cache_path(cache_dir, pil, sdate, edate)
    if path.exists() and not refresh:
        return path.read_text(encoding="utf-8", errors="replace")
    params = {"pil": pil, "sdate": sdate, "edate": edate, "limit": 9999, "fmt": "text"}
    resp = requests.get(AFOS_URL, params=params, timeout=timeout,
                        headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    text = resp.text
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    time.sleep(1.0)  # be polite to a free community service
    return text


def pils_for(wfos: list[str], product_types: list[str]) -> list[str]:
    """AWIPS PILs are product type + 3-letter WFO id, e.g. TORJAN, SVSJAN."""
    return [f"{p}{w}" for w in wfos for p in product_types]


def fetch_outbreak(wfos: list[str], sdate: str, edate: str, cache_dir: Path,
                   product_types: tuple[str, ...] = ("TOR", "SVR", "SVS"),
                   refresh: bool = False) -> dict[str, str]:
    """Fetch all relevant PILs for one outbreak. Returns {pil: raw_text}."""
    out = {}
    for pil in pils_for(wfos, list(product_types)):
        out[pil] = fetch_pil(pil, sdate, edate, cache_dir, refresh=refresh)
    return out


SBW_URL = "https://mesonet.agron.iastate.edu/api/1/vtec/sbw_interval.geojson"


def sbw_cache_path(cache_dir: Path, wfo: str, begints: str, endts: str) -> Path:
    tag = lambda x: x.replace(":", "").replace("-", "")
    return Path(cache_dir) / f"SBW_{wfo}_{tag(begints)}_{tag(endts)}.geojson"


def fetch_sbw(wfo: str, begints: str, endts: str, cache_dir: Path, phenomena=("TO", "SV"),
              refresh: bool = False, timeout: int = 60) -> str:
    """Storm-based warning polygons (every NEW/CON/EXT/CAN polygon) from IEM's VTEC database.

    This is an INDEPENDENT processing path from our own text parser, so it is used only as a
    completeness cross-check (did we miss an event or an update?), never to build context lists.
    begints/endts: UTC ISO times, e.g. 2020-04-19T12:00Z.
    """
    path = sbw_cache_path(cache_dir, wfo, begints, endts)
    if path.exists() and not refresh:
        return path.read_text(encoding="utf-8")
    params = [("begints", begints), ("endts", endts), ("wfo", wfo), ("only_new", "false"),
              ("include_can", "true")] + [("ph", ph) for ph in phenomena]
    resp = requests.get(SBW_URL, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(resp.text, encoding="utf-8")
    time.sleep(1.0)
    return resp.text
