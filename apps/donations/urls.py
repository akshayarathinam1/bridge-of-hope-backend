"""Donations URL configuration."""

from django.urls import path
from . import views

app_name = "donations"

urlpatterns = [
    # Step 1: Create Razorpay order
    path("create-order/", views.CreateOrderView.as_view(), name="create-order"),

    # Step 3: Verify payment signature after Checkout closes
    path("verify/", views.VerifyPaymentView.as_view(), name="verify-payment"),

    # Temporary manual bank-transfer flow (BANK_TRANSFER_ENABLED)
    path("bank-transfer/", views.BankTransferView.as_view(), name="bank-transfer"),
    path("<uuid:pk>/bank-reference/", views.BankReferenceView.as_view(), name="bank-reference"),

    # Step 5: Thank-you page — payment + receipt status
    path("<uuid:pk>/status/", views.DonationStatusView.as_view(), name="donation-status"),
]
