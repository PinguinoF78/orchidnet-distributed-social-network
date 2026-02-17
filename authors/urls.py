from django.urls import path
from . import views

urlpatterns = [
    path('authors/<uuid:id>/', views.author_profile, name='author_profile'), # URL pattern for author profile page
]
