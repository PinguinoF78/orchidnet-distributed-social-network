from django.shortcuts import render, get_object_or_404, redirect
from .models import Author, Post, Inbox
from .forms import AuthorForm
from django.contrib.auth import authenticate, login
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseNotFound, Http404, JsonResponse

from django.contrib.auth.decorators import login_required       # to confirm logins before creating posts
from django.views.decorators.http import require_http_methods
from markdown_it import MarkdownIt
from django.db.models import Q
from django.urls import reverse

import base64 # to handle images
import urllib.parse
import requests

# for api views
import json
from django.views.decorators.http import require_http_methods       # to automatically reject (405 error) for unaccepted methods
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.authentication import SessionAuthentication, BasicAuthentication
from rest_framework.permissions import IsAuthenticated
from drf_spectacular.utils import extend_schema, OpenApiExample, OpenApiResponse, OpenApiParameter
from .serializers import AuthorSerializer, PostCreateSerializer
from rest_framework.response import Response



def author_profile(request, id):
    """
    Displays a single author's public profile page.
     - Retrieves the Author object based on the provided ID.
     - Renders the 'authors/profile.html' template with the author's information.
     - If the author does not exist, returns a 404 error.

    Every author in a distributed social network must have a stable, publicly accessible identity page.
    This page allows other users and nodes to view author information using their permanent UUID-based URL.
    Using UUID ensures identity consistency across nodes, prevents identity conflicts, and the author's identity can be reliably accessed, shared, and referenced even if display names change.  
    """
    author = get_object_or_404(Author, id=id)

    if hasattr(request.user, "author") and request.user.author==author:
        posts = Post.objects.filter(author=author, is_deleted=False).order_by('-created_at')

        return render(request, 'authors/profile.html', {
            'author': author,
            'posts': posts,
            'is_user': True
        })
    
    else:
        posts  = (Post.objects.filter(is_deleted=False)
                              .filter(visibility=Post.Visibility.PUBLIC)
                              .filter(author_id__exact=author.id) | request.user.author.inbox.posts.all()).distinct().order_by('-created_at')
        
        return render(request, 'authors/profile.html', {
            'author': author,
            'posts': posts,
            'is_user': False
        })


def authors_list(request):
    """
    Displays a list of all authors hosted on THIS node.

    This fulfills the requirement that a node must be able to host multiple authors.

    In a distributed social network, each node acts as a server responsible for managing its own authors.
    This view proves that our node can store, manage, and present multiple independent author identities.

    This list also becomes the foundation for future features like:
    - discovering authors
    - following authors
    - browsing profiles
    - federation with other nodes

    Without this, the node would only support a single user, which violates the distributed social network model.
    """
    # Retrieve all authors stored in THIS node's database.
    authors = Author.objects.all()

    return render(request, 'authors/authors_list.html', {
        'authors': authors
    })

@login_required
def edit_profile(request, id):
    """
    Allows an author to edit their profile information.

    Authors must be able to update their identity metadata while preserving their permanent identity.

    This view ensures:
    - Editable fields can be updated
    - Permanent identity fields remain unchanged
    - Changes persist in the database
    """
    author = get_object_or_404(Author, id=id)

    # Ensure the logged-in user matches the author
    if request.user != author.user:
        return HttpResponseForbidden("You cannot edit another author's profile.")

    if request.method == 'POST':

        # This safely applies submitted changes while ensuring only allowed fields are modified.
        form = AuthorForm(request.POST, instance=author)

        if form.is_valid():

            # Saves updated profile data without affecting permanent identity.
            form.save()

            # Redirect prevents duplicate submissions & confirms update success.
            return redirect('author_profile', id=author.id)

    else:

        # Pre-populates form with current author data so user can edit existing values.
        form = AuthorForm(instance=author)

    return render(request, 'authors/edit_profile.html', {
        'form': form,
        'author': author,
    })

@login_required
def manage_profile(request, id):
    """
    Provides a browser-based profile management interface.

    Authors must be able to manage their identity using normal web pages, not backend admin tools or APIs.

    This view serves as the central hub where authors can:
    - View their identity info
    - Navigate to edit their profile
    - Manage their presence on the node
    """
    author = get_object_or_404(Author, id=id)

    # Ensure the logged-in user matches the author
    if request.user != author.user:
        return HttpResponseForbidden("You cannot manage another author's profile.")

    return render(request, 'authors/manage_profile.html', {
        'author': author
    })

def signup(request):
    """
    Provides browser-based signup inteface.
    """
    if request.method == 'POST':
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            author = Author.objects.create(displayName = user.username, user = user, host=f"http://{request.get_host()}/api/") # uses username as default displayName
            Inbox.objects.create(author=author) 
            login(request, user)
            return redirect('home')
        else:
            return render(request, 'registration/signup.html', {'form': form})
    elif request.method == 'GET':
        form = UserCreationForm()
        return render(request, 'registration/signup.html', {'form': form})

def home(request):
    """
    Displays the stream with newest posts first.
    Posts are populated based on visibility to user. Allows unauthenticated users to view public posts.
    The stream is the primary content consumption interface in a social network.
    Authors expect to see the most recent content first so they can stay up-to-date.

    This view aggregates posts visible to the logged-in author and sorts them newest-first using created_at descending order.

    Key responsibilities:
    - Prevent deleted posts from appearing (data integrity)
    - Enforce visibility rules (security and privacy)
    - Sort newest-first
    - Render posts in browser-accessible format (not API)
    """
    
    # check if user is authenticated and if the user has an author (admin superusers created with cmd do not have author objects)
    if request.user.is_authenticated and hasattr(request.user, "author"):
        # select public posts and posts that arrived in inbox
        # filter(is_deleted=False): deleted posts must never appear in the stream unless explicitly requested by admins, to preserve expected social network behavior & prevent showing "ghost" posts
        # order_by('-created_at'): minus sign sorts descending, ensuring newest posts appear 1st  
        current_author = request.user.author
        
        posts  = (Post.objects.filter(is_deleted=False).filter(visibility=Post.Visibility.PUBLIC).exclude(author_id__exact=current_author.id) | current_author.inbox.posts.all()).distinct().order_by('-created_at')
    else:
        # select public posts that aren't deleted and order them by descending created_at
        posts = Post.objects.filter(is_deleted=False).filter(visibility=Post.Visibility.PUBLIC).order_by('-created_at')

    # Markdown rendering: posts stored as CommonMark must be converted to HTML before display, otherwise users would see raw markdown syntax instead of formatted content
    md = MarkdownIt('commonmark', {'breaks': True, 'html': True})

    for p in posts:
        if p.type == Post.Type.COMMONMARK:
            p.content = md.render(p.content)

    # separate template because the stream is conceptually different from viewing posts of 1 author; it aggregates posts from multiple authors & represents a timeline
    return render(request, 'home.html', {
        'posts': posts,
        'user': request.user
    })

