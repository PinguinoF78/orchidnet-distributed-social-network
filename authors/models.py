import uuid
from django.db import models
from django.conf import settings

class Author(models.Model):
    """
    Represents an author identity hosted on this node.
    A description allows authors to provide additional identity info about themselves.
    This supports richer identity representation & prepares the system for social network features.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False) # Consistent, unique id (permanent identity)
    displayName = models.CharField(max_length=225)
    description = models.TextField(blank=True) # Field for additional identity info (for personalization)
    github = models.URLField(blank=True)
    profileImage = models.URLField(blank=True)
    host = models.URLField() # our node (e.g., http://127.0.0.1:8000/)
    url = models.URLField(unique=True, blank=True, editable=False) # full author URL (e.g., http://127.0.0.1:8000/authors/<uuid>)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True)

    def save(self, *args, **kwargs):
        """
        Override the save method to automatically generate the URL if it's not set.
         - The URL is constructed using the host & author's ID.
         - Ensures that every author has a unique URL based on their ID.
         - Calls the superclass's save method to save the instance to the database.
         
        This allows for consistent URL generation without requiring manual input.
        This approach simplifies the management of author profiles & their associated URLs in a social distribution network.
         - It also helps in maintaining a clear & organized structure for author profiles, making it easier to access & share them across different platforms.
        
        Overall, this method ensures that each author has a unique & accessible URL.
        """
        if not self.url:
            self.url = f"{self.host}authors/{self.id}"
        super().save(*args, **kwargs)

    def __str__(self):
        """
        String representation of the Author model, showing the display name.
        """
        return self.displayName