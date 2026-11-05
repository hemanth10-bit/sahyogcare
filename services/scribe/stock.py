"""Stock flags for a prescription line (E5-3). The system only flags; a pharmacist decides (S10)."""

from datetime import UTC, datetime

LOW_AT_OR_BELOW = 20  # draft thresholds, for a pharmacist to set (ADR-20)
STALE_AFTER_HOURS = 30  # the feed is a nightly CSV


def flag(row: dict | None, now: datetime | None = None) -> dict:
    """row: {qty, as_of} for this clinic, or None when the medicine has no stock row at all."""
    if row is None:
        return {"flag": "not_in_formulary", "qty": None, "as_of": None}
    now = now or datetime.now(UTC)
    age_h = (now - row["as_of"]).total_seconds() / 3600
    if age_h > STALE_AFTER_HOURS:
        f = "unknown"  # a stale feed is never shown as In stock
    elif row["qty"] <= 0:
        f = "out_of_stock"
    elif row["qty"] <= LOW_AT_OR_BELOW:
        f = "low"
    else:
        f = "in_stock"
    return {"flag": f, "qty": row["qty"], "as_of": row["as_of"].isoformat()}


def flags_for(c, clinic_id: str, molecules: list[str]) -> dict[str, dict]:
    stock = {
        r["medicine_id"]: r
        for r in c.execute(
            "select medicine_id, qty, as_of from medicine_stock where clinic_id = %s and medicine_id = any(%s)",
            (clinic_id, molecules),
        ).fetchall()
    }
    listed = {
        r["medicine_id"]
        for r in c.execute(
            "select medicine_id from formulary where medicine_id = any(%s)",
            (molecules,),
        ).fetchall()
    }
    out = {}
    for m in molecules:
        if m in stock:
            out[m] = flag(stock[m])
        elif m in listed:  # on the formulary but this clinic has no row: we cannot say
            out[m] = {"flag": "unknown", "qty": None, "as_of": None}
        else:
            out[m] = flag(None)
    return out
