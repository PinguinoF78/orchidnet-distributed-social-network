# ────────────────────────────────────────────────────────────────
# Imports
# ────────────────────────────────────────────────────────────────
from django.shortcuts import render, get_object_or_404, redirect
from authors.models import Author, Post, Inbox, Entry, Comment, Like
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
from authors.serializers import AuthorSerializer, PostCreateSerializer, PostSerializer, EntrySerializer
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from drf_spectacular.types import OpenApiTypes


def helper_post_detail(request, author, post):
    """
    Helper function to render post detail page with comments and likes.
    """
    comments = list(Comment.objects.filter(post = post).select_related('author').order_by('published'))
    
    for comment in comments:
        comment.likes_count = comment.likes.count()
        
    likes_count = post.likes.count()
    user_liked = False
    like_comment_ids = set()
    
    if request.user.is_authenticated and hasattr(request.user, 'author'):
        user_liked = post.likes.filter(author = request.user.author, post = post).exists()
        like_comment_ids = set(Like.objects.filter(author = request.user.author, comment__in = comments).values_list('comment_id', flat=True))
        
    return {
        "author": author,
        "post": post,
        "likes_count": likes_count,
        "comments": comments,
        "user_liked": user_liked,
        "like_comment_ids": like_comment_ids
    }

def _comment_to_api(comment: Comment):
    host = (comment.author.host or "http://testserver/api/").rstrip("/")
    if host.endswith("/api"):
        api_base = host
    else:
        api_base = f"{host}/api"

    author_api_url = f"{api_base}/authors/{comment.author.id}"
    comment_web = getattr(comment.post, "url", None) or getattr(comment.post, "api_url", None)

    return {
        "type": "comment",
        "id": f"{author_api_url}/commented/{comment.id}",
        "author": {
            "type": "author",
            "id": author_api_url,
            "displayName": comment.author.displayName,
            "host": comment.author.host,
        },
        "published": comment.published.isoformat(),
        "contentType": comment.contentType,
        "comment": comment.content,
        "entry": comment.post.api_url,
        "web": comment_web,
    }

def _comment_id_from_fqid(comment_fqid: str):
    decoded = urllib.parse.unquote_plus(comment_fqid).rstrip("/")
    comment_id = decoded.split("/")[-1]
    return comment_id

def serialize_like(like):
    """Helper to format like objects as per spec example"""
    return {
        "type": "like",
        "author": AuthorSerializer(like.author).data,
        "published": like.published.isoformat(),
        "id": like.id,
        "object": like.object
    }