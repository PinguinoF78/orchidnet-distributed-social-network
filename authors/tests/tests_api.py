import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from authors.models import Author, Post, Inbox


pytestmark = pytest.mark.django_db

def make_author(user: User, display_name: str) -> Author:
    author = Author.objects.create(
        user=user,
        displayName=display_name,
        host="http://testserver/",
    )
    Inbox.objects.create(author=author)
    return author


@pytest.fixture
def user_a():
    return User.objects.create_user(username="alice", password="password")


@pytest.fixture
def user_b():
    return User.objects.create_user(username="rachel", password="password")


@pytest.fixture
def author_a(user_a):
    return make_author(user_a, "alice")


@pytest.fixture
def author_b(user_b):
    return make_author(user_b, "rachel")


@pytest.fixture
def client_a(client, user_a):
    client.force_login(user_a)
    return client


@pytest.fixture
def client_b(client, user_b):
    client.force_login(user_b)
    return client

def test_api_author_id_stable(client, author_a):
    """
    US 01.01 - Author identity URL is consistent
    """
    response1 = client.get(f"/api/authors/{author_a.id}/")
    response2 = client.get(f"/api/authors/{author_a.id}/")

    assert response1.status_code == 200
    assert response2.status_code == 200

    data1 = response1.json()
    data2 = response2.json()

    assert data1["id"] == data2["id"]
    assert str(author_a.id) in data1["id"]

def test_api_get_all_authors(client, author_a, author_b):
    """
    US 01.02 - Node hosts multiple authors
    """
    response = client.get("/api/authors/")

    assert response.status_code == 200
    data = response.json()

    names = [a["displayName"] for a in data["items"]]
    assert "alice" in names
    assert "rachel" in names


def test_api_get_single_author(client, author_a):
    """
    US 01.03 - Public profile page
    """
    response = client.get(f"/api/authors/{author_a.id}/")

    assert response.status_code == 200
    data = response.json()

    assert data["displayName"] == "alice"
    assert "id" in data
    assert "host" in data


def test_api_edit_profile_owner_only(client_a, author_a):
    """
    US 01.06 - Author can edit their own profile, not others
    """
    response = client_a.put(
        f"/api/authors/{author_a.id}/",
        data={
            "displayName": "Updated Name",
            "description": "New Bio"
        },
        content_type="application/json"
    )

    assert response.status_code == 200


def test_api_edit_profile_forbidden(client_b, author_a):
    response = client_b.put(
        f"/api/authors/{author_a.id}/",
        data={"displayName": "Hacked"},
        content_type="application/json"
    )

    assert response.status_code == 403

def test_api_manage_profile_requires_owner(client_b, author_a):
    """
    US 01.07 - API profile management restricted to owner
    """
    response = client_b.put(
        f"/api/authors/{author_a.id}/",
        data={"displayName": "Unauthorized"},
        content_type="application/json"
    )

    assert response.status_code == 403

def test_api_create_post(client_a, author_a):
    """
    US 02.01 + US 02.06 - Create plain text entry
    """
    response = client_a.post(
        f"/api/authors/{author_a.id}/posts/",
        data={
            "title": "API Post",
            "content": "Hello",
            "contentType": "text/plain",
            "visibility": "PUBLIC"
        },
        content_type="application/json"
    )

    assert response.status_code == 201
    assert Post.objects.count() == 1


def test_api_edit_post_owner(client_a, author_a):
    """
    US 02.03 + US 02.12 - Only owner can edit
    """
    post = Post.objects.create(
        author=author_a,
        title="Old",
        content="Old",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
    )

    response = client_a.put(
        f"/api/authors/{author_a.id}/posts/{post.id}/",
        data={
            "title": "Updated",
            "content": "Updated",
            "contentType": "text/plain",
            "visibility": "PUBLIC"
        },
        content_type="application/json"
    )

    assert response.status_code == 200
    post.refresh_from_db()
    assert post.title == "Updated"


def test_api_edit_post_forbidden(client_b, author_a):
    """
    US 02.03 + US 02.12 - Only owner can edit
    """
    post = Post.objects.create(
        author=author_a,
        title="Protected",
        content="No",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
    )

    response = client_b.put(
        f"/api/authors/{author_a.id}/posts/{post.id}/",
        data={"title": "Hack"},
        content_type="application/json"
    )

    assert response.status_code == 403

def test_api_create_markdown_post(client_a, author_a):
    """
    US 02.05 - API supports CommonMark
    """
    response = client_a.post(
        f"/api/authors/{author_a.id}/posts/",
        data={
            "title": "Markdown Post",
            "content": "# Heading",
            "contentType": "text/markdown",
            "visibility": "PUBLIC"
        },
        content_type="application/json"
    )

    assert response.status_code == 201
    data = response.json()
    assert data["contentType"] == "text/markdown"

