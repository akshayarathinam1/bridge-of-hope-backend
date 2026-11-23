"""Serializers for the admin dashboard API (/api/v1/admin/)."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.accounts.permissions import user_role
from apps.campaigns.models import Campaign, PresetAmount
from apps.content.models import (
    HeroSection, ImpactStat, AboutSection, TeamMember,
    Program, GalleryImage, Event, FAQ, PolicyPage,
)
from apps.donations.models import Donation, Subscription
from apps.donors.models import Donor
from apps.inquiries.models import Inquiry
from apps.receipts.models import Receipt

User = get_user_model()


# ---------------------------------------------------------------------------
# Donations / subscriptions
# ---------------------------------------------------------------------------

ANONYMOUS_NAME = "Anonymous donor"

# Donation.status → the dashboard's transaction status
TRANSACTION_STATUS = {
    Donation.Status.CREATED: "pending",
    Donation.Status.PAID: "success",
    Donation.Status.FAILED: "failed",
    Donation.Status.REFUNDED: "refunded",
    Donation.Status.PARTIALLY_REFUNDED: "partially_refunded",
}


def mask_pan(pan: str) -> str:
    """ABCDE1234F → ABC••••34F. The full PAN never leaves the backend through the dashboard API."""
    if not pan:
        return ""
    return f"{pan[:3]}{'•' * 4}{pan[-3:]}" if len(pan) > 6 else "•" * len(pan)


class AdminDonationListSerializer(serializers.ModelSerializer):
    """List rows. Anonymous donors are masked here (and everywhere except the detail view)."""
    donor_name = serializers.SerializerMethodField()
    donor_email = serializers.SerializerMethodField()
    campaign_name = serializers.CharField(source="campaign.name", read_only=True)
    campaign_slug = serializers.CharField(source="campaign.slug", read_only=True)
    amount_inr = serializers.FloatField(read_only=True)
    refunded_inr = serializers.FloatField(read_only=True)
    transaction_id = serializers.CharField(source="id", read_only=True)
    receipt_number = serializers.SerializerMethodField()

    class Meta:
        model = Donation
        fields = [
            "id", "donor_name", "donor_email", "is_anonymous", "campaign_name", "campaign_slug",
            "amount_inr", "refunded_inr", "frequency", "status",
            "transaction_id", "receipt_number", "created_at", "paid_at",
        ]

    def get_donor_name(self, obj) -> str:
        return ANONYMOUS_NAME if obj.is_anonymous else obj.donor.full_name

    def get_donor_email(self, obj) -> str:
        return "" if obj.is_anonymous else obj.donor.email

    def get_receipt_number(self, obj) -> str | None:
        receipt = getattr(obj, "receipt", None)
        return receipt.receipt_number if receipt else None


class AdminReceiptSummarySerializer(serializers.ModelSerializer):
    pdf_ready = serializers.SerializerMethodField()

    class Meta:
        model = Receipt
        fields = ["id", "receipt_number", "financial_year", "status", "sent_to_email", "email_sent_at", "pdf_ready"]

    def get_pdf_ready(self, obj) -> bool:
        return True  # receipts are rendered on demand; field kept for the dashboard


class AdminDonorSummarySerializer(serializers.ModelSerializer):
    pan_masked = serializers.SerializerMethodField()

    class Meta:
        model = Donor
        fields = ["id", "full_name", "email", "phone", "pan_masked", "city", "state"]

    def get_pan_masked(self, obj) -> str:
        return mask_pan(obj.pan_number)


class AdminDonationDetailSerializer(AdminDonationListSerializer):
    """Detail: the real donor (needed for the 80G receipt), plus subscription, receipt and payment."""
    donor = AdminDonorSummarySerializer(read_only=True)
    subscription = serializers.SerializerMethodField()
    receipt = serializers.SerializerMethodField()
    transaction = serializers.SerializerMethodField()

    class Meta(AdminDonationListSerializer.Meta):
        fields = AdminDonationListSerializer.Meta.fields + ["donor", "subscription", "receipt", "transaction"]

    def get_donor_name(self, obj) -> str:
        return obj.donor.full_name

    def get_donor_email(self, obj) -> str:
        return obj.donor.email

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_subscription(self, obj):
        sub = obj.subscription
        return {"id": str(sub.id), "status": sub.status, "paid_cycles": sub.paid_cycles} if sub else None

    @extend_schema_field(AdminReceiptSummarySerializer(allow_null=True))
    def get_receipt(self, obj):
        receipt = getattr(obj, "receipt", None)
        return AdminReceiptSummarySerializer(receipt).data if receipt else None

    @extend_schema_field(serializers.DictField())
    def get_transaction(self, obj):
        return {
            "id": str(obj.id),
            "razorpay_order_id": obj.razorpay_order_id or "",
            "razorpay_payment_id": obj.razorpay_payment_id or "",
            "method": obj.payment_method or None,
            "status": TRANSACTION_STATUS[obj.status],
            "paid_at": obj.paid_at,
        }


class AdminRefundSerializer(serializers.Serializer):
    amount_inr = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("1"), required=False,
        help_text="Leave empty for a full refund of the remaining amount",
    )
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class AdminSubscriptionSerializer(serializers.ModelSerializer):
    donor_name = serializers.CharField(source="donor.full_name", read_only=True)
    donor_email = serializers.CharField(source="donor.email", read_only=True)
    campaign_name = serializers.CharField(source="campaign.name", read_only=True)
    amount_inr = serializers.SerializerMethodField()

    class Meta:
        model = Subscription
        fields = [
            "id", "donor_name", "donor_email", "campaign_name", "amount_inr",
            "status", "paid_cycles", "total_cycles", "razorpay_subscription_id",
            "created_at", "cancelled_at",
        ]

    def get_amount_inr(self, obj) -> float:
        return obj.amount_paise / 100


# ---------------------------------------------------------------------------
# Donors
# ---------------------------------------------------------------------------

class AdminDonorListSerializer(serializers.ModelSerializer):
    total_donated_inr = serializers.SerializerMethodField()
    donation_count = serializers.IntegerField(source="paid_count", read_only=True)

    class Meta:
        model = Donor
        fields = [
            "id", "full_name", "email", "phone", "city", "state", "pan_number",
            "wants_updates", "total_donated_inr", "donation_count", "created_at",
        ]

    def get_total_donated_inr(self, obj) -> float:
        return round((getattr(obj, "total_paise", 0) or 0) / 100, 2)


class AdminDonorDetailSerializer(AdminDonorListSerializer):
    donations = serializers.SerializerMethodField()

    class Meta(AdminDonorListSerializer.Meta):
        fields = AdminDonorListSerializer.Meta.fields + [
            "address_line1", "address_line2", "pincode", "country",
            "consent_given_at", "donations",
        ]

    @extend_schema_field(AdminDonationListSerializer(many=True))
    def get_donations(self, obj):
        qs = obj.donations.select_related("campaign", "receipt").order_by("-created_at")
        return AdminDonationListSerializer(qs, many=True).data


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

class AdminReceiptSerializer(AdminReceiptSummarySerializer):
    donation_id = serializers.UUIDField(source="donation.id", read_only=True)
    donor_name = serializers.CharField(source="donation.donor.full_name", read_only=True)
    amount_inr = serializers.FloatField(source="donation.amount_inr", read_only=True)
    campaign_name = serializers.CharField(source="donation.campaign.name", read_only=True)
    payment_id = serializers.CharField(source="donation.razorpay_payment_id", read_only=True)

    class Meta(AdminReceiptSummarySerializer.Meta):
        fields = AdminReceiptSummarySerializer.Meta.fields + [
            "donation_id", "donor_name", "amount_inr", "campaign_name", "payment_id", "created_at",
        ]


# ---------------------------------------------------------------------------
# Campaigns
# ---------------------------------------------------------------------------

class AdminPresetAmountSerializer(serializers.ModelSerializer):
    amount_inr = serializers.IntegerField(min_value=1)

    class Meta:
        model = PresetAmount
        fields = ["id", "amount_inr", "label", "is_default"]


class AdminCampaignSerializer(serializers.ModelSerializer):
    goal_inr = serializers.IntegerField(min_value=1)
    raised_inr = serializers.FloatField(read_only=True)
    progress_percent = serializers.FloatField(read_only=True)
    program = serializers.SlugRelatedField(
        slug_field="slug", queryset=Program.objects.all(), required=False, allow_null=True,
    )
    preset_amounts = AdminPresetAmountSerializer(many=True, required=False)

    class Meta:
        model = Campaign
        fields = [
            "id", "slug", "name", "tagline", "description", "program",
            "cover_image", "icon", "display_order",
            "goal_inr", "raised_inr", "progress_percent", "donor_count",
            "status", "is_featured", "allow_custom_amount", "ends_at",
            "preset_amounts", "created_at", "updated_at",
        ]
        # Totals are only ever changed by payment events
        read_only_fields = ["donor_count", "created_at", "updated_at"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["goal_inr"] = instance.goal_inr
        return data

    def _save_presets(self, campaign, presets):
        if presets is None:
            return
        campaign.preset_amounts.all().delete()
        PresetAmount.objects.bulk_create([
            PresetAmount(
                campaign=campaign,
                amount_paise=p["amount_inr"] * 100,
                label=p.get("label", ""),
                is_default=p.get("is_default", False),
            )
            for p in presets
        ])

    @transaction.atomic
    def create(self, validated_data):
        presets = validated_data.pop("preset_amounts", None)
        validated_data["goal_paise"] = validated_data.pop("goal_inr") * 100
        campaign = Campaign.objects.create(**validated_data)
        self._save_presets(campaign, presets)
        return campaign

    @transaction.atomic
    def update(self, instance, validated_data):
        presets = validated_data.pop("preset_amounts", None)
        if "goal_inr" in validated_data:
            validated_data["goal_paise"] = validated_data.pop("goal_inr") * 100
        instance = super().update(instance, validated_data)
        self._save_presets(instance, presets)
        return instance


# ---------------------------------------------------------------------------
# Inquiries
# ---------------------------------------------------------------------------

class AdminInquirySerializer(serializers.ModelSerializer):
    class Meta:
        model = Inquiry
        fields = [
            "id", "full_name", "email", "phone", "organization", "inquiry_type",
            "subject", "message", "status", "admin_notes", "ip_address",
            "created_at", "updated_at",
        ]
        # Only the workflow fields are editable; the submission itself is a record
        read_only_fields = [
            "id", "full_name", "email", "phone", "organization", "inquiry_type",
            "subject", "message", "ip_address", "created_at", "updated_at",
        ]


# ---------------------------------------------------------------------------
# Content (CMS)
# ---------------------------------------------------------------------------

MAX_IMAGE_BYTES = 10 * 1024 * 1024


class ContentModelSerializer(serializers.ModelSerializer):
    """CMS serializer: rejects images over 10 MB on every ImageField."""

    def validate(self, attrs):
        for name, value in attrs.items():
            if isinstance(self.fields.get(name), serializers.ImageField) and value and value.size > MAX_IMAGE_BYTES:
                raise serializers.ValidationError({name: "Images must be 10 MB or smaller."})
        return attrs


class OptionalSlugField(serializers.SlugRelatedField):
    """A slug relation where "" (what multipart forms send for "none") means null."""

    def to_internal_value(self, data):
        return None if data in ("", None) else super().to_internal_value(data)


def content_serializer(model_class, extra_fields=None):
    """Build a full read/write ModelSerializer for a CMS model."""
    attrs = {"Meta": type("Meta", (), {"model": model_class, "fields": "__all__"})}
    attrs.update(extra_fields or {})
    return type(f"Admin{model_class.__name__}Serializer", (ContentModelSerializer,), attrs)


AdminHeroSectionSerializer = content_serializer(HeroSection)
AdminImpactStatSerializer = content_serializer(ImpactStat)
AdminAboutSectionSerializer = content_serializer(AboutSection)
AdminTeamMemberSerializer = content_serializer(TeamMember)
AdminProgramSerializer = content_serializer(Program)
AdminGalleryImageSerializer = content_serializer(GalleryImage, {
    "program": OptionalSlugField(
        slug_field="slug", queryset=Program.objects.all(), required=False, allow_null=True,
    ),
})
AdminEventSerializer = content_serializer(Event)
AdminFAQSerializer = content_serializer(FAQ)
AdminPolicyPageSerializer = content_serializer(PolicyPage)


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

class AdminUserSerializer(serializers.ModelSerializer):
    """
    Dashboard accounts. There are no passwords: users sign in with their email and an emailed
    code (apps/accounts/otp.py), so the email must be unique, compared case-insensitively.
    """
    # Write-only: User has no `role` attribute, so reading it would crash; to_representation adds it.
    role = serializers.ChoiceField(choices=["admin", "superadmin"], write_only=True)
    email = serializers.EmailField()

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "first_name", "last_name",
            "role", "is_active", "last_login", "date_joined",
        ]
        read_only_fields = ["id", "is_active", "last_login", "date_joined"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["role"] = user_role(instance)
        return data

    def validate_email(self, value):
        value = value.strip()
        taken = User.objects.filter(email__iexact=value)
        if self.instance is not None:
            taken = taken.exclude(pk=self.instance.pk)
        if taken.exists():
            raise serializers.ValidationError("Someone already uses this email.")
        return value

    def _apply_role(self, user, role):
        user.is_staff = True
        user.is_superuser = role == "superadmin"

    def create(self, validated_data):
        role = validated_data.pop("role")
        user = User(**validated_data)
        self._apply_role(user, role)
        user.set_unusable_password()
        user.save()
        return user

    def update(self, instance, validated_data):
        role = validated_data.pop("role", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        if role:
            self._apply_role(instance, role)
        instance.save()
        return instance
