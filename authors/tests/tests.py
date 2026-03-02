from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from authors.models import Author, Post, Inbox


def make_author(user: User, display_name: str) -> Author:
    """
    Creates an Author + Inbox for a given User.
    """
    author = Author.objects.create(
        user=user,
        displayName=display_name,
        host="http://testserver/",
    )
    Inbox.objects.create(author=author)
    return author


class IdentityTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username="alice", password="password")
        self.author = make_author(self.user, "alice")

    def test_author_identity_url_stable(self):
        """US 01.01 - consistent identity """
        url_before = reverse("author_profile", args=[self.author.id])

        self.author.displayName = "Alice Updated"
        self.author.save()

        url_after = reverse("author_profile", args=[self.author.id])
        self.assertEqual(url_before, url_after)

    def test_multiple_authors_supported(self):
        """US 01.02 - node can host multiple authors"""
        user2 = User.objects.create_user(username="rachel", password="password")
        make_author(user2, "rachel")

        resp = self.client.get(reverse("authors_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "alice")
        self.assertContains(resp, "rachel")

class ProfileEditTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user1 = User.objects.create_user(username="alice", password="password")
        self.user2 = User.objects.create_user(username="rachel", password="password")
        self.author1 = make_author(self.user1, "alice")
        self.author2 = make_author(self.user2, "rachel")

    def test_edit_profile_owner_only(self):
        """US 01.06 - author can edit their own profile, not others"""
        self.client.login(username="alice", password="password")
        resp = self.client.get(reverse("edit_profile", args=[self.author2.id]))
        self.assertEqual(resp.status_code, 403)

    def test_manage_profile_owner_only(self):
        """US 01.07 - browser manage page, owner-only"""
        self.client.login(username="alice", password="password")

        # alice can access her manage page
        resp_ok = self.client.get(reverse("manage_profile", args=[self.author1.id]))
        self.assertEqual(resp_ok.status_code, 200)

        # alice cannot access rachel's manage page
        resp_forbidden = self.client.get(reverse("manage_profile", args=[self.author2.id]))
        self.assertEqual(resp_forbidden.status_code, 403)


class PostCRUDTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username="alice", password="password")
        self.author = make_author(self.user, "alice")
        self.client.login(username="alice", password="password")

    def test_create_post_plain_text(self):
        """US 02.01 + US 02.06 - create plain text entry"""
        resp = self.client.post(
            reverse("create_post", args=[self.author.id]),
            {
                "title": "Test Post",
                "content": "Hello world",
                "type": Post.Type.TEXT,
                "visibility": Post.Visibility.PUBLIC,
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Post.objects.count(), 1)

        post = Post.objects.first()
        self.assertEqual(post.type, Post.Type.TEXT)
        self.assertEqual(post.content_type, "text/plain")
        self.assertFalse(post.is_deleted)

    def test_create_post_commonmark(self):
        """US 02.05 """
        resp = self.client.post(
            reverse("create_post", args=[self.author.id]),
            {
                "title": "MD",
                "content": "# Hello",
                "type": Post.Type.COMMONMARK,
                "visibility": Post.Visibility.PUBLIC,
            },
        )
        self.assertEqual(resp.status_code, 302)
        post = Post.objects.get(title="MD")
        self.assertEqual(post.type, Post.Type.COMMONMARK)
        self.assertEqual(post.content_type, "text/markdown")

    def test_edit_post_owner_only(self):
        """US 02.03 + US 02.12 - only owner can edit"""
        post = Post.objects.create(
            author=self.author,
            title="Original",
            content="Test",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
        )

        resp = self.client.post(
            reverse("edit_post", args=[self.author.id, post.id]),
            {"title": "Updated", "content": "Updated", "visibility": Post.Visibility.PUBLIC},
        )
        self.assertEqual(resp.status_code, 302)
        post.refresh_from_db()
        self.assertEqual(post.title, "Updated")

    def test_delete_post_soft_delete(self):
        """US 02.09 + US 08.14 - soft delete"""
        post = Post.objects.create(
            author=self.author,
            title="Delete Me",
            content="Content",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
        )

        resp = self.client.post(reverse("delete_post", args=[self.author.id, post.id]))
        self.assertEqual(resp.status_code, 302)

        post.refresh_from_db()
        self.assertTrue(post.is_deleted)
        self.assertEqual(Post.objects.filter(id=post.id).count(), 1)


class VisibilityAndStreamTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user1 = User.objects.create_user(username="alice", password="password")
        self.user2 = User.objects.create_user(username="rachel", password="password")
        self.author1 = make_author(self.user1, "alice")
        self.author2 = make_author(self.user2, "rachel")

    def test_public_post_visible_to_anonymous_stream(self):
        """US 04.01 + US 04.06 - public visible to everyone in stream"""
        Post.objects.create(
            author=self.author1,
            title="Public Post",
            content="Visible",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
        )
        resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Public Post")

    def test_unlisted_not_in_public_stream_but_accessible_by_link(self):
        """US 04.02 + US 04.07 - unlisted not in stream, but accessible by direct URL"""
        post = Post.objects.create(
            author=self.author1,
            title="Unlisted Post",
            content="Hidden",
            content_type="text/plain",
            visibility=Post.Visibility.UNLISTED,
            type=Post.Type.TEXT,
        )

        # should not appear in public stream
        resp_stream = self.client.get(reverse("home"))
        self.assertNotContains(resp_stream, "Unlisted Post")

        # but direct link should work even without login
        resp_detail = self.client.get(reverse("post_detail", args=[self.author1.id, post.id]))
        self.assertEqual(resp_detail.status_code, 200)
        self.assertContains(resp_detail, "Unlisted Post")

    def test_deleted_not_in_stream(self):
        """US 03.01.04 + US 04.09 - deleted entries not shown in stream"""
        Post.objects.create(
            author=self.author1,
            title="Deleted Post",
            content="Gone",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
            is_deleted=True,
        )
        resp = self.client.get(reverse("home"))
        self.assertNotContains(resp, "Deleted Post")

    def test_stream_sorted_newest_first(self):
        """US 03.02 - stream newest first"""
        old = Post.objects.create(
            author=self.author1,
            title="Old",
            content="Old",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
        )

        Post.objects.filter(id=old.id).update(created_at=timezone.now() - timezone.timedelta(minutes=10))

        new = Post.objects.create(
            author=self.author1,
            title="New",
            content="New",
            content_type="text/plain",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
        )
        Post.objects.filter(id=new.id).update(created_at=timezone.now())

        resp = self.client.get(reverse("home"))
        html = resp.content.decode("utf-8")

        self.assertTrue(html.index("New") < html.index("Old"))