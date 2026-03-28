# ────────────────────────────────────────────────────────────────
# Imports
# ────────────────────────────────────────────────────────────────
from django.shortcuts import render, get_object_or_404, redirect
from .models import Author, Post, Inbox, Entry, Comment, Like, Node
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
from django.core.paginator import Paginator

import base64 # to handle images
import urllib.parse
import requests

# for api views
import json
import uuid
from django.views.decorators.http import require_http_methods       # to automatically reject (405 error) for unaccepted methods
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, authentication_classes, permission_classes, authentication_classes, permission_classes
from rest_framework.authentication import SessionAuthentication, BasicAuthentication
from rest_framework.permissions import IsAuthenticated
from drf_spectacular.utils import extend_schema, OpenApiExample, OpenApiResponse, OpenApiParameter
from .serializers import AuthorSerializer, EntrySerializer, FollowRequestSerializer
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from drf_spectacular.types import OpenApiTypes
from django.contrib import messages

from .helpers import helper_post_detail, push_post_to_remote, push_post_to_delete, push_post_to_single_author # all other functions that are not views

# ────────────────────────────────────────────────────────────────
# HTML / Browser views (non-API)
# ────────────────────────────────────────────────────────────────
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

    # Calculate relationship counts (US 06.08: node tracks and displays relationships)
    following_count = author.following.count()
    followers_count = author.followers.count()
    # friends_count = author.friends.count() if request.user.is_authenticated and hasattr(request.user, 'author') and request.user.author == author else 0
    friends_count = author.friends.count() # show the real count to other authors too instead of hiding it

    # Common context (shared between owner and non-owner views)
    context = {
        'author': author,
        'following_count': following_count,
        'followers_count': followers_count,
        'friends_count': friends_count,
        'is_user': False,  # Default: override below if needed
    }

    if request.user.is_authenticated and hasattr(request.user, "author") and request.user.author==author:
        # User's own profile (full access)
        posts = Post.objects.filter(author=author, is_deleted=False).order_by('-created_at')
        context['posts'] = posts
        context['is_user'] = True

        return render(request, 'authors/profile.html', context)
    
    else: 
    # fixed the crash for unauthenticated users by adding an additional check for authentication before trying to access 
    # request.user.author; now unauthenticated users can view the public profile page without crashing
        # Public / other user's profile
        public_posts  = (Post.objects.filter(
                                            is_deleted=False,
                                            visibility=Post.Visibility.PUBLIC,
                                            author_id__exact=author.id))
        if request.user.is_authenticated and hasattr(request.user, 'author'):
            # logged-in user viewing someone else
            inbox_posts = request.user.author.inbox.posts.filter(is_deleted=False, author_id__exact=author.id)
            posts = public_posts.union(inbox_posts).order_by('-created_at')
            authenticated = True

            if request.user.author.following.filter(id=author.id).exists() or request.user.author.friends.filter(id=author.id).exists():
                following_status = "FOLLOWING"
            elif author.inbox.incoming_follow_requests.filter(id=request.user.author.id).exists():
                following_status = "REQUESTED"
            else:
                following_status = "NOT FOLLOWING"
        else:
            # not logged in
            posts = public_posts.order_by('-created_at')
            authenticated = False
            following_status = "NOT FOLLOWING"
        
        context['posts'] = posts
        context['authenticated'] = authenticated
        context['following_status'] = following_status

        return render(request, 'authors/profile.html', context)


# def authors_list(request):
#     """
#     Displays a list of all authors hosted on THIS node.

#     This fulfills the requirement that a node must be able to host multiple authors.

#     In a distributed social network, each node acts as a server responsible for managing its own authors.
#     This view proves that our node can store, manage, and present multiple independent author identities.

#     This list also becomes the foundation for future features like:
#     - discovering authors
#     - following authors
#     - browsing profiles
#     - federation with other nodes

#     Without this, the node would only support a single user, which violates the distributed social network model.
#     """
#     # Retrieve all authors stored in THIS node's database.
#     authors = Author.objects.all()

#     return render(request, 'authors/authors_list.html', {
#         'authors': authors
#     })

