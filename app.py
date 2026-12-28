import html, os, time
from pathlib import Path
import pandas as pd
import streamlit as st
import core

st.set_page_config(page_title="Invoice desk", page_icon="🧾", layout="wide")
COLOR = {"Pass": "#34d399", "Approve": "#34d399", "Review": "#fbbf24", "Reject": "#fb7185"}
MARK = {"Pass": "✓", "Review": "!", "Reject": "✕"}
STAMP = {"Approve": "Approved", "Review": "Needs review", "Reject": "Rejected"}
NEXT = {"Approve": "Ready to be paid.", "Review": "A person should check this before payment.",
        "Reject": "Do not pay this invoice."}

st.markdown("""<style>
.block-container{max-width:1150px;padding-top:4.5rem}
.stApp{background:linear-gradient(160deg,#0b1220 0%,#111b2e 55%,#0d1f22 100%)}
[data-testid="stHeader"]{background:transparent}
.head{background:#1b3358;color:#fff;border-radius:14px;padding:22px 28px;margin-bottom:14px}
.head h1{color:#fff;margin:0;padding:0;font-size:2rem}.head p{margin:4px 0 0;color:#c5d6e4}
.step{display:flex;gap:14px;align-items:flex-start;background:#172338;border:1px solid #2b3b55;
 border-left:5px solid var(--c);border-radius:8px;padding:11px 14px;margin-bottom:8px;color:#e6edf7}
.step i{background:var(--c);color:#0b1220;border-radius:50%;width:24px;height:24px;flex:none;
 display:grid;place-items:center;font-style:normal;font-weight:700}
.stamp{border:5px double var(--c);color:var(--c);border-radius:10px;text-align:center;
 padding:18px;transform:rotate(-2deg);margin:8px 0 18px;background:#172338}
.stamp b{font:700 2.4rem Georgia,serif;display:block}
.slip{background:#172338;color:#e6edf7;border:1px solid #2b3b55;border-radius:8px;padding:8px 18px}
.slip div{display:flex;justify-content:space-between;gap:12px;padding:7px 0;
 border-bottom:1px dashed #2b3b55}.slip div:last-child{border:0}
.tile{background:#172338;border:1px solid #2b3b55;border-top:6px solid var(--c);border-radius:10px;
 padding:14px 18px;color:#e6edf7}.tile b{font-size:2.2rem;color:var(--c);display:block}
</style>
<div class="head"><h1>🧾 Invoice desk</h1>
<p>Upload an invoice. See every check. Get a decision you can explain.</p></div>""",
            unsafe_allow_html=True)

def key():
    try:
        return st.secrets["GEMINI_API_KEY"]
    except Exception:
        return os.getenv("GEMINI_API_KEY")

def card(color, mark, title, detail):
    return (f'<div class="step" style="--c:{color}"><i>{mark}</i><span><b>{html.escape(title)}</b>'
            f'<br>{html.escape(str(detail))}</span></div>')

def process(name, pdf):
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("Checks")
        with st.spinner("Reading the invoice"):
            start = time.time()
            data, how = core.extract(pdf, key())
            how += f" in {time.time() - start:.1f} seconds"
        st.markdown(card("#2b6c99", "1", "Invoice read", how), unsafe_allow_html=True)
        decision, checks = core.decide(data)
        for check, result, detail in checks:
            time.sleep(0.15)  # paced so each stage can be followed
            st.markdown(card(COLOR[result], MARK[result], check, detail), unsafe_allow_html=True)
    core.save(name, data, decision, checks)
    with right:
        st.subheader("Decision")
        st.markdown(f'<div class="stamp" style="--c:{COLOR[decision]}"><b>{STAMP[decision]}</b>'
                    f'{NEXT[decision]}</div>', unsafe_allow_html=True)
        rows = ""
        for f in core.FIELDS:
            v = data.get(f)
            v = "Not found" if v is None else f"{v:,.2f}" if isinstance(v, float) else v
            label = f.replace("_no", " number").replace("_", " ").capitalize()
            rows += f"<div><span>{label}</span><b>{html.escape(str(v))}</b></div>"
        st.markdown(f'<div class="slip">{rows}</div>', unsafe_allow_html=True)

run, dash = st.tabs(["Process an invoice", "Dashboard"])
with run:
    a, b = st.columns(2)
    upload = a.file_uploader("Upload an invoice PDF", type="pdf")
    samples = sorted(p.name for p in Path("samples").glob("*.pdf"))
    pick = b.selectbox("Or choose a sample", samples, index=None)
    if st.button("Process invoice", type="primary", disabled=not (upload or pick)):
        if upload:
            process(upload.name, upload.getvalue())
        else:
            process(pick, (Path("samples") / pick).read_bytes())

with dash:
    with core.connect() as con:
        df = pd.read_sql("SELECT * FROM runs ORDER BY rowid DESC", con)
    for col, d in zip(st.columns(3), ["Approve", "Review", "Reject"]):
        part = df[df.decision == d]
        col.markdown(f'<div class="tile" style="--c:{COLOR[d]}">{STAMP[d]}<b>{len(part)}</b>'
                     f'₹{part.total.fillna(0).sum():,.0f}</div>', unsafe_allow_html=True)
    st.subheader("History")
    if df.empty:
        st.info("No runs yet. Process an invoice to see it here.")
    for r in df.head(15).itertuples():
        total = "no total" if pd.isna(r.total) else f"₹{r.total:,.0f}"
        st.markdown(card(COLOR[r.decision], MARK.get(r.decision, "✓"),
                         f"{r.vendor or 'Unknown vendor'} · {r.invoice_no or 'no number'} · {total}",
                         r.reasons), unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    c1.download_button("Download history (CSV)", df.to_csv(index=False), "history.csv")
    if c2.button("Clear history"):
        with core.connect() as con:
            con.execute("DELETE FROM runs")
        st.rerun()
