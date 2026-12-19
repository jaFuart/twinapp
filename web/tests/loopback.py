"""Keep synthetic credentials inside the local browser test stack."""
from urllib.parse import urlsplit


def local_only(context):
    def handle(route):
        parts = urlsplit(route.request.url)
        if parts.scheme in {"http", "https"} and parts.hostname in {"localhost", "127.0.0.1", "shop.localhost"}:
            return route.continue_()
        return route.abort("blockedbyclient")
    context.route("**/*", handle)
