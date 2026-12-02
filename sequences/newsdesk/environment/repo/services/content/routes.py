"""The routes nd-content serves. Keys are (method, API Gateway resource path), as in api/routes.yaml."""

import articles
import subscribers
import validation
from common import http, store


def create_article(event):
    fields = validation.editable_fields(http.json_body(event), creating=True)
    return http.response(201, articles.view(articles.create(fields)))


def get_article(event):
    return http.response(200, articles.view(articles.require(http.path_param(event, "id"))))


def update_article(event):
    fields = validation.editable_fields(http.json_body(event), creating=False)
    return http.response(200, articles.view(articles.update(http.path_param(event, "id"), fields)))


def publish_article(event):
    return http.response(200, articles.view(articles.publish(http.path_param(event, "id"))))


def unpublish_article(event):
    return http.response(200, articles.view(articles.unpublish(http.path_param(event, "id"))))


def list_section(event):
    section = validation.section(http.path_param(event, "section"))
    try:
        limit = max(1, min(100, int(http.query_param(event, "limit", "20"))))
    except ValueError:
        raise http.ApiError(400, "invalid_limit")
    rows = store.section_articles(section, limit=limit)
    return http.response(200, {"section": section, "articles": [articles.summary(row) for row in rows]})


def add_subscriber(event):
    section = validation.section(http.path_param(event, "section"))
    email = validation.email(http.json_body(event).get("email"))
    return http.response(201, subscribers.add(section, email))


ROUTES = {
    ("POST", "/articles"): create_article,
    ("GET", "/articles/{id}"): get_article,
    ("PUT", "/articles/{id}"): update_article,
    ("POST", "/articles/{id}/publish"): publish_article,
    ("POST", "/articles/{id}/unpublish"): unpublish_article,
    ("GET", "/sections/{section}/articles"): list_section,
    ("POST", "/sections/{section}/subscribers"): add_subscriber,
}


def dispatch(event):
    route = ROUTES.get((event.get("httpMethod"), event.get("resource")))
    if route is None:
        raise http.ApiError(404, "no_such_route")
    return route(event)
