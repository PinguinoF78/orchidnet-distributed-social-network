from rest_framework import serializers
from .models import Author, Post, Entry, Comment, Like

class AuthorSerializer(serializers.ModelSerializer):
    type = serializers.SerializerMethodField()
    id = serializers.CharField(source="api_url")
    web = serializers.CharField(source="url")

    class Meta:
        model = Author
        fields = ['type', 'id', 'displayName', 'description', 'github', 'profileImage', 'host', 'web']

    def get_type(self, obj):
        return "author"

class CommentSerializer(serializers.ModelSerializer):
    type = serializers.CharField(default="comment", read_only=True)
    id = serializers.CharField(source="api_url")
    web = serializers.CharField(source="url")
    class Meta:
        model = Comment
        fields = ['type', 'title', 'id', 'author', 'content', 'contentType', 'published', 'visibility']

class CommentListSerializier(serializers.Serializer):
    type = serializers.CharField(default="comments", read_only=True)
    id = serializers.CharField(source="api_url")
    web = serializers.CharField(source="url")
    page_number = serializers.IntegerField(default=1, read_only=True)
    size = serializers.IntegerField(default=5, read_only=True) # size of a page of comments
    count = serializers.SerializerMethodField() # total number of comments
    src = serializers.SerializerMethodField()

    def update(self, validated_data):
        raise NotImplementedError
    
    def save(self, validated_data):
        raise NotImplementedError

class LikeSerializer(serializers.ModelSerializer):
    type = serializers.CharField(default="like", read_only=True)
    id = serializers.CharField(source="api_url")
    web = serializers.CharField(source="url")
    class Meta:
        model = Like
        fields = ['type', 'title', 'id', 'author', 'content', 'contentType', 'published', 'visibility']

class LikeListSerializier(serializers.Serializer):
    type = serializers.CharField(default="likes", read_only=True)
    id = serializers.CharField(source="api_url")
    web = serializers.CharField(source="url")
    page_number = serializers.IntegerField(default=1, read_only=True)
    size = serializers.IntegerField(default=5, read_only=True) # size of a page of likes
    count = serializers.SerializerMethodField() # total number of likes
    src = serializers.SerializerMethodField()

    def get_src(self, obj):
        pass

    def update(self, validated_data):
        raise NotImplementedError
    
    def save(self, validated_data):
        raise NotImplementedError

class FullEntrySerializer(serializers.ModelSerializer):
    author = AuthorSerializer()
    comments = CommentListSerializier()
    likes = LikeListSerializier()
    type = serializers.SerializerMethodField()
    id = serializers.CharField(source="api_url")
    web = serializers.CharField(source="url")
    published = serializers.CharField(source="created_at")
    contentType = serializers.CharField(source="content_type")

    class Meta:
        model = Post
        fields = ['type', 'title', 'id', 'web', 'description', 'contentType', 'content', 'comments', 'likes', 'published', 'visibility']

    def get_type(self, obj):
        return 'entry'
    
    def update():
        raise NotImplementedError
    
    def save(self, validated_data):
        raise NotImplementedError

class PostCreateSerializer(serializers.ModelSerializer):
    contentType = serializers.CharField(source="content_type")

    class Meta:
        model = Post
        fields = ['title', 'content', 'contentType', 'type', 'visibility']

class PostSerializer(serializers.ModelSerializer):
    """
    This serializer defines the API representation of a Post.

    The database model contains internal Django objects and fields that cannot be safely or consistently
    exposed over a federated API. Serializers convert database objects into standardized JSON format
    that other nodes and clients can understand.

    This ensures:
    - consistent federation format
    - safe exposure of only intended fields
    - automatic documentation generation via drf-spectacular
    """

    author = serializers.SerializerMethodField()
    contentType = serializers.CharField(source="content_type")

    class Meta:
        model = Post
        fields = ["id", "title", "content", "contentType",  "type", "visibility", "author", "created_at"]

    def get_author(self, obj):
        """
        We return author as URL instead of raw database reference because:
        Distributed social networks identify authors using URLs, not database IDs.
        This allows federation across nodes where database IDs have no meaning.
        """
        return obj.author.url
    
class EntrySerializer(serializers.ModelSerializer):
    author = AuthorSerializer(read_only=True)
    type = serializers.CharField(default="entry", read_only=True)

    class Meta:
        model = Entry
        # US 08.11 & 08.14: Include visibility and relational fields
        fields = ['type', 'title', 'id', 'author', 'content', 'contentType', 'published', 'visibility']