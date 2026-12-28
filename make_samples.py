from reportlab.pdfgen import canvas

def make(name, vendor, no, po, sub, total=True):
    c = canvas.Canvas(f"samples/{name}.pdf")
    lines = ["TAX INVOICE", f"Vendor: {vendor}", f"Invoice No: {no}", "Date: 2026-12-10",
             f"PO: {po}", f"Subtotal: {sub:.2f}", f"Tax: {sub*0.18:.2f}"]
    if total:
        lines.append(f"Total: {sub*1.18:.2f}")
    for i, line in enumerate(lines):
        c.drawString(72, 780 - i * 24, line)
    c.save()

make("1_happy_path", "Sharma Office Supplies Pvt Ltd", "INV-0042", "PO-101", 20000)
make("2_disguised_duplicate", "Sharma Office Supplies", "INV42", "PO-101", 20000)
make("3a_split_po_first", "Ganga Packaging", "GP-1", "PO-102", 50000)
make("3b_split_po_over", "Ganga Packaging", "GP-2", "PO-102", 45000)
make("4_missing_total", "Kashi IT Services", "K-77", "PO-103", 30000, total=False)
make("5_unknown_vendor", "Delhi Traders", "DT-9", "PO-101", 10000)
make("6_no_po", "Kashi IT Services", "K-80", "", 10000)
make("7_over_po", "Kashi IT Services", "K-81", "PO-103", 60000)
make("8_within_tolerance", "Kashi IT Services", "K-82", "PO-103", 42700)
make("missing_details","","K-82", "PO-103", 42700)
make("missing_details_2","ABC","", "PO-103", 42700)
make("missing_details_3","ABC","K-82", "", 42700)