def authors_list(request):
    """
    Displays a list of all authors *hosted on this node* (local authors only).
    Remote/external authors (from other nodes) are excluded from the UI list to keep the page focused on 
    users who signed up here.

    This fulfills the intent of showing "our" authors in the browser UI, while the API (/api/authors/) 
    still shows everyone for federation.
    """
    # Get the current node's base URL (e.g. http://127.0.0.1:8000 or https://our-app.herokuapp.com)
    current_host = request.scheme + "://" + request.get_host()

    # Normalize: remove any trailing /api/ or / if present, then add /api/ consistently
    # This matches exactly how get_host() in AuthorSerializer normalizes it
    normalized_current = current_host.rstrip("/").rstrip("/api").rstrip("/") + "/api/"

    # Filter authors whose host matches our normalized current host
    # iexact = case-insensitive exact match (safe for http vs https in some edge cases)
    # We use startswith + normalization to catch minor variations
    local_authors = Author.objects.filter(
        host__startswith=normalized_current
    ).order_by('displayName')

    return render(request, 'authors/authors_list.html', {
        'authors': local_authors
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
    if request.user.pk != author.user.pk:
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
    if request.user.pk != author.user.pk:
        return HttpResponseForbidden("You cannot manage another author's profile.")

    return render(request, 'authors/manage_profile.html', {
        'author': author
    })

def signup(request):
    """
    Provides browser-based signup interface.

    New users are created but marked inactive (is_active=False) until approved by admin to prevent spam/unwanted users (US 08.03).
    After approval, the user can log in and use the node.
    An admin must approve the account via the admin panel.
    """
    if request.method == 'POST':
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False) # don't save yet
            user.is_active = False # prevent login until admin approval
            user.save()

            # Construct host URL for author identity
            host = request.scheme + "://" + request.get_host() + "/api/"

            # Create author profile
            author = Author.objects.create(displayName=user.username, user=user, host=host)

            # Every author must have an inbox for federation
            Inbox.objects.get_or_create(author=author) 
            # login(request, user)
            # return redirect('home')

            # Don't log in yet; user must wait for approval
            return render(request, 'registration/signup_pending.html', {
                'message': 'Account created! Waiting for admin approval.'
            })
        else:
            return render(request, 'registration/signup.html', {'form': form})
    # elif request.method == 'GET':
    # GET request - show empty form
    form = UserCreationForm()
    return render(request, 'registration/signup.html', {'form': form})

def home(request):
    """
    Displays the with newest posts first.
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
        
        Post.objects.filter(visibility=Post.Visibility.DELETED).update(is_deleted=True)     # posts that we sent via remote nodes and are now deleted updated
        posts  = (Post.objects.filter(is_deleted=False).filter(visibility=Post.Visibility.PUBLIC).exclude(author_id__exact=current_author.id) | current_author.inbox.posts.filter(is_deleted=False)).distinct().order_by('-created_at')
    else:
        # select public posts that aren't deleted and order them by descending created_at
        Post.objects.filter(visibility=Post.Visibility.DELETED).update(is_deleted=True)     # posts that we sent via remote nodes and are now deleted updated
        posts = Post.objects.filter(is_deleted=False).filter(visibility=Post.Visibility.PUBLIC).order_by('-created_at')

    # Markdown rendering: posts stored as CommonMark must be converted to HTML before display, otherwise users would see raw markdown syntax instead of formatted content
    md = MarkdownIt('commonmark', {'breaks': True, 'html': True})

    for p in posts:
        if p.type == Post.Type.COMMONMARK:
            p.content = md.render(p.content)
            
    current_host = request.scheme + "://" + request.get_host()
    current_host = current_host.rstrip("/").rstrip("/api").rstrip("/") + "/api/"

    # separate template because the stream is conceptually different from viewing posts of 1 author; it aggregates posts from multiple authors & represents a timeline
    return render(request, 'home.html', {
        'posts': posts,
        'user': request.user,
        'current_host': current_host
    })

@login_required
def follow_requests(request):
    user_author = request.user.author 
    if request.method == "GET":
        return render(request, 'requests.html', {"follow_requests": user_author.inbox.incoming_follow_requests.all()})
    elif request.method == "POST":
        request_author = Author.objects.get(id=request.POST["id"])
        parsed = urllib.parse.urlparse(request_author.api_url)
        is_remote = parsed.netloc != request.get_host()


        if request.POST["action"] == "accept":
            if request_author in user_author.following.all():
                user_author.following.remove(request_author)
                user_author.friends.add(request_author)

                # Add friend's unlisted and friends posts to inbox if not already present
                # friend_posts = user_author.posts.filter(is_deleted=False, visibility=Post.Visibility.FRIENDS)
                # posts = friend_posts.union(user_author.posts.filter(is_deleted=False, visibility=Post.Visibility.UNLISTED))
                posts = user_author.posts.filter(is_deleted=False)

                for post in posts:
                    if post not in request_author.inbox.posts.all():
                        request_author.inbox.posts.add(post)
                        if is_remote:
                            push_post_to_single_author(post, request_author)

                # Since the users are both friends now, existing posts must also be sent to user's inbox
                # friend_posts = request_author.posts.filter(is_deleted=False, visibility=Post.Visibility.FRIENDS)
                # posts = friend_posts.union(request_author.posts.filter(is_deleted=False, visibility=Post.Visibility.UNLISTED))
                posts = request_author.posts.filter(is_deleted=False)

                for post in posts:
                    if post not in user_author.inbox.posts.all():
                        user_author.inbox.posts.add(post)

            else:   # request author becomes a follower and can view unlisted posts 
                user_author.followers.add(request_author)

                # Add their unlisted posts to request_author inbox if not already present
                unlisted_posts = user_author.posts.filter(is_deleted=False, visibility__in=[Post.Visibility.UNLISTED, Post.Visibility.PUBLIC])
                
                for post in unlisted_posts:
                    if post not in request_author.inbox.posts.all():
                        request_author.inbox.posts.add(post)
                        if is_remote:
                            push_post_to_single_author(post, request_author)


        user_author.inbox.incoming_follow_requests.remove(request_author)
        user_author.save()
        return redirect('follow_requests')
    
# @login_required
# @require_http_methods(["POST"])
# def follow(request, id):
#     if request.method == "POST":
#         actor = request.user.author
#         recipient = get_object_or_404(Author, id=id)
#         recipient.inbox.incoming_follow_requests.add(actor)
#         # actor.following.add(recipient)
#         # actor.save()

#         recipient.save()
#         return redirect('author_profile', id=recipient.id)

@login_required
@require_http_methods(["POST"])
# Created with the help of Claude AI, Accessed March 23, 2026
def follow(request, id):
    author = request.user.author # actor
    author_to_add = get_object_or_404(Author, id=id) # recipient

    parsed = urllib.parse.urlparse(author_to_add.api_url)
    is_remote = parsed.netloc != request.get_host()

    print(f"[FOLLOW] actor={author.api_url}")
    print(f"[FOLLOW] recipient={author_to_add.api_url}")
    print(f"[FOLLOW] recipient.host={author_to_add.host}")
    print(f"[FOLLOW] is_remote={is_remote}")
    print(f"[FOLLOW] request.get_host()={request.get_host()}")

    inbox, _ = Inbox.objects.get_or_create(author=author_to_add)
    if (author.following.filter(api_url=author_to_add.api_url) | author.friends.filter(api_url=author_to_add.api_url)).exists():
        return JsonResponse({"message": "Already following"}, status=200)
    elif author_to_add.inbox.incoming_follow_requests.filter(id=author.id).exists():
        return JsonResponse({"message": "Already requested"}, status=200)
    else:
        if is_remote:
            try:
                node = Node.objects.filter(url__icontains=parsed.netloc, is_enabled=True).first()

                serializer = FollowRequestSerializer({
                    "actor": author,
                    "object": author_to_add
                })

                inbox_url = f"{author_to_add.api_url.rstrip('/')}/inbox"
                print(f"[FOLLOW] POST to inbox_url={inbox_url}")

                response = requests.post(
                    inbox_url,
                    json=serializer.data,
                    auth=(node.username, node.password),
                    timeout=10
                )

                if response.status_code not in [200, 201]:
                    return redirect('author_profile', id=author_to_add.id)
                    # return Response({"error": "Problem with foreign node", "status": response.status_code, "details": response.text}, status=404)

                if not author.followers.filter(api_url=author_to_add.api_url).exists():
                    author.following.add(author_to_add)
                    posts_to_add = author_to_add.posts.filter(visibility=Post.Visibility.UNLISTED)
                    for post in posts_to_add:
                        author.inbox.posts.add(post)
                else:
                    author.friends.add(author_to_add)
                    author.followers.remove(author_to_add)
                    posts_to_add = author_to_add.posts.filter(is_deleted=False, visibility__in=[Post.Visibility.UNLISTED, Post.Visibility.FRIENDS])
                    for post in posts_to_add:
                        author.inbox.posts.add(post)
                    send_posts = author.posts.filter(is_deleted=False, visibility=Post.Visibility.FRIENDS)
                    for post in send_posts:
                        push_post_to_single_author(post, author_to_add)

            except Node.DoesNotExist:
                return redirect('author_profile', id=author_to_add.id)
            except requests.exceptions.ChunkedEncodingError as e:
                # Response truncated but POST likely delivered — treat as success
                print(f"[FOLLOW] ChunkedEncodingError (treating as success): {e}")
                if not author.followers.filter(api_url=author_to_add.api_url).exists():
                    author.following.add(author_to_add)
                    posts_to_add = author_to_add.posts.filter(is_deleted=False, visibility=Post.Visibility.UNLISTED)
                    for post in posts_to_add:
                        author.inbox.posts.add(post)
                else:
                    author.friends.add(author_to_add)
                    author.followers.remove(author_to_add)
                    posts_to_add = author_to_add.posts.filter(is_deleted=False, visibility__in=[Post.Visibility.UNLISTED, Post.Visibility.FRIENDS])
                    for post in posts_to_add:
                        author.inbox.posts.add(post)
                    send_posts = author.posts.filter(is_deleted=False, visibility=Post.Visibility.FRIENDS)
                    for post in send_posts:
                        push_post_to_single_author(post, author_to_add)
            except Exception as e:
                print(f"[FOLLOW] ERROR: {e}")
                return redirect('author_profile', id=author_to_add.id)
        else:   # local
            author_to_add.inbox.incoming_follow_requests.add(author)
    # if is_remote:
    #     serializer = FollowRequestSerializer({
    #         "actor": actor,
    #         "object": recipient
    #     })

    #     print(f"[FOLLOW] follow request payload={serializer.data}")

    #     try:
    #         node = Node.objects.get(url=recipient.host, is_enabled=True)
    #         print(f"[FOLLOW] found node={node.url}, username={node.username}")

    #         inbox_url = f"{recipient.api_url.rstrip('/')}/inbox/"
    #         print(f"[FOLLOW] posting to inbox_url={inbox_url}")

    #         response = requests.post(
    #             inbox_url,
    #             json=serializer.data,
    #             auth=(node.username, node.password)
    #         )

    #         print(f"[FOLLOW] response status: {response.status_code}")
    #         print(f"[FOLLOW] response body: {response.text}")


    #         if response.status_code not in [200, 201]:
    #             messages.error(request, "Could not send follow request to remote author.")
    #             return redirect('author_profile', id=recipient.id)

    #         if not actor.followers.filter(api_url=recipient.api_url).exists():
    #             actor.following.add(recipient)
    #             posts_to_add = recipient.posts.filter(visibility=Post.Visibility.UNLISTED)
    #             for post in posts_to_add:
    #                 actor.inbox.posts.add(post)
    #         else:
    #             actor.friends.add(recipient)
    #             actor.followers.remove(recipient)
    #             posts_to_add = recipient.posts.filter(visibility__in=[Post.Visibility.UNLISTED, Post.Visibility.FRIENDS])
    #             for post in posts_to_add:
    #                 actor.inbox.posts.add(post)
    #         actor.save()

    #     except Node.DoesNotExist:
    #         messages.error(request, "No enabled node found for this remote author.")
    #     except Exception as e:
    #         print(f"[FOLLOW] ERROR remote follow failed: {e}")
    #         messages.error(request, "Remote node unreachable.")
    # else:
    #     print(f"[FOLLOW] local follow")
    #     if not recipient.inbox.incoming_follow_requests.filter(id=actor.id).exists():
    #         recipient.inbox.incoming_follow_requests.add(actor)
    #         recipient.save()
    #         print(f"[FOLLOW] added actor to recipient inbox follow requests")
    #     else:
    #         print(f"[FOLLOW] actor already in recipient inbox follow requests, skipping")

    return redirect('author_profile', id=author_to_add.id)

@login_required
@require_http_methods(["POST"])
def unfollow(request, id):
    if request.method == "POST":
        actor = request.user.author
        other = get_object_or_404(Author, id=id)

        parsed = urllib.parse.urlparse(other.api_url)
        if actor.friends.filter(id=other.id).exists():
                actor.friends.remove(other)
                actor.followers.add(other)

                # Remove other's non-public posts from actor inbox
                posts_to_remove = actor.inbox.posts.filter(author=other).exclude(visibility=Post.Visibility.PUBLIC)
                for post in posts_to_remove:
                    actor.inbox.posts.remove(post)

                # Remove actor's friends-only posts from other inbox
                posts_to_remove = other.inbox.posts.filter(author=actor, visibility=Post.Visibility.FRIENDS)
                for post in posts_to_remove:
                    other.inbox.posts.remove(post)
                    

        elif actor.following.filter(id=other.id).exists():      # following, not friends
            actor.following.remove(other)

            # Just following so remove unlisted posts only
            posts_to_remove = actor.inbox.posts.filter(author=other).exclude(visibility=Post.Visibility.PUBLIC)
            for post in posts_to_remove:
                actor.inbox.posts.remove(post)
        
        return redirect('author_profile', id=other.id)

        # there is no remote unfollow therefore code is the same for both
        # if is_remote:
        #     # Ensure the remote author exists locally
        #     remote_author, _ = Author.objects.get_or_create(
        #         api_url=other.api_url,
        #         defaults={"host": other.host, "displayName": other.displayName},
        #     )

        #     try:
        #         node = Node.objects.get(url=other.host, is_enabled=True) 
        #         unfollow_url = f"{actor.api_url.rstrip('/')}/following/{other.api_url}/" 
        #         response = requests.delete(unfollow_url, auth=(node.username, node.password), timeout=10)

        #         if response.status_code in [200, 201, 204]:
        #             # Update local relationships
        #             if actor.friends.filter(id=other.id).exists():
        #                 actor.friends.remove(other)
        #                 actor.followers.add(other)
        #             elif actor.following.filter(id=other.id).exists():
        #                 actor.following.remove(other)

        #             # Remove posts from inbox as usual
        #             posts_to_remove = actor.inbox.posts.filter(author=other, visibility=Post.Visibility.FRIENDS)
        #             for post in posts_to_remove:
        #                 actor.inbox.posts.remove(post)
        #         else:
        #             messages.error(request, "Could not unfollow remote author.")    # visible on Django admin
        #             return redirect('author_profile', id=other.id)

        #     except Node.DoesNotExist:
        #         messages.error(request, "No enabled node found for this remote author.")
        # else:
        #     # local
        #     if actor.friends.filter(id=other.id).exists():
        #         actor.friends.remove(other)
        #         actor.followers.add(other)

        #         # Remove other's friends-only posts from actor inbox
        #         posts_to_remove = actor.inbox.posts.filter(author=other).exclude(visibility=Post.Visibility.PUBLIC)
        #         for post in posts_to_remove:
        #             actor.inbox.posts.remove(post)

        #         # Remove actor's friends-only posts from other inbox
        #         posts_to_remove = other.inbox.posts.filter(author=actor, visibility=Post.Visibility.FRIENDS)
        #         for post in posts_to_remove:
        #             other.inbox.posts.remove(post)
                    

        #     elif actor.following.filter(id=other.id).exists():      # following, not friends
        #         actor.following.remove(other)

        #         # Just following so remove unlisted posts only
        #         posts_to_remove = actor.inbox.posts.filter(author=other).exclude(visibility=Post.Visibility.PUBLIC)
        #         for post in posts_to_remove:
        #             actor.inbox.posts.remove(post)

        #     else:
        #         raise Http404()
        
        # actor.save()
        # other.save()
        # return redirect('author_profile', id=other.id)

# Views for posts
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

# Views for posts
@login_required
def create_post(request, id):
    """
    Allows authors to create posts. Must include the title and content. Add set visibility options
    """
    author = get_object_or_404(Author, id=id)

    # Ensure the logged-in user matches the author
    if request.user.pk != author.user.pk:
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
        else: # IMAGE
            # https://stackoverflow.com/questions/18747730/storing-images-in-db-using-django-models
            # https://www.geeksforgeeks.org/python/python-convert-image-to-string-and-vice-versa/
            # https://tutorialreference.com/python/examples/faq/python-how-to-convert-image-to-base64-string-and-viceversa 
            content_type = request.FILES['img'].content_type
            content = base64.b64encode(request.FILES['img'].read()).decode('utf-8')
            
        visibility = request.POST.get('visibility')

        # basic validation
        if title and content:
            # create & save post
            post = Post.objects.create(author=author, title=title, type=type, content=content, contentType=content_type, visibility=visibility)
            push_post_to_remote(post, author) # push to remote nodes after post is saved
            # add to local inboxes based on visibility
            if visibility == Post.Visibility.UNLISTED:
                for follower in author.followers.all() | author.friends.all():
                    follower.inbox.posts.add(post)
            elif visibility == Post.Visibility.FRIENDS:
                for friend in author.friends.all():
                    friend.inbox.posts.add(post)

            return redirect('post_detail', author.id, post.id)
        
    return render(request, 'posts/create_post.html', {'author': author, 'visibility_choices': Post.Visibility.choices, 'type_choices': Post.Type.choices})


@login_required
def edit_post(request, id, post_id):
    """
    Allows the author to edit their post. Authenticates the correct user has logged in.
    Author can change visibility when editing.
    """
    author = get_object_or_404(Author, id=id)
    post = get_object_or_404(Post, id=post_id, author=author)

    # Ensure logged-in user matches author
    if request.user.pk != author.user.pk:
        return HttpResponseForbidden("You cannot edit a post for another author.")

    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        type = request.POST.get('type')
        if type == Post.Type.TEXT:
            content = request.POST.get('content', '').strip()
            contentType = "text/plain"
        elif type == Post.Type.COMMONMARK:
            content = request.POST.get('content', '').strip()
            contentType = "text/markdown"
        elif type == Post.Type.IMAGE:
            if request.FILES:
                contentType = request.FILES['img'].contentType
                content = base64.b64encode(request.FILES['img'].read()).decode('utf-8')
            elif type == post.type:
                contentType = post.contentType
                content = post.content
            else: 
                content = None
        new_visibility = request.POST.get('visibility', post.visibility)

        if title and content:
            if post.title != title or post.type != type or post.visibility != new_visibility or post.content != content:
                post_edited = True
            else:
                post_edited = False
            old_visibility = post.visibility
            post.title = title
            post.type = type
            post.content = content
            post.contentType = contentType
            post.visibility = new_visibility
            post.save()
            if post_edited:
                push_post_to_remote(post, author)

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

            return redirect('post_detail', author.id, post.id)

    return render(request, 'posts/edit_post.html', {'author': author, 'post': post, 'visibility_choices': Post.Visibility.choices, "type_choices": Post.Type.choices})


@login_required
def delete_post(request, id, post_id):
    """
    Allows the author to delete their post. Authenticates login.
    """
    author = get_object_or_404(Author, id=id)
    post = get_object_or_404(Post, id=post_id, author=author)

    # Ensure logged-in user matches author
    if request.user.pk != author.user.pk:
        return HttpResponseForbidden("You cannot delete a post for another author.")

    if request.method == 'POST':
        post.is_deleted = True      # maintains the deleted entry in the database, but no longer shown on posts list
        # post.visibility = Post.Visibility.DELETED
        post.save()

        # Remove from all inboxes
        recipient_inboxes = post.sent_to.all()
        push_post_to_delete(post, author)   # remote
        
        for inbox in recipient_inboxes: # local
            inbox.posts.remove(post)
            
        return redirect('post_list', id=author.id)

    return render(request, 'posts/delete_post.html', {'author': author, 'post': post})

def post_detail(request, id, post_id):
    """
    Displays a single post's detail page based on its visibility settings.
    """
    author = get_object_or_404(Author, id=id)
    post = get_object_or_404(Post, id=post_id, author=author)

    # Markdown rendering: posts stored as CommonMark must be converted to HTML before display, otherwise users would see raw markdown syntax instead of formatted content
    md = MarkdownIt('commonmark', {'breaks': True, 'html': True})

    if post.type == Post.Type.COMMONMARK:
        post.content = md.render(post.content)

    # deleted posts are only visible to node admins (is_admin)
    if post.is_deleted:
        if not (request.user.is_authenticated and request.user.is_admin):
            raise Http404("Post not found.")
        return render(request, 'posts/post_detail.html', helper_post_detail(request, author, post))
    
    if request.user.is_authenticated:
        try:
            if request.user.author == author:
                return render(request, 'posts/post_detail.html', helper_post_detail(request, author, post))
        except Author.DoesNotExist:
            pass
            
    if post.visibility == Post.Visibility.PUBLIC:
        return render(request, 'posts/post_detail.html', helper_post_detail(request, author, post))
    
    # no login required to access the unlisted link
    if post.visibility == Post.Visibility.UNLISTED:
        return render(request, 'posts/post_detail.html', helper_post_detail(request, author, post))
    
    # user must be a friend to access FRIENDS posts
    if post.visibility == Post.Visibility.FRIENDS:
        if request.user.is_authenticated and request.user.author in author.friends.all():
            return render(request, 'posts/post_detail.html', helper_post_detail(request, author, post))
        raise Http404("Post not found. Not a friend of this user.")

    return render(request, 'posts/post_detail.html', helper_post_detail(request, author, post))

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
    public_posts = Post.objects.filter(
        is_deleted=False
    ).filter(
        visibility=Post.Visibility.PUBLIC
    ).order_by('-created_at')

    # Get posts that arrived in our inbox (this includes remote UNLISTED and FRIENDS posts 
    # that were sent to us because we follow/friend the author)
    inbox_posts = current_author.inbox.posts.filter(is_deleted=False)

    # Combine them and remove duplicates, then sort newest first
    posts = (public_posts | inbox_posts).distinct().order_by('-created_at')

    # Markdown rendering: posts stored as CommonMark must be converted to HTML before display, otherwise users would see raw markdown syntax instead of formatted content
    md = MarkdownIt('commonmark', {'breaks': True, 'html': True})

    for p in posts:
        if p.type == Post.Type.COMMONMARK:
            p.content = md.render(p.content)
            
    current_host = request.scheme + "://" + request.get_host()
    current_host = current_host.rstrip("/").rstrip("/api").rstrip("/") + "/api/"

    # separate template because the stream is conceptually different from viewing posts of 1 author; it aggregates posts from multiple authors & represents a timeline
    return render(request, 'streams/stream.html', {
        'posts': posts,
        'current_author': current_author,
        'current_host': current_host
    })

@login_required
@login_required
def my_followers(request, id=None, fqid=None):
    if fqid:
        # Extract UUID from the end of the FQID URL
        author_id = fqid.rstrip('/').split('/')[-1]
        author = get_object_or_404(Author, id=author_id)
        title = f"{author.displayName}'s Followers"
    else:
        author = request.user.author
        title = "My Followers"

    followers = author.followers.all()
    return render(request, 'authors/followers.html', {
        'followers': followers,
        'title': title,
        'author': author,
    })

@login_required
def my_following(request, id=None, fqid=None):
    if fqid:
        author_id = fqid.rstrip('/').split('/')[-1]
        author = get_object_or_404(Author, id=author_id)
        title = f"{author.displayName}'s Following"
    else:
        author = request.user.author
        title = "My Following"

    following = author.following.all()
    return render(request, 'authors/following.html', {
        'following': following,
        'title': title,
        'author': author,
    })

@login_required
def my_friends(request, id=None):
    """
    US 06.08: Display list of my friends (mutual follow).
    Node maintains friends list for visibility rules.
    - Only accessible for the logged-in user (no public id param).
    - Friends are private -> redirect or 404 if id provided.
    """
    if id:
        # Friends are private -> deny access to others' friends list
        return render(request, 'authors/error.html', {'message': 'Friends list is private.'}, status=403)

    author = request.user.author
    title = "My Friends"
    friends = author.friends.all()

    return render(request, 'authors/friends.html', {
        'friends': friends,
        'title': title,
        'author': author,
    })

@login_required
def discover(request):
    """
    Fetches authors from all enabled remote nodes so local users can discover them.
    """
    enabled_nodes = Node.objects.filter(is_enabled=True)
    remote_authors = []

    for node in enabled_nodes:
        try:
            # Construct the /api/authors/ endpoint for the remote node
            endpoint = f"{node.url.rstrip('/').rstrip('/api')}/api/authors/"
            response = requests.get(
                endpoint,
                auth=(node.username, node.password),
                timeout=5
            )
            
            if response.status_code == 200:
                data = response.json()
                
                authors_list = data.get("items", data.get("authors", []))
                
                for auth_data in authors_list:
                    raw_host = auth_data.get("host", "").rstrip("/")  # remove trailing slash
                    # ensure it ends with /api/
                    if not raw_host.endswith("/api"):
                        raw_host += "/api"
                    normalized_host = raw_host + "/" 

                    author, created = Author.objects.get_or_create(api_url=auth_data.get("id"), defaults={
                        "url": auth_data.get("web", None),
                        # "host": auth_data.get("host"),
                        "host": normalized_host,
                        "displayName": auth_data.get("displayName", "Unknown"),
                        "github": auth_data.get("github", ""),
                        "profileImage": auth_data.get("profileImage", ""),
                    })
                    Inbox.objects.get_or_create(author=author)
                    # auth_data['node_url'] = node.url
                    # remote_authors.append(auth_data)

                    # # Fetch remote entries for this author
                    # entries_url = f"{author.api_url.rstrip('/')}/entries/"
                    # try:
                    #     entries_resp = requests.get(entries_url, auth=(node.username, node.password), timeout=5)
                    #     if entries_resp.status_code == 200:
                    #         entries_data = entries_resp.json().get("entries", [])
                    #         for entry in entries_data:
                    #             # only create if doesn't exist to avoid duplicates
                    #             Post.objects.get_or_create(
                    #                 api_url=entry["id"],
                    #                 defaults={
                    #                     "title": entry.get("title", ""),
                    #                     "content": entry.get("content", ""),
                    #                     "content_type": entry.get("contentType", "text/plain"),
                    #                     "visibility": entry.get("visibility", Post.Visibility.PUBLIC),
                    #                     "author": author,
                    #                     "created_at": entry.get("created_at"),
                    #                 }
                    #             )
                    # except requests.RequestException as e:
                    #     print(f"Failed to fetch posts for {author.displayName}: {e}")
                    
        except requests.RequestException as e:
            print(f"Failed to fetch from {node.url}: {e}")
            continue

    current_host = request.scheme + "://" + request.get_host()
    normalized_current = current_host.rstrip("/").rstrip("/api").rstrip("/") + "/api/"
    remote_authors = Author.objects.exclude(
        host__startswith=normalized_current
    ).order_by('displayName')

    return render(request, 'authors/discover3.html', {
        'remote_authors': remote_authors,
        'nodes': enabled_nodes
    })