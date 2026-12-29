from django.utils.safestring import mark_safe
from markdown_it import MarkdownIt

# Raw HTML is shown as text and script links are refused, so the result is safe.
# Images are off because they would load from other sites.
_markdown = MarkdownIt("commonmark", {"html": False}).disable("image")


def render_markdown(text):
    tokens = _markdown.parse(text)
    for token in tokens:
        if token.type in ("heading_open", "heading_close"):
            # The page title is the only h1.
            token.tag = f"h{min(int(token.tag[1]) + 1, 6)}"
    return mark_safe(_markdown.renderer.render(tokens, _markdown.options, {}))
