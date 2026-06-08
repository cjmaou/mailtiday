# create_test_pdf.py - Generate a test PDF receipt

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from datetime import datetime

def create_test_pdf():
    """Create a sample PDF receipt for testing"""
    
    c = canvas.Canvas("input/receipts/test_receipt.pdf", pagesize=letter)
    width, height = letter
    
    # Draw receipt content
    y = height - 50
    
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, y, "WALMART RECEIPT")
    y -= 30
    
    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"Date: {datetime.now().strftime('%Y-%m-%d')}")
    y -= 20
    c.drawString(50, y, "Store #: 1234")
    y -= 20
    c.drawString(50, y, "Cashier: John")
    y -= 30
    
    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, y, "Items:")
    y -= 20
    
    c.setFont("Helvetica", 10)
    items = [
        ("Milk 2% 1gal", "$4.98"),
        ("Bread White", "$2.99"),
        ("Eggs Dozen", "$5.99"),
        ("Coffee Beans", "$12.99"),
    ]
    
    for item, price in items:
        c.drawString(50, y, item)
        c.drawString(400, y, price)
        y -= 20
    
    y -= 10
    c.line(50, y, 550, y)
    y -= 20
    
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Subtotal:")
    c.drawString(400, y, "$26.95")
    y -= 20
    
    c.drawString(50, y, "Tax (8.5%):")
    c.drawString(400, y, "$2.29")
    y -= 20
    
    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, y, "TOTAL:")
    c.drawString(400, y, "$29.24")
    y -= 30
    
    c.setFont("Helvetica", 8)
    c.drawString(50, y, "Payment: Visa ****1234")
    y -= 15
    c.drawString(50, y, "Thank you for shopping at Walmart!")
    
    c.save()
    print("✅ Created test PDF receipt: input/receipts/test_receipt.pdf")

if __name__ == "__main__":
    from pathlib import Path
    Path("input/receipts").mkdir(parents=True, exist_ok=True)
    create_test_pdf()