@login_required
def friend_requests(request):
    user_author = request.user.author 
    if request.method == "GET":
        return render(request, 'requests.html', {"friend_requests": user_author.inbox.incoming_follow_requests.all()})
    elif request.method == "POST":
        request_author = Author.objects.get(id=request.POST["id"])


        if request.POST["action"] == "accept":
            if request_author in user_author.following.all():
                user_author.following.remove(request_author)
                user_author.friends.add(request_author)

                # Add friend's unlisted and friends posts to inbox if not already present
                friend_posts = user_author.posts.filter(is_deleted=False, visibility=Post.Visibility.FRIENDS)
                posts = friend_posts.union(user_author.posts.filter(is_deleted=False, visibility=Post.Visibility.UNLISTED))

                for post in posts:
                    if post not in request_author.inbox.posts.all():
                        request_author.inbox.posts.add(post)

                # Since the users are both friends now, existing posts must also be sent to user's inbox
                friend_posts = request_author.posts.filter(is_deleted=False, visibility=Post.Visibility.FRIENDS)
                posts = friend_posts.union(request_author.posts.filter(is_deleted=False, visibility=Post.Visibility.UNLISTED))

                for post in posts:
                    if post not in user_author.inbox.posts.all():
                        user_author.inbox.posts.add(post)

            else:   # request author becomes a follower and can view unlisted posts
                user_author.followers.add(request_author)

                # Add their unlisted posts to request_author inbox if not already present
                unlisted_posts = user_author.posts.filter(is_deleted=False, visibility=Post.Visibility.UNLISTED)
                
                for post in unlisted_posts:
                    if post not in request_author.inbox.posts.all():
                        request_author.inbox.posts.add(post)


        user_author.inbox.incoming_follow_requests.remove(request_author)
        user_author.save()
        return render(request, 'requests.html', {"friend_requests": user_author.inbox.incoming_follow_requests.all()})
    
@login_required
@require_http_methods(["POST"])
def follow(request, id):
    if request.method == "POST":
        actor = request.user.author
        recipient = get_object_or_404(Author, id=id)
        recipient.inbox.incoming_follow_requests.add(actor)
        # actor.following.add(recipient)
        # actor.save()

        recipient.save()
        return redirect('author_profile', id=recipient.id)


# Views for posts
@login_required
def create_post(request, id):
    """
    Allows authors to create posts. Must include the title and content. Add set visibility options
    """
    author = get_object_or_404(Author, id=id)

    # Ensure the logged-in user matches the author
    if request.user != author.user:
        return HttpResponseForbidden("You cannot create a post for another author.")

    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        type = request.POST.get('type')
        if type == Post.Type.TEXT:
            content = request.POST.get('content', '').strip()
            content_type = "text/plain"
        elif type == Post.Type.COMMONMARK:
            content = request.POST.get('content', '').strip()
            content_type = "text/markdown"
        else:
            # https://stackoverflow.com/questions/18747730/storing-images-in-db-using-django-models
            # https://www.geeksforgeeks.org/python/python-convert-image-to-string-and-vice-versa/
            # https://tutorialreference.com/python/examples/faq/python-how-to-convert-image-to-base64-string-and-viceversa 
            content_type = request.FILES['img'].content_type
            content = base64.b64encode(request.FILES['img'].read()).decode('utf-8')
            
        visibility = request.POST.get('visibility')

        # basic validation
        if title and content:
            post = Post.objects.create(author=author, title=title, type=type, content=content, content_type=content_type, visibility=visibility)
            # send to inbox
            if visibility == Post.Visibility.UNLISTED:
                for follower in author.followers.all() | author.friends.all():
                    follower.inbox.posts.add(post)
            if visibility == Post.Visibility.FRIENDS:
                for friend in author.friends.all():
                    friend.inbox.posts.add(post)

            return redirect('post_list', id=author.id)
        
    return render(request, 'posts/create_post.html', {'author': author, 'visibility_choices': Post.Visibility.choices, 'type_choices': Post.Type.choices})


# We will likely need a section of this to be authenticated for logins. As a team, we should decide if this is a public page of posts and if it is, create a sep page for friends only, all, etc. Can filter posts by visibility.
@require_http_methods(["GET"])
def post_list(request, id): 
    """
    Allows an author to view a list of their non-deleted posts.
    """
    author = get_object_or_404(Author, id=id)
    if request.user == author.user:
        posts = Post.objects.filter(author=author, is_deleted=False).order_by('-created_at')
    else:
        posts = Post.objects.filter(author=author, is_deleted=False, visibility=Post.Visibility.PUBLIC).order_by('-created_at') # Add selection for folower when implemented
    md = MarkdownIt('commonmark', {'breaks':True,'html':True})
    for p in posts:
        if p.type == Post.Type.COMMONMARK:
            p.content = md.render(p.content)
    return render(request, 'posts/post_list.html', {'author': author, 'posts': posts})

@require_http_methods(["GET"])
def post_file(request, id, post_id):
    # TODO: will need to be rewritten to use api
    post = get_object_or_404(Post, id=post_id)
    if post.type == Post.Type.IMAGE:
        img = base64.b64decode(post.content.encode('utf-8'))
        return HttpResponse(img, content_type=post.content_type)
    else:
        return HttpResponseNotFound("This post doesn't have an image file")

