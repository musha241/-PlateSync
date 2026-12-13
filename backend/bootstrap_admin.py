import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.contrib.auth import get_user_model

User = get_user_model()

if not User.objects.filter(is_superuser=True).exists():
    username = os.environ.get("PLATESYNC_ADMIN_USERNAME", "").strip()
    password = os.environ.get("PLATESYNC_ADMIN_PASSWORD", "")
    if not username or not password:
        raise SystemExit(
            "Set PLATESYNC_ADMIN_USERNAME and PLATESYNC_ADMIN_PASSWORD to create the initial admin."
        )
    User.objects.create_superuser(
        username=username,
        email=os.environ.get("PLATESYNC_ADMIN_EMAIL", ""),
        password=password,
    )
    print("Initial PlateSync admin created.")
