# ────────────────────────────────────────────────────────────────
# Imports
# ────────────────────────────────────────────────────────────────
from django.shortcuts import render, get_object_or_404, redirect
from authors.models import Author, Post, Inbox, Entry, Comment, Like, Node
from authors.forms import AuthorForm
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
from urllib.parse import urlparse
import requests

# for api views
import json
import uuid
from django.views.decorators.http import require_http_methods       # to automatically reject (405 error) for unaccepted methods
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.authentication import SessionAuthentication, BasicAuthentication
from rest_framework.permissions import IsAuthenticated
from drf_spectacular.utils import extend_schema, OpenApiExample, OpenApiResponse, OpenApiParameter
from authors.serializers import AuthorSerializer, EntrySerializer, AuthorsSerializer
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from drf_spectacular.types import OpenApiTypes

from authors.node_auth import NodeBasicAuthentication

@extend_schema(
    methods=["GET"],
    summary="List all authors on this node (paginated)",
    description="""**When to use**: Discover all authors hosted on this node, for federation or author directories.  
    **Why use it**: Other nodes use this to discover authors for federation.  
    **How to use**: Send a GET request to `/api/authors/`. Use `page` and `size` query params to paginate.  
    **Why not use UI**: This is the machine-readable/API version; use the browser authors list for human viewing.
    Example: curl http://127.0.0.1:8000/api/authors?page=1&size=5""",
    parameters=[
        OpenApiParameter(
            name="page",
            type=int,
            location=OpenApiParameter.QUERY,
            description="Page number to retrieve.",
            required=False,
            examples=[OpenApiExample(name="Page 2", value=2)]
        ),
        OpenApiParameter(
            name="size",
            type=int,
            location=OpenApiParameter.QUERY,
            description="Number of authors per page.",
            required=False,
            examples=[OpenApiExample(name="5 per page", value=5)]
        )
    ],
    responses={
        200: OpenApiResponse(
            response=AuthorsSerializer,
            description="Paginated list of authors on this node.",
            examples=[
                OpenApiExample(
                    name="Successful response",
                    value={
                        "type": "authors",
                        "authors": [
                            {
                                "type": "author",
                                "id": "http://nodeaaaa/api/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee",
                                "host": "http://nodeaaaa/api/",
                                "displayName": "Cristy",
                                "github": "https://github.com/PinguinoF78",
                                "profileImage": "https://picsum.photos/200",
                                "web": "http://nodeaaaa/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee"
                            }
                        ]
                    }
                )
            ]
        ),
        400: OpenApiResponse(
            description="Invalid `page` or `size` query parameter.",
            examples=[
                OpenApiExample(
                    name="Invalid page example",
                    value={"error": "Invalid page or size"}
                )
            ]
        )
    },
    examples=[
        OpenApiExample(
            name="Curl request example",
            value="curl http://127.0.0.1:8000/api/authors?page=1&size=5",
            request_only=True
        )
    ]
)
class ApiAuthorsList(APIView):
    def get_authenticators(self):
        if self.request and self.request.method == 'GET':
            return [NodeBasicAuthentication(), SessionAuthentication(), BasicAuthentication()]
        return [SessionAuthentication(), BasicAuthentication()]

    def get_permissions(self):
        return [IsAuthenticated()]

    def get(self, request):
        """
        GET /api/authors/ — list authors
        """
        authors = Author.objects.all().order_by("id")

        # Pagination
        try:
            page = int(request.GET.get('page', 1))
            size = int(request.GET.get('size', 10))
        except ValueError:
            return JsonResponse({"error": "Invalid page or size"}, status=400)

        start = (page - 1) * size
        end = start + size
        paginated = authors[start:end]

        serializer = AuthorsSerializer({"authors": paginated})
        response_data = serializer.data

        # fethcing remote authors
        active_nodes = Node.objects.filter(is_enabled=True)
        remote_authors = []

        for node in active_nodes:
            remote_url = f"{node.url.rstrip('/')}/api/authors/"
            
            try:
                params = {'page': page, 'size': size}
                auth_credentials = (node.username, node.password)
                resp = requests.get(remote_url, auth=auth_credentials, params=params, timeout=3)
                
                if resp.status_code == 200:
                    data = resp.json()
                    if "items" in data:
                        remote_authors.extend(data["items"])
                    elif "authors" in data:
                        remote_authors.extend(data["authors"])
                        
            except requests.exceptions.RequestException:
                continue
            
        # Append the remote authors to the local ones
        if "authors" in response_data:
            response_data["authors"].extend(remote_authors)
        elif "items" in response_data:
            response_data["items"].extend(remote_authors)

        return Response(response_data, status=200)


