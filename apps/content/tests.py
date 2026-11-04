"""Website content refreshes the public site when it changes (apps/content/signals.py)."""

from unittest import mock

from django.test import TestCase, override_settings

from .models import Program


@override_settings(PUBLIC_SITE_REVALIDATE_URL="http://site.test/api/revalidate", REVALIDATE_SECRET="s3cret")
class PublicSiteRefreshTests(TestCase):
    def make_program(self, slug="test-program"):
        return Program.objects.create(slug=slug, name="Test", description="Test program")

    @mock.patch("apps.content.signals.threading.Timer")
    def test_saving_content_refreshes_the_site_after_commit(self, timer):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            program = self.make_program()
            program.name = "Renamed"
            program.save()
        timer.assert_not_called()  # nothing until the transaction commits
        for callback in callbacks:
            callback()
        # Each change restarts one debounced timer, which then refreshes once.
        self.assertEqual(timer.call_count, 2)
        self.assertEqual(timer.return_value.cancel.call_count, 1)
        self.assertEqual(timer.call_args.kwargs["args"], ("http://site.test/api/revalidate", "s3cret"))

    @mock.patch("apps.content.signals.threading.Timer")
    def test_deleting_content_refreshes_the_site(self, timer):
        program = self.make_program()
        with self.captureOnCommitCallbacks(execute=True):
            program.delete()
        timer.assert_called_once()

    @mock.patch("apps.content.signals.requests.post")
    def test_ping_sends_the_secret_and_survives_errors(self, post):
        from . import signals

        post.side_effect = signals.requests.ConnectionError("site is down")
        signals._ping_public_site("http://site.test/api/revalidate", "s3cret")  # must not raise
        post.assert_called_once_with(
            "http://site.test/api/revalidate", headers={"X-Revalidate-Secret": "s3cret"}, timeout=5
        )

    @mock.patch("apps.content.signals._ping_public_site")
    def test_refresh_pings_the_site_then_bumps_the_version(self, ping):
        from django.core.cache import cache
        from django.urls import reverse

        from . import signals

        cache.delete(signals.CONTENT_VERSION_KEY)
        url = reverse("content:content-version")
        self.assertEqual(self.client.get(url).json(), {"version": 0})
        signals._refresh("http://site.test/api/revalidate", "s3cret")
        ping.assert_called_once_with("http://site.test/api/revalidate", "s3cret")
        response = self.client.get(url)
        self.assertGreater(response.json()["version"], 0)
        self.assertEqual(response["Cache-Control"], "no-store")

    @override_settings(PUBLIC_SITE_REVALIDATE_URL="")
    @mock.patch("apps.content.signals._ping_public_site")
    def test_without_a_site_url_only_the_version_changes(self, ping):
        from . import signals

        before = signals.content_version()
        signals._refresh("", "")
        ping.assert_not_called()
        self.assertNotEqual(signals.content_version(), before)