@login_required
def edit_post(request, id, post_id):
    """
    Allows the author to edit their post. Authenticates the correct user has logged in.
    Author can change visibility when editing.
    """
    author = get_object_or_404(Author, id=id)
    post = get_object_or_404(Post, id=post_id, author=author)

    # Ensure logged-in user matches author
    if request.user != author.user:
        return HttpResponseForbidden("You cannot edit a post for another author.")

    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        content = request.POST.get('content', '').strip()
        new_visibility = request.POST.get('visibility', post.visibility)

        if title and content:
            old_visibility = post.visibility
            post.title = title
            post.content = content
            post.visibility = new_visibility
            post.save()

            # Remove from inboxes if visibility is restricted
            if old_visibility != new_visibility:
                # Remove from all inboxes first
                for user in Author.objects.all():
                    if post in user.inbox.posts.all():
                        user.inbox.posts.remove(post)

            # Add to inboxes based on new visibility
            if new_visibility == Post.Visibility.UNLISTED:
                for follower in author.followers.all() | author.friends.all():
                    follower.inbox.posts.add(post)
            elif new_visibility == Post.Visibility.FRIENDS:
                for friend in author.friends.all():
                    friend.inbox.posts.add(post)

            return redirect('post_list', id=author.id)

    return render(request, 'posts/edit_post.html', {'author': author, 'post': post, 'visibility_choices': Post.Visibility.choices})


@login_required
def delete_post(request, id, post_id):
    """
    Allows the author to delete their post. Authenticates login.
    """
    author = get_object_or_404(Author, id=id)
    post = get_object_or_404(Post, id=post_id, author=author)

    # Ensure logged-in user matches author
    if request.user != author.user:
        return HttpResponseForbidden("You cannot delete a post for another author.")

    if request.method == 'POST':
        post.is_deleted = True      # maintains the deleted entry in the database, but no longer shown on posts list
        post.save()

        # Remove from all inboxes
        for user in Author.objects.all():
            if post in user.inbox.posts.all():
                user.inbox.posts.remove(post)
            
        return redirect('post_list', id=author.id)

    return render(request, 'posts/delete_post.html', {'author': author, 'post': post})

def post_detail(request, id, post_id):
    """
    Displays a single post's detail page based on its visibility settings.
    """
    author = get_object_or_404(Author, id=id)
    post = get_object_or_404(Post, id=post_id, author=author)

    # deleted posts are only visible to node admins (is_admin)
    if post.is_deleted:
        if not (request.user.is_authenticated and request.user.is_admin):
            raise Http404("Post not found.")
        return render(request, 'posts/post_detail.html', {'author': author, 'post': post})
    
    if request.user.is_authenticated:
        try:
            if request.user.author == author:
                return render(request, 'posts/post_detail.html', {'author': author, 'post': post})
        except Author.DoesNotExist:
            pass
            
    if post.visibility == Post.Visibility.PUBLIC:
        return render(request, 'posts/post_detail.html', {'author': author, 'post': post})
    
    # no login required to access the unlisted link
    if post.visibility == Post.Visibility.UNLISTED:
        return render(request, 'posts/post_detail.html', {'author': author, 'post': post})
    
    # user must be a friend to access FRIENDS posts
    if post.visibility == Post.Visibility.FRIENDS:
        if request.user.is_authenticated and request.user.author in author.friends.all():
            return render(request, 'posts/post_detail.html', {'author': author, 'post': post})
        raise Http404("Post not found. Not a friend of this user.")
    
    raise Http404("Post not found.")



# API views
@extend_schema(
    summary="Retrieve a single author's public profile",
    description="""**When to use**: When you need to look up an author's details (name, GitHub, profile image, host, permanent URL) using their unique UUID.  
    **Why use it**: Provides stable, federated identity info for other nodes/authors.  
    **How to use**: Send GET request to `/api/authors/<uuid>/`. No authentication required for public data.  
    **Why not use UI**: This is the machine-readable/API version; use browser profile page for human viewing.""",
    parameters=[
        OpenApiParameter(
            name="id",
            type=str,
            location=OpenApiParameter.PATH,
            description="The UUID of the author (permanent identifier)",
            required=True,
            examples=[
                OpenApiExample(
                    name="Valid UUID example",
                    value="c7d84ea2-27bb-44ba-8e9c-07bc149a88ee"
                )
            ]
        )
    ],
    responses={
        200: OpenApiResponse(
            response=AuthorSerializer,
            description="Author profile details",
            examples=[
                OpenApiExample(
                    name="Successful response",
                    value={
                        "type": "author",
                        "id": "c7d84ea2-27bb-44ba-8e9c-07bc149a88ee",
                        "displayName": "Cristy",
                        "github": "https://github.com/PinguinoF78",
                        "profileImage": "https://picsum.photos/200",
                        "host": "http://127.0.0.1:8000/",
                        "url": "http://127.0.0.1:8000/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee"
                    }
                ),
                OpenApiExample(
                    name="Minimal author (no GitHub/image)",
                    value={
                        "type": "author",
                        "id": "550e8400-e29b-41d4-a716-446655440000",
                        "displayName": "NewUser",
                        "github": "",
                        "profileImage": "",
                        "host": "http://127.0.0.1:8000/",
                        "url": "http://127.0.0.1:8000/authors/550e8400-e29b-41d4-a716-446655440000"
                    }
                )
            ]
        ),
        404: OpenApiResponse(description="Author not found")
    },
    # Add curl example as request
    examples=[
        OpenApiExample(
            name="Curl request example",
            value="curl http://127.0.0.1:8000/api/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee/",
            request_only=True
        )
    ]
)

# @require_http_methods(["GET"])
@api_view(["GET"])
def api_author_profile(request, id):
    """
    Gets one author by ID and returns their info as JSON.
    GET /authors/{id}/
    """
    author = get_object_or_404(Author, id=id)

    serializer = AuthorSerializer(author)

    return Response(serializer.data) # return DRF response

