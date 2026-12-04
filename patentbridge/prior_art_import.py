"""Import public patent search hits into a dated, auditable candidate register."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from urllib.parse import urlparse


def _date(value):
    value = str(value or "").strip()
    if value in ("", "00000000", "0000-00-00"):
        return None
    if re.fullmatch(r"[0-9]{8}", value):
        value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return date.fromisoformat(value).isoformat()


def _publication(value):
    value = re.sub(r"[ .\-/]", "", str(value or "").upper())
    if not re.fullmatch(r"[A-Z]{2}[0-9]{4,15}[A-Z][0-9]?", value):
        raise ValueError(f"Invalid publication identifier: {value}")
    return value


def _xml_rows(payload):
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)", payload.replace(b"\x00", b""), flags=re.I):
        raise ValueError("DTD and XML entities are not accepted")
    root = ET.fromstring(payload)
    if root.tag.rsplit("}", 1)[-1] not in {"world-patent-data", "exchange-documents", "exchange-document"}:
        raise ValueError("This XML is not an EPO OPS bibliographic response")
    for doc in root.iter():
        if doc.tag.rsplit("}", 1)[-1] != "exchange-document":
            continue
        attrs = doc.attrib
        pub = "".join(attrs.get(name, "") for name in ("country", "doc-number", "kind"))
        biblio = doc.find("./{*}bibliographic-data")
        if biblio is None:
            continue
        identifiers = biblio.findall("./{*}publication-reference/{*}document-id")
        doc_id = next((item for item in identifiers if item.get("document-id-type") == "docdb"), None)
        pdate = doc_id.findtext("{*}date") if doc_id is not None else ""
        if not pub and doc_id is not None:
            pub = "".join(doc_id.findtext(f"{{*}}{name}", "") for name in ("country", "doc-number", "kind"))
        titles = biblio.findall("./{*}invention-title")
        title = next((item for item in titles if item.get("lang") == "en"), titles[0] if titles else None)
        priorities = [value for el in biblio.findall("./{*}priority-claims/{*}priority-claim/{*}document-id/{*}date")
                      if (value := _date(el.text))]
        yield {"publication_id": pub, "title": "".join(title.itertext()) if title is not None else "",
               "publication_date": pdate, "priority_date": min(priorities) if priorities else "",
               "family_id": attrs.get("family-id", "")}


def import_hits(path: Path, source: str, query: str, searched_on: str, cutoff: str | None = None) -> dict:
    path = Path(path)
    if path.stat().st_size > 10 * 1024 * 1024:
        raise ValueError("Patent result file exceeds 10 MiB")
    payload = path.read_bytes()
    if path.suffix.lower() == ".xml":
        rows = list(_xml_rows(payload))
    elif path.suffix.lower() == ".csv":
        reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""))
        if not {"publication_id", "title", "publication_date"} <= set(reader.fieldnames or []):
            raise ValueError("Expected CSV columns publication_id, title, publication_date")
        rows = list(reader)
    else:
        raise ValueError("Expected normalized CSV or EPO OPS bibliographic XML")
    return _register(rows, payload, source, query, searched_on, cutoff)


def _register(rows, payload, source, query, searched_on, cutoff):
    if not source.strip() or not query.strip() or not _date(searched_on):
        raise ValueError("Source, executed query or import reference, and date are required")
    cutoff = _date(cutoff)
    hits = {}
    for row in rows:
        pub = _publication(row.get("publication_id"))
        published = _date(row.get("publication_date"))
        priority = _date(row.get("priority_date"))
        if not cutoff or not published:
            chronology = "NOT_CLASSIFIED"
        elif published < cutoff:
            chronology = "PUBLISHED_BEFORE_CUTOFF"
        elif priority and priority < cutoff:
            chronology = "LATER_PUBLICATION_EARLIER_PRIORITY_REVIEW"
        else:
            chronology = "PUBLISHED_ON_OR_AFTER_CUTOFF"
        previous = hits.get(pub)
        if previous and (previous["publication_date"], previous["priority_date"]) != (published, priority):
            raise ValueError(f"Conflicting dates in duplicate publication {pub}")
        url = (row.get("source_url") or "").strip()
        if url:
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError(f"Expected a public HTTPS source URL for {pub}")
        hit = hits.setdefault(pub, {
            "publication_id": pub, "title": (row.get("title") or "").strip(),
            "publication_date": published, "priority_date": priority, "chronology": chronology,
            "family_id": (row.get("family_id") or "").strip() or None,
            "evidence_locators": [], "source_urls": [], "public_passages": [], "claim_overlap": "NOT_ASSESSED",
        })
        locator = (row.get("locator") or "").strip()
        if locator and locator not in hit["evidence_locators"]:
            hit["evidence_locators"].append(locator)
        if url and url not in hit["source_urls"]:
            hit["source_urls"].append(url)
        excerpt = (row.get("public_excerpt") or "").strip()
        if excerpt:
            if not url or not locator or len(excerpt) > 1200:
                raise ValueError(f"A public passage requires a source URL, locator and at most 1200 characters: {pub}")
            passage = {"locator": locator, "url": url, "text": excerpt}
            if passage not in hit["public_passages"]:
                hit["public_passages"].append(passage)
    return {
        "status": "IMPORTED_CANDIDATES" if hits else "NO_HITS_IN_IMPORTED_FILE",
        "source": source, "query_or_reference": query, "searched_on": _date(searched_on),
        "cutoff": cutoff, "input_sha256": hashlib.sha256(payload).hexdigest(),
        "input_rows": len(rows), "unique_publications": len(hits), "hits": list(hits.values()),
        "novelty_and_inventive_step": "NOT_ASSESSED", "automated_external_search_executed": False,
    }


def search_ops(client, query: str, client_id: str, client_secret: str,
               limit: int = 25, cutoff: str | None = None) -> tuple[dict, bytes]:
    """Fetch one bounded, explicitly requested CQL results page from EPO OPS."""
    if not client_id or not client_secret:
        raise ValueError("Set EPO_OPS_KEY and EPO_OPS_SECRET to run an OPS search.")
    if not query.strip() or not 1 <= limit <= 100:
        raise ValueError("Supply a CQL query and a limit between 1 and 100.")
    _date(cutoff)
    base = "https://ops.epo.org/3.2"
    access = client.post(base + "/auth/accesstoken", auth=(client_id, client_secret),
                         data={"grant_type": "client_credentials"})
    access.raise_for_status()
    token = access.json().get("access_token")
    if not isinstance(token, str) or not token:
        raise ValueError("EPO OPS did not return an access token.")
    response = client.get(
        base + "/rest-services/published-data/search/biblio",
        params={"q": query, "Range": f"1-{limit}"},
        headers={"Authorization": f"Bearer {token}", "Accept": "application/exchange+xml"},
    )
    response.raise_for_status()
    payload = response.content
    if len(payload) > 10 * 1024 * 1024:
        raise ValueError("EPO OPS response exceeds 10 MiB")
    rows = list(_xml_rows(payload))
    total_reported = None
    for element in ET.fromstring(payload).iter():
        if element.tag.rsplit("}", 1)[-1] == "biblio-search":
            total = element.get("total-result-count")
            if total and total.isdigit():
                total_reported = int(total)
                if total_reported > 0 and not rows:
                    raise ValueError("EPO OPS reported hits without usable bibliographic records.")
            break
    for row in rows:
        row["source_url"] = "https://worldwide.espacenet.com/patent/search?q=pn%3D" + _publication(row["publication_id"])
    result = _register(rows, payload, "EPO OPS", query, date.today().isoformat(), cutoff)
    result["automated_external_search_executed"] = True
    result["requested_range"] = f"1-{limit}"
    result["total_reported_by_ops"] = total_reported
    return result, payload
