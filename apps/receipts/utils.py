"""Receipt helpers: the template context and amount-in-words used by the emailed 80G receipt."""

from django.conf import settings


def amount_to_words(amount: int) -> str:
    """Convert an integer rupee amount to Indian English words."""
    if amount == 0:
        return "Zero Rupees Only"

    ones = [
        "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
        "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
        "Seventeen", "Eighteen", "Nineteen",
    ]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def _below_hundred(n):
        if n < 20:
            return ones[n]
        return tens[n // 10] + (" " + ones[n % 10] if n % 10 else "")

    def _below_thousand(n):
        if n < 100:
            return _below_hundred(n)
        return ones[n // 100] + " Hundred" + (" " + _below_hundred(n % 100) if n % 100 else "")

    parts = []
    crore, amount = divmod(amount, 10_000_000)
    lakh, amount = divmod(amount, 100_000)
    thousand, amount = divmod(amount, 1000)

    if crore:
        parts.append(_below_thousand(crore) + " Crore")
    if lakh:
        parts.append(_below_thousand(lakh) + " Lakh")
    if thousand:
        parts.append(_below_thousand(thousand) + " Thousand")
    if amount:
        parts.append(_below_thousand(amount))

    return " ".join(parts) + " Rupees Only"


def build_receipt_context(receipt) -> dict:
    """Template context for the 80G receipt (receipt, donation, donor and organisation details)."""
    donation = receipt.donation
    donor = donation.donor
    # Details the donor entered for this donation (see donations.services.build_donor_snapshot);
    # older donations without a snapshot fall back to the donor record.
    snapshot = donation.notes.get("donor") or {}

    def donor_field(name: str) -> str:
        return snapshot.get(name) or getattr(donor, name, "") or ""

    address = ", ".join(filter(None, [
        donor_field("address_line1"), donor_field("address_line2"),
        donor_field("city"), donor_field("state"), donor_field("pincode"),
        donor.country,
    ])) if snapshot else donor.full_address

    return {
        "org_name": settings.ORG_NAME,
        "org_pan": settings.ORG_PAN,
        "org_80g_reg": settings.ORG_80G_REG_NO,
        "org_12a_reg": settings.ORG_12A_REG_NO,
        "org_darpan_id": settings.ORG_DARPAN_ID,
        "org_address": settings.ORG_ADDRESS,
        "org_phone": settings.ORG_PHONE,
        "org_email": settings.ORG_EMAIL,

        "receipt_number": receipt.receipt_number,
        "receipt_date": receipt.created_at,
        "financial_year": receipt.financial_year,

        "amount_inr": donation.amount_inr,
        "amount_words": amount_to_words(donation.amount_paise // 100),
        "frequency": donation.get_frequency_display(),
        "campaign_name": donation.campaign.name,
        "payment_id": donation.razorpay_payment_id or "",
        "payment_date": donation.paid_at,

        "donor_name": donor_field("full_name"),
        "donor_email": donor_field("email"),
        "donor_phone": donor_field("phone"),
        "donor_address": address,
        "donor_pan": donor_field("pan_number") or "Not provided",
    }