@extend_schema(
    summary="Create a new post for an author",
    description="""**When to use**: When an author wants to publish content (text, markdown, image) via API.  
    **Why use it**: This is the standard, federated way to create posts.  
    **How to use**: POST to `/api/authors/<uuid>/posts/` with form data (title, content, type, visibility).  
    **Why not use UI**: This is for programmatic/post-from-other-nodes use.""",
    request=PostCreateSerializer,
    responses={
        201: OpenApiResponse(
            response=PostCreateSerializer,
            description="Post created successfully",
            examples=[
                OpenApiExample(
                    name="Text post",
                    value={
                        "title": "Hello World",
                        "content": "This is my first post!",
                        "type": "TEXT",
                        "visibility": "PUBLIC"
                    }
                ),
                OpenApiExample(
                    name="Image post (base64)",
                    value={
                        "title": "My Photo",
                        "content": "base64stringhere...",
                        "type": "IMAGE",
                        "visibility": "FRIENDS"
                    }
                )
            ]
        ),
        400: OpenApiResponse(description="Missing or invalid fields")
    },
    examples=[
        OpenApiExample(
            name="Curl create text post",
            value='curl -X POST http://127.0.0.1:8000/api/authors/<uuid>/posts/ -F "title=Hello" -F "content=World" -F "type=TEXT" -F "visibility=PUBLIC"',
            request_only=True
        )
    ]
)

@api_view(['POST'])
def api_create_post(request, id):
    """
    Creates a new post for a given author via API.
    POST /authors/{id}/posts/

    To test this, using curl in terminal (after commenting out login required):
        curl -X POST http://127.0.0.1:8000/api/authors/{uuid}/posts/ 
        -F "title=..." 
        -F "content=..." 
        -F "visibility=PUBLIC" 
        -F "type=TEXT"

    Handles form/url-encoded content types for now
    TODO: add json handling (application/json Content Type), create tests
    """
    author = get_object_or_404(Author, id=id)

    serializer = PostCreateSerializer(data=request.POST)
    if not serializer.is_valid():
        return Response(serializer.errors, status=400)

    post = serializer.save(author=author)  # auto-saves with author
    return Response(PostCreateSerializer(post).data, status=201)

# @require_http_methods(["POST"])
# @api_view(["POST"])
# # @login_required
# def api_create_post(request, id):
#     """
#     Creates a new post for a given author via API.
#     POST /authors/{id}/posts/

#     To test this, using curl in terminal (after commenting out login required):
#         curl -X POST http://127.0.0.1:8000/api/authors/{uuid}/posts/ 
#         -F "title=..." 
#         -F "content=..." 
#         -F "visibility=PUBLIC" 
#         -F "type=TEXT"

#     Handles form/url-encoded content types for now
#     TODO: add json handling (application/json Content Type), create tests
#     """
#     author = get_object_or_404(Author, id=id)

#     # if request.user != author.user:
#     #     return HttpResponseForbidden("You cannot create posts for another author.")

#     # request.POST only handles form encoded data, not JSON
#     title = request.POST.get('title', '').strip()
#     content = request.POST.get('content', '').strip()
#     visibility = request.POST.get('visibility', Post.Visibility.PUBLIC)
#     type = request.POST.get('type', Post.Type.TEXT)

#     if not title or not content:
#         # return JsonResponse({"error": "Missing fields"}, status=400)
#         return Response({"error": "Missing fields"}, status=400)


#     post = Post.objects.create(
#         author=author,
#         title=title,
#         content=content,
#         visibility=visibility,
#         type=type,
#         img_content_type="text/plain"
#     )

#     # return JsonResponse({
#     #     "message": "Post created",
#     #     "id": str(post.id)
#     # }, status=201)

#     # Return serialized data instead of manual dict
#     serializer = PostCreateSerializer(post)
#     return Response(serializer.data, status=201)

@extend_schema(
    summary="Update an existing post",
    description="""**When to use**: When the author wants to revise the title, content, or visibility of one of their existing posts (e.g., fix a typo, update formatting, or change who can see it).  
    **Why use it**: This is the standard, federated API way to edit content without deleting and recreating the post.  
    **How to use**: Send a PUT request to `/api/authors/<author_uuid>/posts/<post_uuid>/` with the fields you want to update (partial updates are allowed — send only what changed).  
    **Why not use UI**: This endpoint is for programmatic edits (e.g., from scripts, other nodes, or external tools); use the browser edit form for interactive editing.  
    **Note**: Only the post author can edit (ownership enforced). Visibility changes may affect inbox distribution.""",
    request=PostCreateSerializer,
    responses={
        200: OpenApiResponse(
            response=PostCreateSerializer,
            description="Post updated successfully",
            examples=[
                OpenApiExample(
                    name="Update title and visibility",
                    value={
                        "title": "Revised: My Thoughts on Distributed Systems",
                        "content": "Updated content with better explanation...",
                        "visibility": "UNLISTED"
                    }
                ),
                OpenApiExample(
                    name="Minimal update (only visibility)",
                    value={
                        "visibility": "FRIENDS"
                    }
                )
            ]
        ),
        400: OpenApiResponse(description="Invalid or missing fields"),
        403: OpenApiResponse(description="Not authorized (not the post owner)"),
        404: OpenApiResponse(description="Post or author not found")
    },
    examples=[
        OpenApiExample(
            name="Curl example - update title",
            value='curl -X PUT http://127.0.0.1:8000/api/authors/<author_uuid>/posts/<post_uuid>/ '
                  '-F "title=New Title" '
                  '-F "visibility=UNLISTED"',
            request_only=True
        ),
        OpenApiExample(
            name="Curl example - partial visibility change",
            value='curl -X PUT http://127.0.0.1:8000/api/authors/<author_uuid>/posts/<post_uuid>/ '
                  '-F "visibility=FRIENDS"',
            request_only=True
        )
    ]
)

