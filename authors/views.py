from django.shortcuts import render, get_object_or_404
from .models import Author

def author_profile(request, id):
    """
    View for an author's profile page.
     - Retrieves the Author object based on the provided ID.
     - Renders the 'authors/profile.html' template with the author's information.
     - If the author does not exist, returns a 404 error.
    """
    author = get_object_or_404(Author, id=id)

    return render(request, 'authors/profile.html', {
        'author': author
    })