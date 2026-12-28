"""Invoice pipeline: read -> extract -> check -> decide. AI only reads; rules decide."""
import io, json, os, re, sqlite3, time
import pandas as pd
import pdfplumber

TOLERANCE = 0.02  # an invoice may exceed the PO balance by 2%
DB = "history.db"
FIELDS = ["vendor", "invoice_no", "date", "po_no", "subtotal", "tax", "total"]

def read_text(pdf):
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        return "\n".join(page.extract_text() or "" for page in doc.pages).strip()

def ai_extract(pdf, key):
    from google import genai
    from google.genai import types
    prompt = (f"Extract these fields from the invoice as JSON: {FIELDS}. "
              "date as YYYY-MM-DD, amounts as plain numbers. Use null if not clearly "
              "printed. Never guess or calculate a value.")
    client = genai.Client(api_key=key, vertexai=False,
                          http_options=types.HttpOptions(api_version="v1beta"))  # keep a reference so it is not closed early
    main = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    # fast model first, larger model as backup
    models = [main, "gemini-3.8-flash"]
    for attempt, model in enumerate(models):
        try:
            reply = client.models.generate_content(
                model=model,
                contents=[types.Part.from_bytes(data=pdf, mime_type="application/pdf"), prompt],
                config=types.GenerateContentConfig(response_mime_type="application/json"))
            return json.loads(reply.text)
        except Exception:
            if attempt == len(models) - 1:
                raise
            time.sleep(1)

def basic_extract(text):
    """Backup without AI. Only understands simple 'Label: value' layouts."""
    def find(label):
        m = re.search(rf"^{label}\s*:\s*(.+)$", text, re.M | re.I)
        return m.group(1).strip() if m else None
    def money(label):
        v = find(label)
        return float(re.sub(r"[^\d.]", "", v)) if v else None
    return {"vendor": find("Vendor"), "invoice_no": find("Invoice No"),
            "date": find("Date"), "po_no": find("PO"),
            "subtotal": money("Subtotal"), "tax": money("Tax"), "total": money("Total")}

def tidy(data):
    """AI replies can vary in shape, so make them uniform before the rules run."""
    if isinstance(data, list) and len(data) == 1:
        data = data[0]
    if not isinstance(data, dict):
        raise ValueError("unexpected AI reply")
    out = {f: data.get(f) for f in FIELDS}
    for f in ["subtotal", "tax", "total"]:
        if out[f] is not None:
            out[f] = float(str(out[f]).replace(",", ""))
    return out

def extract(pdf, key=None):
    text = read_text(pdf)
    if key:
        try:
            return tidy(ai_extract(pdf, key)), "Read by Gemini"
        except Exception as e:
            note = f"AI failed ({type(e).__name__}: {str(e)[:200]}), used basic reader"
            return basic_extract(text), note
    if not text:
        return dict.fromkeys(FIELDS), "Scanned image: an AI key is needed to read it"
    return basic_extract(text), "Read by basic reader (no AI key)"

def clean_number(s):
    """INV-0042, inv 42 and INV42 all become INV42."""
    s = re.sub(r"[^A-Z0-9]", "", str(s).upper())
    return re.sub(r"\d+", lambda m: str(int(m.group())), s)

def clean_name(s):
    s = re.sub(r"\b(PVT|PRIVATE|LTD|LIMITED|LLP)\b", "", str(s).upper())
    return re.sub(r"[^A-Z0-9]", "", s)

def connect():
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS runs(time TEXT DEFAULT CURRENT_TIMESTAMP,"
                "file TEXT, vendor TEXT, invoice_no TEXT, po_no TEXT, total REAL,"
                "decision TEXT, reasons TEXT)")
    return con

def decide(d):
    """Returns (decision, checks). Any Reject wins, then any Review, else Approve."""
    checks = []
    def add(name, result, detail):
        checks.append((name, result, detail))

    missing = [f for f in ["vendor", "invoice_no", "date", "total"] if not d.get(f)]
    add("Required fields", "Review" if missing else "Pass",
        f"Missing: {', '.join(missing)}" if missing else "All present")

    sub, tax, total = d.get("subtotal"), d.get("tax"), d.get("total")
    if None not in (sub, tax, total):
        ok = abs(sub + tax - total) <= 1
        add("Arithmetic", "Pass" if ok else "Review",
            f"{sub:,.2f} + {tax:,.2f} vs total {total:,.2f}")

    vendors = pd.read_csv("vendors.csv")
    known = {clean_name(v) for v in vendors.vendor}
    vendor = clean_name(d.get("vendor") or "")
    add("Approved vendor", "Pass" if vendor in known else "Reject",
        d.get("vendor") or "No vendor found") if vendor else None

    with connect() as con:
        past = pd.read_sql("SELECT * FROM runs", con)
    same = past[past.vendor.fillna("").map(clean_name) == vendor]

    if vendor and d.get("invoice_no"):
        hit = same[same.invoice_no.fillna("").map(clean_number) == clean_number(d["invoice_no"])]
        approved = hit[hit.decision == "Approve"]
        if len(approved):
            old = approved.iloc[0]
            add("Duplicate", "Reject" if total in (None, old.total) else "Review",
                f"{d['invoice_no']} matches approved {old.invoice_no} ({old.total:,.2f})")
        else:
            add("Duplicate", "Pass", "No approved invoice with this number")

    pos = pd.read_csv("purchase_orders.csv")
    mine = pos[pos.vendor.map(clean_name) == vendor]
    po = mine[mine.po_no == d.get("po_no")]
    if d.get("po_no") and po.empty:
        add("PO match", "Review", f"{d['po_no']} not found for this vendor")
    elif not d.get("po_no"):
        guess = f"Possible match: {mine.po_no.iloc[0]}" if len(mine) == 1 else "No clear match"
        add("PO match", "Review", f"No PO on invoice. {guess}. A person must confirm")
    else:
        add("PO match", "Pass", d["po_no"])
        if total:
            billed = past[(past.po_no == d["po_no"]) & (past.decision == "Approve")].total.sum()
            left = po.amount.iloc[0] - billed
            over = total - left
            add("PO balance", "Pass" if total <= left * (1 + TOLERANCE) else "Review",
                f"PO {po.amount.iloc[0]:,.0f}, already approved {billed:,.0f}, left {left:,.0f}, "
                f"this invoice {total:,.0f}" + (f", over by {over:,.0f}" if over > 0 else ""))

    results = [c[1] for c in checks]
    decision = "Reject" if "Reject" in results else "Review" if "Review" in results else "Approve"
    return decision, checks

def save(file, d, decision, checks):
    reasons = "; ".join(f"{n}: {t}" for n, r, t in checks if r != "Pass") or "All checks passed"
    with connect() as con:
        con.execute("INSERT INTO runs(file,vendor,invoice_no,po_no,total,decision,reasons)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (file, d.get("vendor"), d.get("invoice_no"), d.get("po_no"),
                     d.get("total"), decision, reasons))