# @require_http_methods(["PUT"])
@api_view(["PUT"])
@login_required
def api_edit_post(request, id, post_id):
    """
    Edits an existing post for a given author via API.
    PUT /authors/{id}/posts/{post_id}/
    """
    author = get_object_or_404(Author, id=id)
    post = get_object_or_404(Post, id=post_id, author=author)

    # Update fields from request.POST (or request.data for JSON later)
    post.title = request.POST.get('title', post.title).strip()
    post.content = request.POST.get('content', post.content).strip()
    post.visibility = request.POST.get('visibility', post.visibility)

    post.save()

    serializer = PostCreateSerializer(post, data=request.POST, partial=True)
    if serializer.is_valid():
        serializer.save()
        return Response(serializer.data)
    return Response(serializer.errors, status=400)


@csrf_exempt    # https://stackoverflow.com/questions/51710145/what-is-csrf-exempt-in-django
@extend_schema(
    summary="Delete a post (soft delete)",
    description="""**When to use**: When the author wants to remove a post from public/friend/unlisted view while keeping it in the database for admins.  
    **Why use it**: Standard soft-delete pattern in social APIs (preserves history).  
    **How to use**: Send DELETE to `/api/authors/<author_uuid>/posts/<post_id>/delete/`.  
    **Why not use UI**: This is for programmatic deletion (scripts, federation); use browser delete form for interactive use.""",
    responses={
        204: OpenApiResponse(description="Post successfully soft-deleted"),
        404: OpenApiResponse(description="Post or author not found"),
        403: OpenApiResponse(description="Not authorized (not the owner)")
    },
    examples=[
        OpenApiExample(
            name="Curl delete post",
            value="curl -X DELETE http://127.0.0.1:8000/api/authors/<uuid>/posts/<post_id>/delete/",
            request_only=True
        )
    ]
)


# @require_http_methods(["DELETE"])
@api_view(["DELETE"])
# @login_required
def api_delete_post(request, id, post_id):
    """
    Deletes an existing post for a given author via API
    DELETE /authors/{id}/posts/{post_id}/

    curl -X DELETE http://127.0.0.1:8000/authors/{uuid}/posts/{post_id}/
    -b session_id=...

    TODO: create tests
    """
    author = get_object_or_404(Author, id=id)
    post = get_object_or_404(Post, id=post_id, author=author)

    # if request.user != author.user:
    #     return HttpResponseForbidden("You cannot delete this post.")
    
    # if post.is_deleted:
    #     return JsonResponse(
    #         {"error": "Cannot update a deleted post"},
    #         status=404
    #     )
    
    if post.is_deleted:
        return Response(
            {"error": "Cannot update a deleted post"},
            status=404
        )

    post.is_deleted = True
    post.save()

    # return JsonResponse({"message": "Post deleted"})
    return Response(status=204)

@login_required
def stream(request):
    """
    Displays the authenticated author's stream with newest posts first.
    The stream is the primary content consumption interface in a social network.
    Authors expect to see the most recent content first so they can stay up-to-date.

    This view aggregates posts visible to the logged-in author and sorts them newest-first using created_at descending order.

    Key responsibilities:
    - Prevent deleted posts from appearing (data integrity)
    - Enforce visibility rules (security and privacy)
    - Sort newest-first
    - Render posts in browser-accessible format (not API)
    """

    # Logged-in user is guaranteed to exist because of @login_required; used to determine what content they are allowed to see
    current_author = request.user.author

    # filter(is_deleted=False): deleted posts must never appear in the stream unless explicitly requested by admins, to preserve expected social network behavior & prevent showing "ghost" posts
    # order_by('-created_at'): minus sign sorts descending, ensuring newest posts appear 1st
    posts = Post.objects.filter(
        is_deleted=False
    ).filter(
        visibility=Post.Visibility.PUBLIC
    ).order_by('-created_at')

    # Markdown rendering: posts stored as CommonMark must be converted to HTML before display, otherwise users would see raw markdown syntax instead of formatted content
    md = MarkdownIt('commonmark', {'breaks': True, 'html': True})

    for p in posts:
        if p.type == Post.Type.COMMONMARK:
            p.content = md.render(p.content)

    # separate template because the stream is conceptually different from viewing posts of 1 author; it aggregates posts from multiple authors & represents a timeline
    return render(request, 'streams/stream.html', {
        'posts': posts,
        'current_author': current_author
    })

@extend_schema(
    summary="Get a list authors that the selected author is following",
    description="""**When to use**: When the author wants a list of authors they are following.  
    **Why use it**: Allows the use of third-party ui while communicating with our server.
    **How to use**: Send GET \"/api/authors/<id>/following/<url_encoded_fqid>/\"."""
    ,
    responses={
        200: OpenApiResponse(description="Operation successfull", examples=[
                OpenApiExample(
                    name="list of following",
                    value={"type": "following", 
                           "following": [{"type":"author",
                                          "id": "http://darkorchid/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb",
                                          "host": "http://darkorchid/api/",
                                          "displayName": "Amy",
                                          "github": "http://github.com/amy",
                                          "profileImage": "http://darkorchid/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/entries/1a083be8-e6ca-458e-a0b0-3abf5e012aec/image",
                                          "web": "http://darkorchid/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb"},
                                         {"type":"author",
                                          "id": "http://darkorchid/api/authors/3a083be8-e6ca-458e-a0b0-3abf5e012aef",
                                          "host": "http://darkorchid/api/",
                                          "displayName": "Jane",
                                          "github": "http://github.com/jane",
                                          "profileImage": "http://darkorchid/api/authors/3a083be8-e6ca-458e-a0b0-3abf5e012aef/entries/5a083be8-e6ca-458e-a0b0-3abf5e012aee/image",
                                          "web": "http://darkorchid/authors/3a083be8-e6ca-458e-a0b0-3abf5e012aef"}
                                        ]})]),
        403: OpenApiResponse(description="You are not authorized"),
        404: OpenApiResponse(description="Author does not exist")
    },
    examples=[
        OpenApiExample(
            name="get a list of following",
            value="curl -u \"username:password\" -X GET http://127.0.0.1:8000/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/following/",
            request_only=True
        )
    ]
)
@api_view(["GET"])
@authentication_classes([SessionAuthentication, BasicAuthentication])
@permission_classes([IsAuthenticated])
def api_following_list(request, id):
    """
    GET a list of authors that the selected author is following
    """
    author = get_object_or_404(Author, id=id)
    if not (hasattr(request.user, "author") and request.user.author==author):
        return JsonResponse({"error": "not authorized"}, status=403)
    
    following_list = author.following.all() | author.friends.all()
    data = []
    for following in following_list:
        data.append({"type":"author",
                     "id":following.api_url,
                     "host": following.host,
                     "displayName":following.displayName,
                     "github": following.github,
                     "profileImage": following.profileImage,
                     "web": following.url})
        
    return JsonResponse(data={"type": "following", "following": data}, status=200)

