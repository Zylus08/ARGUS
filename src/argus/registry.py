"""Constituent snapshots and conservative, reviewable instrument reconciliation.

This module does not make network calls. Input provenance and snapshot time are
caller supplied, and a snapshot must never be treated as historical membership.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from collections import Counter, defaultdict
from typing import Any

_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_STATES = ("MATCHED", "UNMATCHED", "AMBIGUOUS", "INELIGIBLE", "INVALID")


def _timestamp(value: str) -> str:
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError("retrieved_at must be an ISO 8601 timezone-aware timestamp") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("retrieved_at must include a timezone")
    return result.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _provenance(path: Path, source_url: str, retrieved_at: str, mode: str, payload: bytes) -> dict[str, Any]:
    if mode not in ("SYNTHETIC", "AUTHENTIC"):
        raise ValueError("mode must be SYNTHETIC or AUTHENTIC")
    if not source_url or not source_url.strip():
        raise ValueError("source_url must identify the input source")
    # Avoid persisting token-bearing URLs. URLs with query parameters are not needed for snapshot attribution.
    if "?" in source_url or "#" in source_url or "@" in source_url:
        raise ValueError("source_url must not contain credentials, query parameters or fragments")
    return {"source_url": source_url, "retrieved_at": _timestamp(retrieved_at),
            "mode": mode, "sha256": hashlib.sha256(payload).hexdigest(), "file_name": path.name,
            "history_semantics": "point_in_time_snapshot_only"}


def parse_constituents(path: str | Path, source_url: str, retrieved_at: str, mode: str) -> dict[str, Any]:
    path = Path(path)
    payload = path.read_bytes()
    provenance = _provenance(path, source_url, retrieved_at, mode, payload)
    text = payload.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    headers = {h.strip().lower(): h for h in (reader.fieldnames or []) if h is not None}
    required = {"company name", "industry", "symbol", "series", "isin code"}
    if not required.issubset(headers):
        raise ValueError("missing constituent CSV headers: " + ", ".join(sorted(required - headers.keys())))
    records = []
    for line, row in enumerate(reader, 2):
        get = lambda key: (row.get(headers[key]) or "").strip()
        record = {"row_number": line, "company_name": get("company name"), "industry": get("industry"),
                  "symbol": get("symbol").upper(), "series": get("series").upper(),
                  "isin": get("isin code").upper(), "exchange": "NSE"}
        issues = []
        if None in row:
            issues.append("unexpected_extra_columns")
        for key in ("company_name", "symbol", "series", "isin"):
            if not record[key]:
                issues.append("missing_" + key)
        if record["isin"] and not _ISIN.fullmatch(record["isin"]):
            issues.append("malformed_isin")
        record["issues"] = issues
        records.append(record)
    counts = Counter((r["isin"], r["exchange"], r["series"]) for r in records if r["isin"])
    for r in records:
        if r["isin"] and counts[(r["isin"], r["exchange"], r["series"])] > 1:
            r["issues"].append("duplicate_constituent_identity")
    return {"kind": "constituent_snapshot", "provenance": provenance, "record_count": len(records),
            "invalid_count": sum(bool(r["issues"]) for r in records), "records": records}


def parse_upstox_master(path: str | Path, source_url: str, retrieved_at: str, mode: str) -> dict[str, Any]:
    path = Path(path)
    payload = path.read_bytes()
    provenance = _provenance(path, source_url, retrieved_at, mode, payload)
    try:
        content = gzip.decompress(payload) if payload[:2] == b"\x1f\x8b" else payload
        raw = json.loads(content.decode("utf-8-sig"))
    except (ValueError, UnicodeError, OSError) as exc:
        raise ValueError("invalid Upstox JSON or gzip payload") from exc
    if not isinstance(raw, list):
        raise ValueError("Upstox master must contain a JSON array")
    records = []
    fields = ("instrument_key", "isin", "segment", "exchange", "trading_symbol", "instrument_type", "name")
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            records.append({"row_number": index + 1, "issues": ["not_an_object"]})
            continue
        r = {field: str(item.get(field) or "").strip() for field in fields}
        for field in ("isin", "segment", "exchange", "trading_symbol", "instrument_type"):
            r[field] = r[field].upper()
        r.update({"row_number": index + 1, "series": r["instrument_type"],
                  "listing_status": "UNVERIFIED", "issues": []})
        if not r["instrument_key"]:
            r["issues"].append("missing_instrument_key")
        if not r["segment"] or not r["exchange"] or not r["instrument_type"]:
            r["issues"].append("missing_classification")
        # Non-equity records need not carry ISIN and remain in the snapshot for review.
        if r["segment"] == "NSE_EQ" and not _ISIN.fullmatch(r["isin"]):
            r["issues"].append("missing_or_malformed_isin")
        records.append(r)
    key_counts = Counter(r.get("instrument_key") for r in records if r.get("instrument_key"))
    for r in records:
        if r.get("instrument_key") and key_counts[r["instrument_key"]] > 1:
            r["issues"].append("duplicate_instrument_key")
    return {"kind": "upstox_instrument_snapshot", "provenance": provenance, "record_count": len(records),
            "invalid_count": sum(bool(r["issues"]) for r in records), "records": records}


def reconcile(constituent_snapshot: dict[str, Any], master_snapshot: dict[str, Any]) -> dict[str, Any]:
    """Require exact ISIN and NSE equity classification; symbols are supporting evidence only."""
    if constituent_snapshot.get("kind") != "constituent_snapshot" or master_snapshot.get("kind") != "upstox_instrument_snapshot":
        raise ValueError("expected a constituent snapshot and Upstox instrument snapshot")
    if constituent_snapshot["provenance"]["mode"] != master_snapshot["provenance"]["mode"]:
        raise ValueError("cannot mix synthetic and authentic snapshots")
    by_isin: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in master_snapshot["records"]:
        if item.get("isin"):
            by_isin[item["isin"]].append(item)
    results = []
    for c in constituent_snapshot["records"]:
        base = {"constituent": c, "classification": "", "provider_instrument_key": None,
                "candidate_keys": [], "reason": "", "symbol_matches": None}
        if c["issues"]:
            base.update(classification="INVALID", reason=",".join(c["issues"]))
        elif c["series"] != "EQ":
            base.update(classification="INELIGIBLE", reason="non-EQ constituent series requires review")
        else:
            same_isin = by_isin.get(c["isin"], [])
            eligible = [x for x in same_isin if x.get("exchange") == "NSE" and x.get("segment") == "NSE_EQ" and x.get("instrument_type") == "EQ"]
            valid = [x for x in eligible if not x["issues"]]
            base["candidate_keys"] = sorted(x["instrument_key"] for x in eligible if x.get("instrument_key"))
            if len(eligible) > 1:
                base.update(classification="AMBIGUOUS", reason="multiple NSE equity candidates for ISIN")
            elif eligible and not valid:
                base.update(classification="INVALID", reason="eligible provider candidate is invalid")
            elif valid:
                candidate = valid[0]
                base.update(classification="MATCHED", provider_instrument_key=candidate["instrument_key"],
                            reason="ISIN, exchange, segment and series match",
                            symbol_matches=c["symbol"] == candidate["trading_symbol"])
            elif same_isin:
                base.update(classification="INELIGIBLE", reason="ISIN exists only in incompatible exchange, segment or instrument type")
            else:
                base.update(classification="UNMATCHED", reason="ISIN absent from provider snapshot")
        results.append(base)
    counts = Counter(r["classification"] for r in results)
    return {"mode": constituent_snapshot["provenance"]["mode"], "source_snapshots": {
        "constituents": constituent_snapshot["provenance"], "provider": master_snapshot["provenance"]},
        "record_count": len(results), "counts": {state: counts[state] for state in _STATES},
        "membership_note": "Snapshot membership as of retrieval only; not historical index membership.", "records": results}


def main() -> None:
    parser = argparse.ArgumentParser(description="Reconcile local constituent CSV and Upstox JSON snapshots without network access")
    parser.add_argument("--constituents", required=True)
    parser.add_argument("--master", required=True)
    parser.add_argument("--constituent-source", required=True)
    parser.add_argument("--master-source", required=True)
    parser.add_argument("--retrieved-at", required=True, help="Timezone-aware ISO 8601 snapshot retrieval time")
    parser.add_argument("--mode", choices=("SYNTHETIC", "AUTHENTIC"), required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    constituent = parse_constituents(args.constituents, args.constituent_source, args.retrieved_at, args.mode)
    master = parse_upstox_master(args.master, args.master_source, args.retrieved_at, args.mode)
    Path(args.output).write_text(json.dumps(reconcile(constituent, master), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
