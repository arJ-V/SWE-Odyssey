"""Notification templates."""

SUBJECTS = {
    "order-shipped": "Your order is on its way",
    "order-delayed": "An update on your order",
    "password-reset": "Reset your password",
}


def subject(template: str) -> str:
    return SUBJECTS[template]
