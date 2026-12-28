"""Regenerate the synthetic PDF documents (needs requirements-dev.txt).

Usage: python -m scripts.generate_pdfs
"""

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from app.core.config import PROJECT_ROOT

BREAK = object()

DOCUMENTS = {
    "information_security_policy.pdf": (
        "Information Security Policy",
        [
            (
                "1. Data classification",
                "Meridian Systems uses three data classes: Public, Internal and Confidential. "
                "Customer records, payroll data and source code are Confidential. Confidential "
                "data must be encrypted at rest and in transit, and must never be copied to "
                "personal devices or personal cloud storage.",
            ),
            (
                "2. Reporting a security incident",
                "Report any suspected incident within 1 hour to security@meridian.example or call "
                "extension 4444. Do not switch off the affected device, because that destroys "
                "evidence. Disconnect it from the network instead and wait for IT Security.",
            ),
            (
                "3. Phishing messages",
                "Use the Report Phishing button in Outlook to send a suspicious message to IT "
                "Security. Do not click links, open attachments or reply. If you already entered "
                "your password, change it at once and report an incident.",
            ),
            BREAK,
            (
                "4. Lost or stolen devices",
                "Report a lost or stolen laptop or phone within 1 hour. IT Security wipes the "
                "device remotely and blocks its certificates. File a police report for theft and "
                "send the reference number to IT Security within 2 business days.",
            ),
            (
                "5. Use of AI tools",
                "Only AI tools from the software catalogue may be used for work. Never paste "
                "Confidential data into a public AI service. Check generated content before you "
                "send it to a customer.",
            ),
            (
                "6. Removable media",
                "USB storage is blocked on managed laptops. Exceptions need approval from IT "
                "Security and are valid for 30 days. Approved USB drives must be encrypted.",
            ),
        ],
    ),
    "travel_and_expense_policy.pdf": (
        "Travel and Expense Policy",
        [
            (
                "1. Booking travel",
                "Book flights, trains and hotels in the TravelHub portal. Economy class is the "
                "standard for flights under 6 hours. Premium economy is allowed for longer "
                "flights. Manager approval is needed for every international trip.",
            ),
            (
                "2. Hotel and meal limits",
                "The hotel limit is 180 USD per night, or 260 USD in New York, London and "
                "Singapore. The daily meal limit is 65 USD. Alcohol is not reimbursed.",
            ),
            (
                "3. Submitting expenses",
                "Submit expenses in the finance ERP within 30 days of the purchase. Attach a "
                "receipt for every item above 25 USD. Approved expenses are paid with the next "
                "monthly payroll.",
            ),
            BREAK,
            (
                "4. Home office allowance",
                "Employees who work from home at least 2 days a week can claim a one-time "
                "allowance of 400 USD for a desk, a chair or a monitor. The allowance can be "
                "claimed again after 4 years.",
            ),
            (
                "5. Mileage",
                "Use of a private car is reimbursed at 0.67 USD per mile. Parking and tolls are "
                "reimbursed with a receipt. Fines are never reimbursed.",
            ),
        ],
    ),
}


def main() -> None:
    styles = getSampleStyleSheet()
    for filename, (title, sections) in DOCUMENTS.items():
        story = [Paragraph(title, styles["Title"]), Spacer(1, 12)]
        for section in sections:
            if section is BREAK:
                story.append(PageBreak())
                continue
            heading, body = section
            story += [
                Paragraph(heading, styles["Heading2"]),
                Paragraph(body, styles["BodyText"]),
                Spacer(1, 8),
            ]
        path = PROJECT_ROOT / "data" / "documents" / filename
        # "invariant" removes timestamps, so the output is reproducible.
        SimpleDocTemplate(
            str(path), pagesize=A4, title=title, author="Meridian Systems", invariant=1
        ).build(story)
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
