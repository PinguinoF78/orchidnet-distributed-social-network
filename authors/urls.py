from django.urls import path
from . import views
from django.contrib.auth import views as auth_views
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView, SpectacularRedocView

urlpatterns = [

    # Authors list page URL pattern: this endpoint allows access to the list of all authors hosted on THIS node, demonstrating that the node can manage multiple authors.
    path('authors/', views.authors_list, name='authors_list'),

    # Author profile page URL pattern: this endpoint provides permanent, predictable identity URLs for individual authors, ensuring consistency.
    path('authors/<uuid:id>/', views.author_profile, name='author_profile'),

    # Editing author profile URL pattern: this endpoint allows authors to update their editable identity metadata while preserving their permanent identity fields.
    path('authors/<uuid:id>/edit/', views.edit_profile, name='edit_profile'),

    # Manage profile URL pattern: this endpoint provides a dedicated interface for authors to manage their profile info, ensuring that identity management is user-friendly & browser-accessible.
    path('authors/<uuid:id>/manage/', views.manage_profile, name='manage_profile'),

    # Posts list page URL pattern
    path('authors/<uuid:id>/posts/', views.post_list, name='post_list'),

    # Creating post URL pattern
    path('authors/<uuid:id>/posts/create/', views.create_post, name='create_post'),

    # Editing post URL pattern
    path('authors/<uuid:id>/posts/<uuid:post_id>/edit/', views.edit_post, name='edit_post'),

    # Deleting post URL pattern
    path('authors/<uuid:id>/posts/<uuid:post_id>/delete/', views.delete_post, name='delete_post'),
    
    # Unlisted posts for people with this direct link URL pattern
    path('authors/<uuid:id>/posts/<uuid:post_id>/', views.post_detail, name='post_detail'),

    # Url to an image file
    path('authors/<uuid:id>/posts/<uuid:post_id>/image', views.post_file, name='post_file'),

    path('friend_requests', views.friend_requests, name='friend_requests'),

    path('authors/<uuid:id>/follow', views.follow, name='follow'),

    path('signup', views.signup, name='signup'),

    path('login',  auth_views.LoginView.as_view(next_page='home'), name='login'),

    path('logout', auth_views.LogoutView.as_view(next_page='home'), name='logout'),

    path('', views.home, name='home'),

    # API Endpoints
    # GET single author
    path('api/authors/<uuid:id>/', views.api_author_profile, name='api_author_profile'),

    # GET list of all authors on node
    # path('api/authors/', views.api_authors_list, name='api_authors_list'),

    # POST create new post
    path('api/authors/<uuid:id>/posts/', views.api_create_post, name='api_create_post'),
    # path('api/authors/<uuid:id>/entries/', views.api_entries, name='api_entries'),

    # PUT edit existing post
    path('api/authors/<uuid:id>/posts/<uuid:post_id>/edit/', views.api_edit_post, name='api_edit_post'),
    # path('api/authors/<uuid:id>/entries/<uuid:post_id>/', views.api_entry_detail, name='api_entry_detail'),

    # DELETE post
    path('api/authors/<uuid:id>/posts/<uuid:post_id>/delete/', views.api_delete_post, name='api_delete_post'),

    # Image
    path('api/authors/<uuid:id>/entries/<uuid:post_id>/image', views.post_file, name='api_post_file'),

    # Streams
    path('stream/', views.stream, name='stream'),

    # GET stream of posts visible to this author
    path("api/authors/<uuid:author_id>/stream/", views.api_author_stream, name="api_author_stream"),

    # GET list of follow requests
    path("api/authors/<uuid:author_id>/follow_requests/", views.api_follow_requests, name="api_follow_requests"),

    # swagger documentation
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/schema/swagger-ui/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/schema/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
]