@extend_schema(
    summary="Get a list of the selected author's followers",
    description="""**When to use**: When the author wants a list of followers.  
    **Why use it**: Allows the use of third-party ui while communicating with our server.
    **How to use**: Send GET \"/api/authors/<id>/followers/<url_encoded_fqid>/\"."""
    ,
    responses={
        200: OpenApiResponse(description="Operation successfull", examples=[
                OpenApiExample(
                    name="list of followers",
                    value={"type": "followers", 
                           "followers": [{"type":"author",
                                          "id": "http://darkorchid/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb",
                                          "host": "http://darkorchid/api/",
                                          "displayName": "Amy",
                                          "github": "http://github.com/amy",
                                          "profileImage": "http://darkorchid/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/entries/1a083be8-e6ca-458e-a0b0-3abf5e012aec/image",
                                          "web": "http://darkorchid/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb"},
                                         {"type":"author",
                                          "id": "http://darkorchid/api/authors/3a083be8-e6ca-458e-a0b0-3abf5e012aef",
                                          "host": "http://darkorchid/api/",
                                          "displayName": "Jane",
                                          "github": "http://github.com/jane",
                                          "profileImage": "http://darkorchid/api/authors/3a083be8-e6ca-458e-a0b0-3abf5e012aef/entries/5a083be8-e6ca-458e-a0b0-3abf5e012aee/image",
                                          "web": "http://darkorchid/authors/3a083be8-e6ca-458e-a0b0-3abf5e012aef"}
                                        ]})]),
        403: OpenApiResponse(description="You are not authorized"),
        404: OpenApiResponse(description="Author does not exist")
    },
    examples=[
        OpenApiExample(
            name="get a list of followers",
            value="curl -u \"username:password\" -X GET http://127.0.0.1:8000/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/followers/",
            request_only=True
        )
    ]
)
@api_view(["GET"])
@authentication_classes([SessionAuthentication, BasicAuthentication])
@permission_classes([IsAuthenticated])
def api_followers_list(request, id):
    """
    GET a list of the selected author's followers
    """
    author = get_object_or_404(Author, id=id)
    if not (hasattr(request.user, "author") and request.user.author==author):
        return JsonResponse({"error": "not authorized"}, status=403)
    
    followers_list = author.followers.all() | author.friends.all()
    data = []
    for followers in followers_list:
        data.append({"type":"author",
                     "id":followers.api_url,
                     "host": followers.host,
                     "displayName":followers.displayName,
                     "github": followers.github,
                     "profileImage": followers.profileImage,
                     "web": followers.url})
        
    return JsonResponse(data={"type": "followers", "followers": data}, status=200)

