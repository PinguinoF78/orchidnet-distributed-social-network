from rest_framework import serializers
from .models import Author, Entry

class AuthorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Author
        fields = ['type', 'id', 'host', 'displayName', 'github', 'profileImage']

class EntrySerializer(serializers.ModelSerializer):
    author = AuthorSerializer(read_only=True)
    type = serializers.CharField(default="entry", read_only=True)

    class Meta:
        model = Entry
        # US 08.11 & 08.14: Include visibility and relational fields
        fields = ['type', 'title', 'id', 'author', 'content', 'contentType', 'published', 'visibility']