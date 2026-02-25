from django.shortcuts import render, get_object_or_404, redirect
from .models import Author, Post, Entry
from .forms import AuthorForm
from django.contrib.auth import authenticate, login
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseNotFound, Http404

from django.contrib.auth.decorators import login_required       # to confirm logins before creating posts
from django.views.decorators.http import require_http_methods

import base64 # to handle images

from rest_framework.views import APIView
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

    return render(request, 'authors/profile.html', {
        'author': author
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
            Author.objects.create(displayName = user.username, user = user) # uses username as default displayName
            login(request, user)
            return redirect('home')
        else:
            return render(request, 'registration/signup.html', {'form': form})
    elif request.method == 'GET':
        form = UserCreationForm()
        return render(request, 'registration/signup.html', {'form': form})

def home(request):
    return render(request, 'home.html', {"username": request.user.username})

def login_view(request):
    # If already logged in, no need to log in again
    if request.user.is_authenticated:
        return redirect('home')

    if request.method == "POST":
        username = request.POST.get("username")
        password = request.POST.get("password")

        user = authenticate(request, username=username, password=password)

        if user is not None:
            login(request, user)
            return redirect("home")
        else:
            return render(request, "registration/login.html", {
                "error": "Invalid username or password"
            })

    return render(request, "registration/login.html")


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
            img_content_type = "text/plain"
        elif type == Post.Type.COMMONMARK:
            content = request.POST.get('content', '').strip()
            img_content_type = "text/markdown"
        else:
            # https://stackoverflow.com/questions/18747730/storing-images-in-db-using-django-models
            # https://www.geeksforgeeks.org/python/python-convert-image-to-string-and-vice-versa/
            img_content_type = request.FILES['img'].content_type
            content = base64.b64encode(request.FILES['img'].read()).decode('utf-8')
            
        visibility = request.POST.get('visibility')

        # basic validation
        if title and content:
            Post.objects.create(author=author, title=title, type=type, content=content, img_content_type=img_content_type, visibility=visibility)
            return redirect('post_list', id=author.id)
        
    return render(request, 'posts/create_post.html', {'author': author, 'visibility_choices': Post.Visibility.choices, 'type_choices': Post.Type.choices})


# We will likely need a section of this to be authenticated for logins. As a team, we should decide if this is a public page of posts and if it is, create a sep page for friends only, all, etc. Can filter posts by visibility.
def post_list(request, id):      # TO DO: will need to check for logins once that is implemented
    """
    Allows an author to view a list of their non-deleted posts.
    """
    author = get_object_or_404(Author, id=id)
    posts = Post.objects.filter(author=author, is_deleted=False).order_by('-created_at')
    for p in posts:
        if not p.is_visible_to(request.user):
            posts = p
    return render(request, 'posts/post_list.html', {'author': author, 'posts': posts})

@require_http_methods(["GET"])
def post_file(request, id, post_id):
    # TODO: will need to be rewritten to use api
    post = get_object_or_404(Post, id=post_id)
    if post.type == Post.Type.IMAGE:
        img = base64.b64decode(post.content.encode('utf-8'))
        return HttpResponse(img, content_type=post.img_content_type)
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
        visibility = request.POST.get('visibility', post.visibility)

        if title and content:
            post.title = title
            post.content = content
            post.visibility = visibility
            post.save()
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
    
    if request.user.is_authenticanted:
        try:
            if request.user.author == author:
                return render(request, 'posts/post_detail.html', {'author': author, 'post': post})
        except Author.DoesNotExist:
            pass
            
    if post.visibility == Post.Visibility.PUBLIC:
        return render(request, 'posts/post_detail.html', {'author': author, 'post': post})
    
    if post.visibility == Post.Visibility.UNLISTED:
        return render(request, 'posts/post_detail.html', {'author': author, 'post': post})
    
    raise Http404("Post not found.")

class StreamView(APIView):
    """
    US 08.14: Stream shows all entries the node knows about, 
    but MUST NOT show entries that have been deleted.
    """
    def get(self, request):
        queryset = Entry.objects.exclude(visibility='DELETED').order_by('-published')
    
        serializer = EntrySerializer(queryset, many=True)
        return Response({
            "type": "entries",
            "src": serializer.data
        }, status=status.HTTP_200_OK)
    
class EntryDeleteView(APIView):
    """
    US 08.14: Deleted entries stay in DB but are removed from UI/API.
    """
    def delete(self, request, entry_id):
        try:
            entry = Entry.objects.get(id=entry_id)
            entry.visibility = 'DELETED'
            entry.save()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Entry.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)