from django.test import TestCase
import base64
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from .models import Author, Post


class UserStoryTests(TestCase):

    def setUp(self):
        self.client = Client()

        self.user_a = User.objects.create_user(username="alice", password="pass123")
        self.author_a = Author.objects.create(
            user=self.user_a,
            displayName="Alice",
            host="http://testserver/",
            github="",
            profileImage="",
        )

        self.user_b = User.objects.create_user(username="bob", password="pass123")
        self.author_b = Author.objects.create(
            user=self.user_b,
            displayName="Bob",
            host="http://testserver/",
            github="",
            profileImage="",
        )

    # helpers

    def _make_post(
        self,
        *,
        author: Author,
        title: str,
        visibility: str,
        type_: str = Post.Type.TEXT,
        content: str = "hello",
        content_type: str = "text/plain",
        created_at=None,
        is_deleted: bool = False,
    ) -> Post:
        post = Post.objects.create(
            author=author,
            title=title,
            content=content,
            visibility=visibility,
            type=type_,
            content_type=content_type,
            is_deleted=is_deleted,
        )
        if created_at is not None:
            Post.objects.filter(id=post.id).update(created_at=created_at)
            post.refresh_from_db()
        return post

    # 0.02 — node can host multiple authors

    def test_US_0_02_authors_list_shows_multiple_authors(self):
        url = reverse("authors_list")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")

        self.assertIn("Alice", html)
        self.assertIn("Bob", html)

    # 01.05 — profile shows public posts, newest first

    def test_US_01_05_profile_shows_public_posts_newest_first(self):
        now = timezone.now()
        old_pub = self._make_post(
            author=self.author_a,
            title="Old Public",
            visibility=Post.Visibility.PUBLIC,
            created_at=now - timedelta(days=2),
        )
        self._make_post(
            author=self.author_a,
            title="Unlisted Should Not Appear",
            visibility=Post.Visibility.UNLISTED,
            created_at=now - timedelta(days=1),
        )
        new_pub = self._make_post(
            author=self.author_a,
            title="New Public",
            visibility=Post.Visibility.PUBLIC,
            created_at=now,
        )

        url = reverse("author_profile", kwargs={"id": self.author_a.id})
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")

        # public posts show up
        self.assertIn(old_pub.title, html)
        self.assertIn(new_pub.title, html)
        self.assertNotIn("Unlisted Should Not Appear", html)

        # newest first
        self.assertLess(html.index(new_pub.title), html.index(old_pub.title))

    # 02.11 — manage posts via browser

    def test_US_02_11_create_edit_delete_post_via_browser(self):
        self.client.login(username="alice", password="pass123")

        # create TEXT
        create_url = reverse("create_post", kwargs={"id": self.author_a.id})
        resp = self.client.post(
            create_url,
            data={
                "title": "Initial",
                "content": "hello",
                "visibility": Post.Visibility.PUBLIC,
                "type": Post.Type.TEXT,
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        post = Post.objects.get(author=self.author_a, title="Initial")
        self.assertFalse(post.is_deleted)

        # edit
        edit_url = reverse(
            "edit_post", kwargs={"id": self.author_a.id, "post_id": post.id}
        )
        resp2 = self.client.post(
            edit_url,
            data={
                "title": "Updated",
                "content": "new content",
                "visibility": Post.Visibility.UNLISTED,
            },
            follow=True,
        )
        self.assertEqual(resp2.status_code, 200)
        post.refresh_from_db()
        self.assertEqual(post.title, "Updated")
        self.assertEqual(post.content, "new content")
        self.assertEqual(post.visibility, Post.Visibility.UNLISTED)

        # delete
        delete_url = reverse(
            "delete_post", kwargs={"id": self.author_a.id, "post_id": post.id}
        )
        resp3 = self.client.post(delete_url, follow=True)
        self.assertEqual(resp3.status_code, 200)
        post.refresh_from_db()
        self.assertTrue(post.is_deleted)
        self.assertTrue(Post.objects.filter(id=post.id).exists())

        # not shown in own post list after deletion
        list_url = reverse("post_list", kwargs={"id": self.author_a.id})
        list_resp = self.client.get(list_url)
        self.assertEqual(list_resp.status_code, 200)
        self.assertNotIn("Updated", list_resp.content.decode("utf-8"))

    # 02.07 — Image posts can be created 

    def test_US_02_07_create_image_post_stores_base64(self):
        self.client.login(username="alice", password="pass123")

        img_bytes = b"\x89PNG\r\n\x1a\n" + b"FAKEPNGDATA"
        upload = SimpleUploadedFile("x.png", img_bytes, content_type="image/png")

        create_url = reverse("create_post", kwargs={"id": self.author_a.id})
        resp = self.client.post(
            create_url,
            data={
                "title": "My Image",
                "visibility": Post.Visibility.PUBLIC,
                "type": Post.Type.IMAGE, 
                "img": upload,
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)

        post = Post.objects.get(author=self.author_a, title="My Image")
        self.assertEqual(post.type, Post.Type.IMAGE)
        self.assertEqual(post.content_type, "image/png")

        decoded = base64.b64decode(post.content.encode("utf-8"))
        self.assertEqual(decoded, img_bytes)

    # 03.01 — public post listing behavior 

    def test_US_03_01_public_post_list_shows_only_public(self):
        now = timezone.now()
        self._make_post(
            author=self.author_a,
            title="Public Old",
            visibility=Post.Visibility.PUBLIC,
            created_at=now - timedelta(hours=2),
        )
        self._make_post(
            author=self.author_a,
            title="Unlisted Hidden",
            visibility=Post.Visibility.UNLISTED,
            created_at=now - timedelta(hours=1),
        )
        self._make_post(
            author=self.author_a,
            title="Friends Hidden",
            visibility=Post.Visibility.FRIENDS,
            created_at=now,
        )

        list_url = reverse("post_list", kwargs={"id": self.author_a.id})
        resp = self.client.get(list_url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")

        self.assertIn("Public Old", html)
        self.assertNotIn("Unlisted Hidden", html)
        self.assertNotIn("Friends Hidden", html)

    # 03.01.01 — Logged in author sees all of their own not deleted posts

    def test_US_03_01_01_author_sees_all_own_posts_in_list(self):
        self._make_post(author=self.author_a, title="P", visibility=Post.Visibility.PUBLIC)
        self._make_post(author=self.author_a, title="U", visibility=Post.Visibility.UNLISTED)
        self._make_post(author=self.author_a, title="F", visibility=Post.Visibility.FRIENDS)
        self._make_post(
            author=self.author_a,
            title="D",
            visibility=Post.Visibility.PUBLIC,
            is_deleted=True,
        )

        self.client.login(username="alice", password="pass123")
        list_url = reverse("post_list", kwargs={"id": self.author_a.id})
        resp = self.client.get(list_url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")

        self.assertIn("P", html)
        self.assertIn("U", html)
        self.assertIn("F", html)
        self.assertNotIn("<h3>D</h3>", html)  

    # 03.01.02 / 03.01.03 — unlisted is not on list but is accessible by direct link

    def test_US_03_01_02_unlisted_hidden_from_list_but_accessible_by_link(self):
        post = self._make_post(
            author=self.author_a,
            title="Secret Link",
            visibility=Post.Visibility.UNLISTED,
        )

        list_url = reverse("post_list", kwargs={"id": self.author_a.id})
        list_resp = self.client.get(list_url)
        self.assertEqual(list_resp.status_code, 200)
        self.assertNotIn("Secret Link", list_resp.content.decode("utf-8"))

        detail_url = reverse(
            "post_detail", kwargs={"id": self.author_a.id, "post_id": post.id}
        )
        detail_resp = self.client.get(detail_url)
        self.assertEqual(detail_resp.status_code, 200)

    # 04.03 — friends only posts which not accessible unless you're the author
    # 04.08 — non friends cannot access friends only posts

    def test_US_04_03_04_08_friends_only_hidden_from_non_author(self):
        post = self._make_post(
            author=self.author_a,
            title="Friends Only",
            visibility=Post.Visibility.FRIENDS,
        )

        detail_url = reverse(
            "post_detail", kwargs={"id": self.author_a.id, "post_id": post.id}
        )

        anon_resp = self.client.get(detail_url)
        self.assertEqual(anon_resp.status_code, 404)

        self.client.login(username="bob", password="pass123")
        other_resp = self.client.get(detail_url)
        self.assertEqual(other_resp.status_code, 404)

        # owner is allowed
        self.client.logout()
        self.client.login(username="alice", password="pass123")
        owner_resp = self.client.get(detail_url)
        self.assertEqual(owner_resp.status_code, 200)

    # 04.10 — author can always view their own not deleted posts regardless of visibility

    def test_US_04_10_author_can_view_own_posts_regardless_of_visibility(self):
        pub = self._make_post(author=self.author_a, title="P", visibility=Post.Visibility.PUBLIC)
        unl = self._make_post(author=self.author_a, title="U", visibility=Post.Visibility.UNLISTED)
        fri = self._make_post(author=self.author_a, title="F", visibility=Post.Visibility.FRIENDS)

        self.client.login(username="alice", password="pass123")
        for post in (pub, unl, fri):
            url = reverse(
                "post_detail", kwargs={"id": self.author_a.id, "post_id": post.id}
            )
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)

    # 08.11 — delete keeps data but hides it from normal views

    def test_US_08_11_soft_delete_keeps_row_in_db(self):
        self.client.login(username="alice", password="pass123")
        post = self._make_post(
            author=self.author_a,
            title="SoftDelete",
            visibility=Post.Visibility.PUBLIC,
        )

        delete_url = reverse(
            "delete_post", kwargs={"id": self.author_a.id, "post_id": post.id}
        )
        self.client.post(delete_url, follow=True)

        self.assertTrue(Post.objects.filter(id=post.id).exists())
        post.refresh_from_db()
        self.assertTrue(post.is_deleted)


class APISurfaceTests(TestCase):

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username="u", password="pass123")
        self.author = Author.objects.create(
            user=self.user,
            displayName="U",
            host="http://testserver/",
            github="",
            profileImage="",
        )

    def test_api_author_profile_shape(self):
        url = reverse("api_author_profile", kwargs={"id": self.author.id})
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        self.assertEqual(data.get("type"), "author")
        self.assertIn("id", data)
        self.assertIn("host", data)
        self.assertIn("displayName", data)
        self.assertIn("url", data)

    def test_api_delete_post_marks_deleted(self):
        post = Post.objects.create(
            author=self.author,
            title="x",
            content="y",
            visibility=Post.Visibility.PUBLIC,
            type=Post.Type.TEXT,
            content_type="text/plain",
        )

        url = reverse("api_delete_post", kwargs={"id": self.author.id, "post_id": post.id})
        resp = self.client.delete(url)
        self.assertEqual(resp.status_code, 200)

        post.refresh_from_db()
        self.assertTrue(post.is_deleted)