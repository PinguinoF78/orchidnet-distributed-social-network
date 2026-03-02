from django.contrib import admin
from .models import Author, Post, Inbox, Entry, Like

@admin.register(Entry)
class EntryAdmin(admin.ModelAdmin):
    list_display = ('title', 'author', 'visibility', 'published')
    list_filter = ('visibility',)
    search_fields = ('title', 'content')


admin.site.register(Author)
admin.site.register(Post)
admin.site.register(Like)
admin.site.register(Inbox)