def test_api_create_plain_text_content_type(client_a, author_a):
    """
    US 02.06 - API supports plain text explicitly
    """
    response = client_a.post(
        f"/api/authors/{author_a.id}/posts/",
        data={
            "title": "Plain",
            "content": "Hello",
            "contentType": "text/plain",
            "visibility": "PUBLIC"
        },
        content_type="application/json"
    )

    assert response.status_code == 201
    assert response.json()["contentType"] == "text/plain"

def test_api_soft_delete(client_a, author_a):
    """
    US 02.09 + US 08.14 - Soft delete
    """
    post = Post.objects.create(
        author=author_a,
        title="Delete",
        content="Bye",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
    )

    response = client_a.delete(
        f"/api/authors/{author_a.id}/posts/{post.id}/"
    )

    assert response.status_code in (200, 204)

    post.refresh_from_db()
    assert post.is_deleted is True

    # should not be visible through API
    hidden = client_a.get(
        f"/api/authors/{author_a.id}/posts/{post.id}/"
    )
    assert hidden.status_code == 404


'''def test_api_stream_sorted_newest_first(client_a, author_a):
    """
    US 03.02 - Stream newest first
    """
    old = Post.objects.create(
        author=author_a,
        title="Old",
        content="Old",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
        created_at=timezone.now() - timezone.timedelta(minutes=10)
    )

    new = Post.objects.create(
        author=author_a,
        title="New",
        content="New",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
        created_at=timezone.now()
    )

    response = client_a.get(
        f"/api/authors/{author_a.id}/stream"
    )

    assert response.status_code == 200
    posts = response.json()["items"]

    assert posts[0]["title"] == "New"
'''

def test_api_public_visible_to_anonymous(client, author_a):
    """
    US 04.01 + US 04.06 - Public visible to everyone in stream
    """
    post = Post.objects.create(
        author=author_a,
        title="Public",
        content="Visible",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
    )

    response = client.get(
        f"/api/authors/{author_a.id}/posts/{post.id}/"
    )

    assert response.status_code == 200


def test_api_unlisted_not_in_author_posts(client_a, author_a):
    """
    US 04.02 - Unlisted not in author posts
    """
    Post.objects.create(
        author=author_a,
        title="Unlisted",
        content="Hidden",
        content_type="text/plain",
        visibility=Post.Visibility.UNLISTED,
        type=Post.Type.TEXT,
    )

    response = client_a.get(
        f"/api/authors/{author_a.id}/posts/"
    )

    data = response.json()
    titles = [p["title"] for p in data["items"]]

    assert "Unlisted" not in titles

'''
def test_unlisted_not_in_stream(client_a, author_a):
    """
    US 04.02 - Unlisted not in stream
    """
    Post.objects.create(
        author=author_a,
        title="Unlisted Stream",
        content="Hidden",
        content_type="text/plain",
        visibility=Post.Visibility.UNLISTED,
        type=Post.Type.TEXT,
    )

    response = client_a.get(f"/api/authors/{author_a.id}/stream")
    titles = [p["title"] for p in response.json()["items"]]

    assert "Unlisted Stream" not in titles
'''

'''
def test_public_visible_in_other_author_stream(client_b, author_a, author_b):
    """
    US 04.06 - Public visible in everyone’s stream
    """
    Post.objects.create(
        author=author_a,
        title="Global Public",
        content="Visible to all",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
    )

    response = client_b.get(f"/api/authors/{author_b.id}/stream")

    titles = [p["title"] for p in response.json()["items"]]

    assert "Global Public" in titles
'''

def test_unlisted_accessible_by_link_anonymous(client, author_a):
    """
    US 04.07 - Unlisted accessible via direct link anonymously
    """
    post = Post.objects.create(
        author=author_a,
        title="Secret Link",
        content="Accessible",
        content_type="text/plain",
        visibility=Post.Visibility.UNLISTED,
        type=Post.Type.TEXT,
    )

    response = client.get(
        f"/api/authors/{author_a.id}/posts/{post.id}/"
    )

    assert response.status_code == 200

def test_deleted_hidden_from_normal_users(client_a, author_a):
    """
    US 04.09 - Deleted entries not visible to normal users
    """
    post = Post.objects.create(
        author=author_a,
        title="Deleted Hidden",
        content="Gone",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
        is_deleted=True,
    )

    response = client_a.get(
        f"/api/authors/{author_a.id}/posts/{post.id}/"
    )

    assert response.status_code == 404



@pytest.fixture
def admin_user():
    return User.objects.create_user(
        username="admin",
        password="password",
        is_staff=True
    )


@pytest.fixture
def admin_client(client, admin_user):
    client.force_login(admin_user)
    return client


def test_deleted_visible_to_admin(admin_client, author_a):
    """
    US 08.14 - Deleted posts remain in DB and admin can access
    """
    post = Post.objects.create(
        author=author_a,
        title="Admin Visible",
        content="Soft deleted",
        content_type="text/plain",
        visibility=Post.Visibility.PUBLIC,
        type=Post.Type.TEXT,
        is_deleted=True,
    )

    response = admin_client.get(
        f"/api/authors/{author_a.id}/posts/{post.id}/"
    )

    # Admin should still see it
    assert response.status_code == 200