@extend_schema(
    summary="Check, add or delete an author in following",
    description="""**When to use**: When the author wants check, follow (send request), or unfollow another author.  
    **Why use it**: Allows the use of third-party ui while communicating with our server.
    **How to use**: Send GET, PUT, or DELETE to \"/api/authors/<id>/following/<url_encoded_fqid>/\"."""
    ,
    responses={
        200: OpenApiResponse(description="Operation successfull", examples=OpenApiExample(
                        name="GET specific author in following",
                        value={"type":"author",
                               "id": "http://darkorchid/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb",
                               "host": "http://darkorchid/api/",
                               "displayName": "Amy",
                               "github": "http://github.com/amy",
                               "profileImage": "http://darkorchid/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/entries/1a083be8-e6ca-458e-a0b0-3abf5e012aec/image",
                               "web": "http://darkorchid/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb"})),
        400: OpenApiResponse(description="Error with the urlencode fqid"),
        403: OpenApiResponse(description="You are not authorized"),
        404: OpenApiResponse(description="Operation not successfull")
    },
    examples=[
        OpenApiExample(
            name="check if following fqid author",
            value="curl -u \"username:password\" -X GET http://127.0.0.1:8000/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/following/http%3A%2F%2F127.0.0.1%3A8000%2Fapi%2Fauthors%2Ff3e32f7d-2411-47ce-ae4b-3db74103a599%2F",
            request_only=True
        ),
        OpenApiExample(
            name="send a friend request to fqid author",
            value="curl -u \"username:password\" -X PUT http://127.0.0.1:8000/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/following/http%3A%2F%2F127.0.0.1%3A8000%2Fapi%2Fauthors%2Ff3e32f7d-2411-47ce-ae4b-3db74103a599%2F",
            request_only=True
        ),
        OpenApiExample(
            name="unfollow fqid author",
            value="curl -u \"username:password\" -X DELETE http://127.0.0.1:8000/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/following/http%3A%2F%2F127.0.0.1%3A8000%2Fapi%2Fauthors%2Ff3e32f7d-2411-47ce-ae4b-3db74103a599%2F",
            request_only=True
        )
    ]
)
@api_view(["GET", "PUT", "DELETE"])
@authentication_classes([SessionAuthentication, BasicAuthentication])
@permission_classes([IsAuthenticated])
def api_following(request, id, fqid):
    """
    GET    /api/authors/{id}/following/{url_encoded_fqid} - check if following fqid author
    PUT    /api/authors/{id}/following/{url_encoded_fqid} - send a friend request to fqid author
    DELETE /api/authors/{id}/following/{url_encoded_fqid} - unfollow fqid author
    """
    author = get_object_or_404(Author, id=id)
    if not (hasattr(request.user, "author") and request.user.author==author):
        return JsonResponse({"error": "not authorized"}, status=403)
    
    api_url = urllib.parse.unquote_plus(fqid)

    if request.method == "GET":
        try:
            author_to_check = (author.following.all() | author.friends.all()).get(api_url=api_url)
            return JsonResponse({"type":"author",
                     "id":author_to_check.api_url,
                     "host": author_to_check.host,
                     "displayName":author_to_check.displayName,
                     "github": author_to_check.github,
                     "profileImage": author_to_check.profileImage,
                     "web": author_to_check.url}, status=200)
        except:
            return JsonResponse({"error": "not following fqid author"}, status=404)

    elif request.method == "PUT":
        author_to_add = Author.objects.get(api_url = api_url)
        if urllib.parse.urlparse(api_url).netloc != request.get_host():
            # remote
            data = {"type":"follow", 
                    "actor": {"type":"author",
                              "id":author.api_url,
                              "host": author.host,
                              "displayName":author.displayName,
                              "github": author.github,
                              "profileImage": author.profileImage,
                              "web": author.url},
                    "object": {"type":"author",
                               "id":author_to_add.api_url,
                               "host": author_to_add.host,
                               "displayName":author_to_add.displayName,
                               "github": author_to_add.github,
                               "profileImage": author_to_add.profileImage,
                               "web": author_to_add.url},
                    }
            response = requests.post(f"{author_to_add.api_url}/inbox", data=data, auth=("username", "password")) # TODO change to remote node credential when implemented
            if response.status_code!=200:
                return Response({"error": "Problem with foreign node of fqid author)"}, status=400) 
        else:
            # local
            author_to_add.inbox.incoming_follow_requests.add(author)
        return JsonResponse({"message": "sent follow request to fqid"}, status=200)

    elif request.method == "DELETE":
        try:
            author_to_delete = Author.objects.get(api_url=api_url)
            if author_to_delete.inbox.incoming_follow_requests.filter(api_url=author.api_url).exists():
                author_to_delete.inbox.incoming_follow_requests.remove(author)
            elif author.friends.filter(api_url=api_url).exists():
                author.friends.remove(author_to_delete)
                author.followers.add(author_to_delete)
            elif author.following.filter(api_url=api_url).exists():
                author.following.remove(author_to_delete)
            else:
                return JsonResponse({"error": "not following fqid author"}, status=404)
            return JsonResponse({"message": "fqid author is unfollowed or request revoked"}, status=200)
        except:
            return JsonResponse({"error": "ERROR not following fqid author"}, status=404)

@extend_schema(
    summary="Check, add or delete an author in followers",
    description="""**When to use**: When the author wants check if another author is a follower, accept follow request, or deny request/remove another author from followers.  
    **Why use it**: Allows the use of third-party ui while communicating with our server.
    **How to use**: Send GET, PUT, or DELETE to \"/api/authors/<id>/followers/<url_encoded_fqid>/\"."""
    ,
    responses={
        200: OpenApiResponse(description="Operation successfull", examples=OpenApiExample(
                        name="GET specific author in followers",
                        value={"type":"author",
                               "id": "http://darkorchid/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb",
                               "host": "http://darkorchid/api/",
                               "displayName": "Amy",
                               "github": "http://github.com/amy",
                               "profileImage": "http://darkorchid/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/entries/1a083be8-e6ca-458e-a0b0-3abf5e012aec/image",
                               "web": "http://darkorchid/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb"})),
        400: OpenApiResponse(description="Error with the urlencode fqid"),
        403: OpenApiResponse(description="You are not authorized"),
        404: OpenApiResponse(description="Operation not successfull")
    },
    examples=[
        OpenApiExample(
            name="check if fqid author is a follower",
            value="curl -u \"username:password\" -X GET http://127.0.0.1:8000/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/following/http%3A%2F%2F127.0.0.1%3A8000%2Fapi%2Fauthors%2Ff3e32f7d-2411-47ce-ae4b-3db74103a599%2F",
            request_only=True
        ),
        OpenApiExample(
            name="decline fqid author's friend request",
            value="curl -u \"username:password\" -X PUT http://127.0.0.1:8000/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/following/http%3A%2F%2F127.0.0.1%3A8000%2Fapi%2Fauthors%2Ff3e32f7d-2411-47ce-ae4b-3db74103a599%2F",
            request_only=True
        ),
        OpenApiExample(
            name="remove fqid author from followers",
            value="curl -u \"username:password\" -X DELETE http://127.0.0.1:8000/api/authors/0a083be8-e6ca-458e-a0b0-3abf5e012aeb/following/http%3A%2F%2F127.0.0.1%3A8000%2Fapi%2Fauthors%2Ff3e32f7d-2411-47ce-ae4b-3db74103a599%2F",
            request_only=True
        )
    ]
)
@api_view(["GET", "PUT", "DELETE"])
@authentication_classes([SessionAuthentication, BasicAuthentication])
@permission_classes([IsAuthenticated])
def api_followers(request, id, fqid):
    """
    GET    /api/authors/{id}/followers/{fqid} - check if fqid author is a follower
    PUT    /api/authors/{id}/followers/{fqid} - accept a follow request and add to followers
    DELETE /api/authors/{id}/followers/{fqid} - decline follow request or remove an author from followers
    """
    author = get_object_or_404(Author, id=id)
    if not (hasattr(request.user, "author") and request.user.author==author):
        return JsonResponse({"error": "not authorized"}, status=403)

    api_url = urllib.parse.unquote_plus(fqid)

    if request.method == "GET":
        try:
            author_to_check = (author.followers.all() | author.friends.all()).get(api_url=api_url)
            return JsonResponse({"type":"author",
                     "id":author_to_check.api_url,
                     "host": author_to_check.host,
                     "displayName":author_to_check.displayName,
                     "github": author_to_check.github,
                     "profileImage": author_to_check.profileImage,
                     "web": author_to_check.url}, status=200)
        except:
            return JsonResponse({"error": "not in followers"}, status=404)

    elif request.method == "PUT":
        if author.inbox.incoming_follow_request.filter(api_url=api_url).exists():
            author_to_add = Author.objects.get(api_url=api_url)
            author.inbox.incoming_follow_request.remove(author_to_add)
            if author.following.filter(api_url=api_url).exists():
                author.following.remove(author_to_add)
                author.friends.add(author_to_add)
            else:
                author.followers.add(author_to_add)
            return JsonResponse({"message": "accepted fqid author's request"}, status=200)
        else:
            return JsonResponse({"error": "fqid author has not requested to follow"}, status=404)

    elif request.method == "DELETE":
        try:
            author_to_delete = Author.objects.get(api_url=api_url)
            if author.inbox.incoming_follow_requests.filter(api_url=api_url).exists():
                author.inbox.incoming_follow_requests.remove(author_to_delete)
            elif author.friends.filter(api_url=api_url).exists():
                author.friends.remove(author_to_delete)
                author.following.add(author_to_delete)
            elif author.followers.filter(api_url=api_url).exists():
                author.followers.remove(author_to_delete)
            else:
                return JsonResponse({"error": "fqid author is not a follower and has not requested"}, status=404)
            return JsonResponse({"message": "removed fqid author form followers and/or request their request"}, status=200)
        except:
            return JsonResponse({"error": "fqid author is not a follower and has not requested"}, status=404)