@extend_schema(
    methods=["GET"],
    summary="Get a single author by ID",
    description="""GET: Returns a single author's public profile as JSON.

    When to use GET: When you need to look up a specific author's identity info by UUID.

    How to use GET: Send a GET request with the author's UUID in the URL. No authentication required.

    Pagination: Not applicable — returns a single object.

    Example: curl -X GET http://127.0.0.1:8000/api/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee/
    """,
    responses={
        200: OpenApiResponse(
            response=AuthorSerializer,
            description="Author found and returned.",
            examples=[
                OpenApiExample(
                    name="Author response",
                    value={
                        "type": "author",
                        "id": "http://127.0.0.1:8000/api/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee",
                        "host": "http://127.0.0.1:8000/api/",
                        "displayName": "Cristy",
                        "github": "https://github.com/PinguinoF78",
                        "profileImage": "https://picsum.photos/200",
                        "web": "http://127.0.0.1:8000/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee"
                    }
                )
            ]
        ),
        404: OpenApiResponse(description="Author not found.")
    }
)
@extend_schema(
    methods=["PUT"],
    summary="Update a single author by ID",
    description="""PUT: Updates the author's profile fields.

    When to use PUT: When an author wants o update their displayName, github, or profileImage via the API.

    How to use PUT: Send a PUT request with a JSON body containing the fields to update. Must be authenticated as the author.

    Why NOT to use PUT: Do not use PUT to change the author's UUID or host — these are permanent.

    Pagination: Not applicable — returns a single object.

    Example: 
    curl -X PUT http://127.0.0.1:8000/api/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee/ \
     -H "Content-Type: application/json" \
     -d '{
           "displayName": "Mysterio",
           "github": "http://github.com/mysterio",
           "profileImage": "https://i.imgur.com/k7XVwpB.jpeg"
         }' \
     -u <username>:<password>
    """,
    request={
        'application/json': {
            'type': 'object',
            'properties': {
                'displayName': {
                    'type': 'string',
                    'example': 'Mysterio',
                    'description': 'The display name of the author. Can be updated.'
                },
                'github': {
                    'type': 'string',
                    'example': 'http://github.com/mysterio',
                    'description': 'GitHub profile URL of the author. Can be updated.'
                },
                'profileImage': {
                    'type': 'string',
                    'example': 'https://i.imgur.com/k7XVwpB.jpeg',
                    'description': 'URL of the author profile image. Can be updated.'
                },
            }
        }
    },
    responses={
        200: OpenApiResponse(
            response=AuthorSerializer,
            description="Author updated successfully.",
            examples=[
                OpenApiExample(
                    name="Updated author response",
                    value={
                        "type": "author",
                        "id": "http://127.0.0.1:8000/api/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee",
                        "host": "http://127.0.0.1:8000/api/",
                        "displayName": "Jane Doe",
                        "github": "http://github.com/janedoe",
                        "profileImage": "https://i.imgur.com/k7XVwpB.jpeg",
                        "web": "http://127.0.0.1:8000/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee"
                    }
                )
            ]
        ),
        403: OpenApiResponse(description="You are not authorized to update this author."),
        404: OpenApiResponse(description="Author not found.")
    }
)
class ApiAuthorProfile(APIView):
    def get_authenticators(self):
        if self.request and self.request.method == 'GET':
            return [NodeBasicAuthentication(), SessionAuthentication(), BasicAuthentication()]
        return [SessionAuthentication(), BasicAuthentication()]

    def get_permissions(self):
        return [IsAuthenticated()]

    def get(self, request, id):
        """
        GET /api/authors/{id}/ — get author
        """
        author = get_object_or_404(Author, id=id)
        serializer = AuthorSerializer(author)
        return JsonResponse(serializer.data)

    def put(self, request, id):
        """
        PUT /api/authors/{id}/ — update author
        """
        author = get_object_or_404(Author, id=id)

        if not request.user.is_authenticated or request.user.pk != author.user.pk:
            return JsonResponse({"error": "Forbidden"}, status=403)

        try:
            body = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON"}, status=400)

        author.displayName = body.get('displayName', author.displayName)
        author.github = body.get('github', author.github)
        author.profileImage = body.get('profileImage', author.profileImage)
        author.save()

        serializer = AuthorSerializer(author)
        return Response(serializer.data, status=200)
    
@extend_schema(
    methods=["GET"],
    summary="Get a single author by fqid",
    description="""GET: Returns a single author's public profile as JSON.

    When to use GET: When you need to look up a specific author's identity info by fqid.

    How to use GET: Send a GET request with the author's fqid in the URL. Authentication required, allows node authentication.

    Pagination: Not applicable — returns a single object.

    Example: curl -X GET http://127.0.0.1:8000/api/authors/http://127.0.0.1:8000/api/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee/
    """,
    responses={
        200: OpenApiResponse(
            response=AuthorSerializer,
            description="Author found and returned.",
            examples=[
                OpenApiExample(
                    name="Author response",
                    value={
                        "type": "author",
                        "id": "http://127.0.0.1:8000/api/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee",
                        "host": "http://127.0.0.1:8000/api/",
                        "displayName": "Cristy",
                        "github": "https://github.com/PinguinoF78",
                        "profileImage": "https://picsum.photos/200",
                        "web": "http://127.0.0.1:8000/authors/c7d84ea2-27bb-44ba-8e9c-07bc149a88ee"
                    }
                )
            ]
        ),
        404: OpenApiResponse(description="Author not found.")
    }
)
class ApiAuthorProfileFQID(APIView):
    def get_authenticators(self):
        if self.request and self.request.method == 'GET':
            return [NodeBasicAuthentication(), SessionAuthentication(), BasicAuthentication()]
        return [SessionAuthentication(), BasicAuthentication()]

    def get_permissions(self):
        return [IsAuthenticated()]

    def get(self, request, fqid):
        """
        GET /api/authors/{fqid}/ — get author
        """
        fqid_clean = urllib.parse.unquote_plus(fqid.rstrip("/")).rstrip("/")
        author = Author.objects.filter(api_url=fqid_clean).first()
        
        if author:
            serializer = AuthorSerializer(author)
            return JsonResponse(serializer.data)
        
        parsed_url = urlparse(fqid_clean)
        remote_host = parsed_url.netloc 
        
        node = Node.objects.filter(url__icontains=remote_host, is_enabled=True).first()
        
        if not node:
            return JsonResponse({"detail": "Author not local, and no matching remote node found."}, status=404)
            
        try:
            auth_credentials = (node.username, node.password) 
            
            response = requests.get(fqid_clean, auth=auth_credentials, timeout=5)
            response.raise_for_status() 
            return JsonResponse(response.json())
            
        except requests.exceptions.RequestException as e:
            return JsonResponse({"detail": f"Failed to fetch from remote node: {str(e)}"}, status=502)