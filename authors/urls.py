from django.urls import path
from . import views

urlpatterns = [

    # This endpoint allows access to the list of all authors hosted on THIS node, demonstrating that the node can manage multiple authors.
    path('authors/', views.authors_list, name='authors_list'), # URL pattern for authors list page

    # This endpoint provides permanent, predictable identity URLs for individual authors, ensuring consistency.
    path('authors/<uuid:id>/', views.author_profile, name='author_profile'), # URL pattern for author profile page
]