@extend_schema(
    summary="Post a follow request or entry to inbox",
    description="""**When to use**: When a node wants to inform about a post or friend request.  
    **Why use it**: This is the standard, federated way to create posts.  
    **How to use**: POST to `/api/authors/<id>/inbox/` with form data following example.""",
    responses={
        200: OpenApiResponse(
            description="Follow request or entry saved successfully",
            examples=[
                OpenApiExample(
                    name="Follow request response",
                    value={"message": "Friend request added"}
                ),
                OpenApiExample(
                    name="Entry response",
                    value={"message": "Post added"}
                )
            ]
        ),
        400: OpenApiResponse(
            description="The object author does not match the inbox author",
            examples=[
                OpenApiExample(
                    name="Mismatching object author",
                    value={"error": "Wrong inbox or object"}
                ),
                OpenApiExample(
                    name="Invalid JSON",
                    value={"error": "Invalid JSON"}
                ),
            ]
        ),
        403: OpenApiResponse(description="Not authorized"),
        404: OpenApiResponse(description="Inbox's author not found")
    },
    examples=[
        OpenApiExample(
            name="Follow request body",
            value = {
                "type": "follow",      
                "actor":{
                    "type":"author",
                    "id":"http://darkorchid/api/authors/<id>",
                    "host":"http://darkorchid/api/",
                    "displayName":"Amy",
                    "web": "http://darkorchid/authors/<id>",
                    "github": "http://github.com/amy",
                    "profileImage": "http://darkorchid/api/authors/<id>/entries/<post_id>/image",
                },
                "object":{
                    "type":"author",
                    "id":"http://darkorchid/api/authors/<id>",
                    "host":"http://darkorchid/api/",
                    "displayName":"Jane",
                    "web":"http://darkorchid/authors/<id>",
                    "github": "http://github.com/jane",
                    "profileImage": "http://darkorchid/api/authors/<id>/entries/<post_id>/image"
                }
            }                
        ),
        OpenApiExample(
            name="Entry body",
            value = {
                "type":"entry",
                "title":"An entry title about things",
                "id":"http://darkorchid/api/authors/<id>/entries/<post_id>",
                "web": "http://darkorchid/authors/<id>/entries/<post_id>",
                "contentType":"text/plain",
                "content":"Lorem ipsum",
                "author":{
                    "type":"author",
                    "id":"http://darkorchid/api/authors/<id>",
                    "host":"http://darkorchid/api/",
                    "displayName":"Amy",
                    "web":"http://darkorchid/authors/<id>",
                    "github": "http://github.com/amy",
                    "profileImage": "http://darkorchid/api/authors/<id>/entries/<post_id>/image"
                },
                "published":"2025-03-09T13:07:04+00:00",
                "visibility":"PUBLIC"
            }
        )
    ]
)
@api_view(["POST"])
@authentication_classes([SessionAuthentication, BasicAuthentication])
@permission_classes([IsAuthenticated])
def api_inbox(request, id):
    """
    GET    /api/authors/<id>/inbox - send a post or a follow request
    
    """
    author = get_object_or_404(Author, id=id)
    
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    
    type = body.get("type")
    actor_json = body.get("actor")
    object_json = body.get("object")

    if type == "follow":
        if author.id!=object_json.get(id):
            return JsonResponse({"error": "Wrong inbox or object"}, status=400)
        try:
            actor, created = Author.objects.get_or_create(url=actor_json.get("web"), api_url=actor_json.get("id"))
            if created:
                actor.host = actor_json.get("host")
                actor.displayName = actor_json.get("displayName")
                actor.github = actor_json.get("github")
                actor.profileImage = actor_json.get("profileImage")
                actor.save()
            author.inbox.incoming_follow_requests.add(actor)
            return JsonResponse({"message": "Friend request added"})
        except:
            return JsonResponse({"error": "Incorrect json"}, status=400)

    if type == "entry":
        try:
            actor = Author.objects.get(url=actor_json.get("web"), api_url=actor_json.get("id"))
            post = Post.objects.get_or_create(author=actor, url=object_json.get("web"), api_url=object_json.get("id"))
            post.title = object_json.get("title")
            post.content = object_json.get("content")
            post.content_type = object_json.get("contentType")
            post.setType()
            post.save()        
            author.inbox.posts.add(post)
            return JsonResponse({"message": "Post saved"})
        except:
            return JsonResponse({"error": "Incorrect json"}, status=400)
    
    



