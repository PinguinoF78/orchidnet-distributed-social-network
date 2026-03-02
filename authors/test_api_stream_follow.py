"""API tests covering:
  - Stream: GET /api/authors/<author_id>/stream
  - Follow requests: GET /api/authors/<author_id>/follow_requests (or /follow-requests)
  - Followers: GET/PUT/DELETE /api/authors/<author_id>/followers(/<fqid>)
  - Following: GET/PUT/DELETE /api/authors/<author_id>/following(/<fqid>)
  - Inbox: POST /api/authors/<author_id>/inbox
"""


import json
import unittest
from datetime import timedelta
from urllib.parse import quote_plus

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from .models import Author, Post


class APIFollowAndStreamTests(TestCase):

    def setUp(self):
        self.client = Client()

        # Use an API-ish host so branches that generate api_url from host behave nicely.
        self.user_a = User.objects.create_user(username="api_alice", password="pass123")
        self.author_a = Author.objects.create(
            user=self.user_a,
            displayName="API Alice",
            host="http://testserver/api/",
            github="",
            profileImage="",
        )

        self.user_b = User.objects.create_user(username="api_bob", password="pass123")
        self.author_b = Author.objects.create(
            user=self.user_b,
            displayName="API Bob",
            host="http://testserver/api/",
            github="",
            profileImage="",
        )

    # helpers

    def _first_existing(self, method: str, paths, *, data=None, content_type=None):
        """
        Try a few candidate URLs and return the first non-404 response.
        If all are 404, skip the test (endpoint not implemented yet).
        """
        for p in paths:
            resp = getattr(self.client, method)(p, data=data, content_type=content_type)
            if resp.status_code != 404:
                return p, resp
        self.skipTest(f"Endpoint not implemented yet (all 404): {paths}")

    def _extract_post_list(self, payload):
        """
        Different branches return different shapes:
          - list: [ {...}, {...} ]
          - dict with items/src/posts/entries
        Normalize to a list of dicts.
        """
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            for key in ("items", "src", "posts", "entries", "following", "followers"):
                if key in payload and isinstance(payload[key], list):
                    return payload[key]
        self.fail(f"Unrecognized JSON shape for list response: {type(payload)} {payload}")

    def _ensure_inbox_model(self):
        """
        Some branches have Inbox model; some don't.
        """
        try:
            from .models import Inbox  # type: ignore
            return Inbox
        except Exception:
            return None

    # stream

    def test_api_author_stream_public_sorted_newest_first(self):
        now = timezone.now()

        Post.objects.create(
            author=self.author_a,
            title="Old Public",
            content="old",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
            created_at=now - timedelta(minutes=10),
        )

        Post.objects.create(
            author=self.author_a,
            title="New Public",
            content="new",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
            created_at=now,
        )

        Post.objects.create(
            author=self.author_a,
            title="Unlisted Hidden",
            content="nope",
            content_type="text/plain",
            visibility=Post.Visibility.UNLISTED,
            type=Post.Type.TEXT,
            created_at=now - timedelta(minutes=5),
        )

        Post.objects.create(
            author=self.author_a,
            title="Deleted Hidden",
            content="nope",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
            is_deleted=True,
            created_at=now - timedelta(minutes=3),
        )

        paths = [
            f"/api/authors/{self.author_a.id}/stream/",
            f"/api/authors/{self.author_a.id}/stream",
        ]
        _, resp = self._first_existing("get", paths)
        self.assertEqual(resp.status_code, 200)

        posts = self._extract_post_list(resp.json())
        titles = [p.get("title") for p in posts]

        self.assertIn("Old Public", titles)
        self.assertIn("New Public", titles)
        self.assertNotIn("Unlisted Hidden", titles)
        self.assertNotIn("Deleted Hidden", titles)

        # Newest first (relative check)
        self.assertLess(titles.index("New Public"), titles.index("Old Public"))

    # follow requests lists

    def test_api_follow_requests_list_auth_and_shape(self):
        # Candidate endpoints 
        paths = [
            f"/api/authors/{self.author_a.id}/follow_requests/",
            f"/api/authors/{self.author_a.id}/follow-requests/",
            f"/api/authors/{self.author_a.id}/follow_requests",
            f"/api/authors/{self.author_a.id}/follow-requests",
        ]

        # If it exists, it should usually require auth for the same author.
        # First try without auth; if it’s 401/403 we’ll log in and continue.
        _, resp0 = self._first_existing("get", paths)
        if resp0.status_code in (401, 403):
            self.client.force_login(self.user_a)
            _, resp = self._first_existing("get", paths)
        else:
            resp = resp0  # endpoint is public on this branch

        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        # Accept either dict-wrapped or list; just require it to be "list-ish"
        if isinstance(data, dict):
            self.assertIn("type", data)
            items = self._extract_post_list(data)
            self.assertIsInstance(items, list)
        elif isinstance(data, list):
            self.assertIsInstance(data, list)
        else:
            self.fail(f"Unexpected follow_requests response type: {type(data)}")

    # -------------------------
    # FOLLOWERS / FOLLOWING / INBOX
    # -------------------------

    def test_api_following_followers_and_inbox_flow_smoke(self):
        """
        Minimal end-to-end smoke:
          - PUT following/<fqid> should create a follow request (or equivalent)
          - follower can accept via PUT followers/<fqid>
        This auto-skips if the endpoints aren’t present yet.
        """
        # Only attempt if the project has api_url (fqid needs it)
        if not hasattr(self.author_a, "api_url") or not hasattr(self.author_b, "api_url"):
            self.skipTest("Author.api_url not present on this branch (follow API not ready).")

        following_list_paths = [f"/api/authors/{self.author_a.id}/following/"]
        followers_list_paths = [f"/api/authors/{self.author_b.id}/followers/"]
        inbox_paths = [
            f"/api/authors/{self.author_b.id}/inbox/",
            f"/api/authors/{self.author_b.id}/inbox",
        ]

        # If any of these are missing, skip (not implemented yet)
        self._first_existing("get", following_list_paths)
        self._first_existing("get", followers_list_paths)
        self._first_existing("post", inbox_paths, data=json.dumps({}), content_type="application/json")

        # Use URL-encoded fqid
        fqid_b = quote_plus(str(self.author_b.api_url))
        fqid_a = quote_plus(str(self.author_a.api_url))

        following_item_paths = [
            f"/api/authors/{self.author_a.id}/following/{fqid_b}/",
            f"/api/authors/{self.author_a.id}/following/{fqid_b}",
        ]
        followers_item_paths = [
            f"/api/authors/{self.author_b.id}/followers/{fqid_a}/",
            f"/api/authors/{self.author_b.id}/followers/{fqid_a}",
        ]

        # Actor (A) sends follow request (PUT following/<fqid>)
        self.client.force_login(self.user_a)
        _, put_follow = self._first_existing("put", following_item_paths)
        self.assertIn(put_follow.status_code, (200, 201, 204))

        # Target (B) accepts via PUT followers/<fqid>
        self.client.logout()
        self.client.force_login(self.user_b)
        _, put_accept = self._first_existing("put", followers_item_paths)
        self.assertIn(put_accept.status_code, (200, 201, 204))

        # Optional: verify the relationship exists if the model fields exist
        if hasattr(self.author_b, "followers"):
            self.author_b.refresh_from_db()
            self.assertTrue(
                self.author_b.followers.filter(id=self.author_a.id).exists()
                or (hasattr(self.author_b, "friends") and self.author_b.friends.filter(id=self.author_a.id).exists())
            )