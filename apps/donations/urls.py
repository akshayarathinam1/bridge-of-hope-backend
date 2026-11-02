"""Donations URL configuration."""

from django.urls import path
from . import views

app_name = "donations"

urlpatterns = [
    # Step 1: Create Razorpay order
    path("create-order/", views.CreateOrderView.as_view(), name="create-order"),

    # Step 3: Verify payment signature after Checkout closes
    path("verify/", views.VerifyPaymentView.as_view(), name="verify-payment"),

    # Step 3 (subscription): Verify subscription payment signature
    path("verify-subscription/", views.VerifySubscriptionView.as_view(), name="verify-subscription"),

    # Step 5: Thank-you page — payment + receipt status
    path("<uuid:pk>/status/", views.DonationStatusView.as_view(), name="donation-status"),
]
