from rest_framework import serializers
from .models import Author, Post

class AuthorSerializer(serializers.ModelSerializer):
    type = serializers.SerializerMethodField()

    class Meta:
        model = Author
        fields = ['type', 'id', 'displayName', 'github', 'profileImage', 'host', 'url']

    def get_type(self, obj):
        return "author"

class PostCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Post
        fields = ['title', 'content', 'type', 'visibility']

